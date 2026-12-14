"""Test: diario Telegram (lettura della chat simulata, comandi, ricostruzione senza AI, conferma da API)."""
import os
import tempfile
from datetime import UTC, date, datetime, timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["LLM_PROVIDER"] = "none"
os.environ["TELEGRAM_TOKEN"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from backend.database import session_scope  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import DiaryDraft, DiaryMessage, Workout  # noqa: E402
from backend.services import telegram_diary as diary  # noqa: E402

DAY = date.today() - timedelta(days=1)


def at(hhmm: str, day: date = DAY) -> datetime:
    """Ora locale → UTC con tzinfo, come le date dei messaggi Telegram."""
    from zoneinfo import ZoneInfo

    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ZoneInfo("Europe/Rome")).astimezone(UTC)


class Chat:
    """Messaggi ricevuti dal bot: salvati nel diario come farebbe il bot (anche gli arretrati)."""

    def __init__(self):
        self.next_id = 100

    def add(self, hhmm: str, text: str, day: date = DAY) -> int:
        self.next_id += 1
        if t := diary.diary_text(text):
            diary.record(self.next_id, at(hhmm, day), t)
        return self.next_id


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def chat(client):
    with session_scope() as db:
        db.execute(delete(DiaryMessage))
        db.execute(delete(DiaryDraft))
        db.execute(delete(Workout).where(Workout.date == DAY))
    return Chat()


def test_diary_text_filters_commands():
    assert diary.diary_text("/oggi") is None
    assert diary.diary_text("/piano 8 settimane") is None
    assert diary.diary_text("/palestra") is None
    assert diary.diary_text("/palestra squat 4x8 60kg") == "palestra: squat 4x8 60kg"
    assert diary.diary_text("/registra corsa 10 km") == "corsa 10 km"
    assert diary.diary_text("/cancella 3") is None
    assert diary.diary_text("/cancella") == "/cancella"
    assert diary.diary_text("/inizio") == "/inizio"
    assert diary.diary_text("squat 8 60kg") == "squat 8 60kg"


def _m(i, text, hhmm="18:00"):
    return {"id": i, "tg_id": i, "text": text, "time": hhmm,
            "sent_at": datetime.combine(DAY, datetime.strptime(hhmm, "%H:%M").time())}


def test_preprocess_commands():
    msgs = [_m(1, "inizio palestra"), _m(2, "squat 8 60kg"), _m(3, "panca 10 40kg"), _m(4, "annulla"),
            _m(5, "che carico faccio a panca?"), _m(6, "8 65kg")]
    kept, ignored = diary.preprocess(msgs)
    assert [m["id"] for m in kept] == [1, 2, 6]
    assert ignored[3].startswith("annullato") and ignored[4] == "comando" and ignored[5] == "domanda"

    msgs = [_m(1, "corsa 10 km"), _m(2, "inizio"), _m(3, "squat 8 60kg"), _m(4, "elimina sessione")]
    kept, ignored = diary.preprocess(msgs)
    assert [m["id"] for m in kept] == [1] and set(ignored) == {2, 3, 4}


def test_heuristic_day_gym_session():
    msgs = [_m(1, "inizio palestra", "18:00"), _m(2, "squat 8 60kg", "18:05"), _m(3, "8 60", "18:08"),
            _m(4, "+1", "18:11"), _m(5, "8 65kg", "18:14"), _m(6, "panca 4x10 40kg", "18:25"),
            _m(7, "gambe pesanti", "18:30"), _m(8, "plank 60s", "18:40"), _m(9, "fine", "19:05")]
    res = diary.heuristic_day(DAY, msgs)
    assert len(res["workouts"]) == 1
    w = res["workouts"][0]
    assert w["sport"] == "gym" and w["duration_sec"] == 65 * 60 and w["notes"] == "gambe pesanti"
    rows = [(e["name"], e["sets"], e["reps"], e["weight_kg"]) for e in w["exercises"]]
    assert rows == [("Squat", 3, 8, 60.0), ("Squat", 1, 8, 65.0), ("Panca", 4, 10, 40.0), ("Plank", 1, 60, None)]
    assert w["gym_focus"] == "Forza gambe"


def test_heuristic_day_run_and_loose():
    msgs = [_m(1, "inizio corsa", "07:00"), _m(2, "10 km", "07:50"), _m(3, "fine", "07:52"),
            _m(4, "trazioni 3x8", "19:00"), _m(5, "ciao", "20:00")]
    res = diary.heuristic_day(DAY, msgs)
    run, gym = res["workouts"]
    assert run["sport"] == "run" and run["distance_km"] == 10 and run["duration_sec"] == 52 * 60
    assert gym["sport"] == "gym" and gym["exercises"][0]["sets"] == 3
    assert res["ignored"] == [5]


def test_record_and_backlog(client):
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    assert diary.is_backlog(now - timedelta(hours=3), now) and not diary.is_backlog(now - timedelta(seconds=30), now)
    with session_scope() as db:
        db.execute(delete(DiaryMessage))
    assert diary.record(1, at("10:00"), "squat 8 60kg") and not diary.record(1, at("10:00"), "squat 8 60kg")
    with session_scope() as db:
        m = db.query(DiaryMessage).one()
        assert m.day == DAY and m.sent_at.strftime("%H:%M") == "10:00"  # ora locale


def test_sync_review_confirm(client, chat):
    for hhmm, text in [("18:00", "inizio palestra"), ("18:05", "squat 8 60kg"), ("18:08", "+2"),
                       ("18:10", "/oggi"), ("18:20", "panca 10 40kg"), ("18:22", "annulla"),
                       ("18:30", "fine")]:
        chat.add(hhmm, text)
    r = client.post("/api/diary/sync")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"]["drafted"] == 1
    day = body["days"][0]
    assert day["day"] == DAY.isoformat() and len(day["messages"]) == 6  # /oggi non entra nel diario
    w = day["draft"]["workouts"][0]
    assert [(e["name"], e["sets"], e["reps"]) for e in w["exercises"]] == [("Squat", 3, 8)]
    assert not day["draft"]["stale"]
    notes = {m["text"]: m["note"] for m in day["messages"]}
    assert notes["panca 10 40kg"].startswith("annullato")

    # correggo il carico nell'app e salvo
    w["exercises"][0]["weight_kg"] = 62.5
    r = client.post(f"/api/diary/days/{DAY.isoformat()}/confirm", json={"workouts": [w], "hash": day["hash"]})
    assert r.status_code == 200, r.text
    assert len(r.json()["created"]) == 1 and r.json()["days"] == []
    wid = r.json()["created"][0]
    saved = client.get(f"/api/workouts/{wid}").json()
    assert saved["source"] == "telegram" and saved["exercises"][0]["weight_kg"] == 62.5
    assert len(client.get(f"/api/diary/workout/{wid}").json()) == 6

    # nuova sincronizzazione: niente da rifare, nessun doppione
    r = client.post("/api/diary/sync").json()
    assert r["result"]["drafted"] == 0 and r["days"] == []


def test_edit_and_skip(client, chat):
    first = chat.add("07:00", "corsa 10 km 50 min")
    second = chat.add("12:00", "squat 4x8 60kg")
    client.post("/api/diary/sync")
    # in Telegram: modifico il primo messaggio; il secondo lo trasformo in un comando non pertinente
    assert diary.record_edit(first, "corsa 12 km 60 min") and diary.record_edit(second, "/oggi")
    assert not diary.record_edit(9999, "boh")
    day = client.get("/api/diary").json()["days"][0]
    assert day["draft"]["stale"]
    day = client.post("/api/diary/sync").json()["days"][0]
    assert [m["text"] for m in day["messages"]] == ["corsa 12 km 60 min"] and day["messages"][0]["edited"]
    assert day["draft"]["workouts"][0]["distance_km"] == 12

    # escludo il messaggio dall'app → proposta da rifare
    mid = day["messages"][0]["id"]
    day = client.post(f"/api/diary/messages/{mid}/skip").json()["days"][0]
    assert day["messages"][0]["status"] == "skipped" and day["draft"]["stale"]
    r = client.post(f"/api/diary/days/{DAY.isoformat()}/confirm", json={"workouts": [], "hash": "vecchio"})
    assert r.status_code == 409
    day = client.post(f"/api/diary/days/{DAY.isoformat()}/rebuild").json()["days"][0]
    assert not day["draft"]["stale"] and day["draft"]["workouts"] == []
    assert client.post(f"/api/diary/days/{DAY.isoformat()}/discard").json()["days"] == []
    assert not diary.record_edit(first, "corsa 15 km")  # giorno chiuso: le modifiche non cambiano nulla


def test_confirm_merges_with_strava(client, chat):
    client.post("/api/workouts", json={"sport": "run", "date": DAY.isoformat(), "distance_km": 10.1,
                                       "duration_sec": 3000, "source": "strava"})
    chat.add("08:00", "corsa 10 km 50 min, gambe pesanti")
    day = client.post("/api/diary/sync").json()["days"][0]
    assert any("Esiste già" in x for x in day["draft"]["warnings"])
    r = client.post(f"/api/diary/days/{DAY.isoformat()}/confirm",
                    json={"workouts": day["draft"]["workouts"], "hash": day["hash"]}).json()
    assert r["created"] == [] and len(r["merged"]) == 1
    w = client.get(f"/api/workouts/{r['merged'][0]}").json()
    assert w["distance_km"] == 10.1 and "gambe pesanti" in w["notes"]


def test_status_without_bot(client):
    st = client.get("/api/system/status").json()["diary"]
    assert st["configured"] is False and st["bot_running"] is False


def test_bot_backlog_saved_silently(chat, monkeypatch):
    """Messaggi scritti ad app spenta: consegnati all'avvio, salvati senza rispondere. Quelli recenti passano oltre."""
    import asyncio
    from types import SimpleNamespace

    from telegram.ext import ApplicationHandlerStop

    from backend.config import get_settings
    from backend.telegram_bot import bot

    monkeypatch.setattr(get_settings(), "telegram_chat_id", "42")

    def upd(mid, text, ago, edited=False):
        msg = SimpleNamespace(message_id=mid, text=text, date=datetime.now(UTC) - ago)
        return SimpleNamespace(effective_chat=SimpleNamespace(id=42), effective_message=msg,
                               message=None if edited else msg, edited_message=msg if edited else None)

    for mid, text in [(1, "inizio palestra"), (2, "squat 8 60kg"), (3, "/oggi"), (4, "fine")]:
        with pytest.raises(ApplicationHandlerStop):
            asyncio.run(bot.on_backlog(upd(mid, text, timedelta(hours=5)), None))
    with pytest.raises(ApplicationHandlerStop):  # modifica: aggiorna il diario
        asyncio.run(bot.on_backlog(upd(2, "squat 8 70kg", timedelta(hours=4), edited=True), None))
    asyncio.run(bot.on_backlog(upd(5, "che faccio domani?", timedelta(seconds=10)), None))  # live: prosegue

    with session_scope() as db:
        assert [m.text for m in db.query(DiaryMessage).order_by(DiaryMessage.tg_id)] == \
            ["inizio palestra", "squat 8 70kg", "fine"]
