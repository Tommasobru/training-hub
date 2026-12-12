"""Test: Strava (mappatura, deduplica, sync simulata), import FIT, provider OpenAI, confronto, palestra."""
import asyncio
import json
import os
import struct
import tempfile
from datetime import UTC, date, datetime, timedelta

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("TELEGRAM_TOKEN", "")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.agent import coach, llm  # noqa: E402
from backend.database import session_scope  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import StravaAccount, Workout  # noqa: E402
from backend.services import strava  # noqa: E402
from backend.services.fit_import import parse_upload  # noqa: E402
from backend.services.importer import upsert_external  # noqa: E402
from backend.schemas import WorkoutCreate  # noqa: E402

D = date(2026, 11, 3)  # data fissa lontana dagli altri test


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def strava_activity(aid, sport_type, dist_m, moving, day=D, **kw):
    return {"id": aid, "name": f"Attività {aid}", "sport_type": sport_type, "type": sport_type, "distance": dist_m,
            "moving_time": moving, "elapsed_time": moving + 60, "total_elevation_gain": kw.get("elev", 50),
            "start_date": f"{day.isoformat()}T06:30:00Z", "start_date_local": f"{day.isoformat()}T07:30:00Z",
            "average_heartrate": kw.get("hr"), "max_heartrate": kw.get("maxhr"), "average_watts": kw.get("watts"),
            "device_watts": kw.get("device_watts", False), "workout_type": kw.get("wt"), "trainer": kw.get("trainer", False)}


# ---------------- Mappatura Strava ----------------
def test_map_strava_activities():
    run = strava.map_activity(strava_activity(1, "Run", 21097, 6300, hr=150.4, maxhr=171, wt=2))
    assert run.sport == "run" and run.distance_km == 21.097 and run.workout_type == "Lungo" and run.avg_hr == 150
    ride = strava.map_activity(strava_activity(2, "VirtualRide", 40000, 4000, watts=201.6, device_watts=True))
    assert ride.sport == "bike" and ride.workout_type == "Rulli" and ride.avg_power_w == 202
    est = strava.map_activity(strava_activity(3, "Ride", 60000, 7200, watts=180, device_watts=False))
    assert est.avg_power_w is None and est.workout_type == "Strada"  # potenza stimata ignorata
    swim = strava.map_activity(strava_activity(4, "Swim", 2000, 2400))
    assert swim.sport == "swim" and swim.elevation_m is None
    assert strava.map_activity(strava_activity(5, "WeightTraining", 0, 3600)) is None
    assert strava.map_activity(strava_activity(6, "TrailRun", 12000, 5000)).notes == "Trail"


# ---------------- Deduplica ----------------
def test_upsert_merges_manual_entry(client):
    # inserito a mano da Telegram: 10 km, note e RPE dell'utente
    manual = client.post("/api/workouts", json={"sport": "run", "date": D.isoformat(), "distance_km": 10,
                                                "duration_sec": 2900, "rpe": 6, "notes": "gambe pesanti",
                                                "source": "telegram"}).json()
    data = strava.map_activity(strava_activity(100, "Run", 10120, 2870, hr=152))
    with session_scope() as db:
        action, w = upsert_external(db, data, "strava:100")
        assert action == "merged" and w.id == manual["id"]
        assert w.distance_km == 10.12 and w.avg_hr == 152  # metriche del dispositivo
        assert w.notes == "gambe pesanti" and w.rpe == 6  # dati dell'utente preservati
        # stessa attività di nuovo → aggiornata, non duplicata
        action2, w2 = upsert_external(db, data, "strava:100")
        assert action2 == "updated" and w2.id == manual["id"]
        # attività diversa lo stesso giorno (doppia seduta) → nuova
        other = strava.map_activity(strava_activity(101, "Run", 5000, 1500))
        action3, _ = upsert_external(db, other, "strava:101")
        assert action3 == "created"


# ---------------- Sync simulata ----------------
def test_strava_sync_flow(client, monkeypatch):
    with session_scope() as db:
        db.add(StravaAccount(athlete_id=1, athlete_name="Test", access_token="a", refresh_token="r",
                             expires_at=int(datetime.now(UTC).timestamp()) + 3600))
    day = D - timedelta(days=1)
    acts = [strava_activity(200, "Ride", 50000, 6000, day=day), strava_activity(201, "Swim", 1500, 1800, day=day),
            strava_activity(202, "Yoga", 0, 1800, day=day)]
    calls = []

    async def fake_fetch(token, after):
        calls.append(after)
        return acts

    monkeypatch.setattr(strava, "_fetch_activities", fake_fetch)
    r = client.post("/api/strava/sync").json()
    assert (r["created"], r["skipped"]) == (2, 1)
    r2 = client.post("/api/strava/sync").json()
    assert r2["created"] == 0 and r2["updated"] == 2
    st = client.get("/api/strava/status").json()
    assert st["connected"] and st["athlete"] == "Test" and st["last_sync_at"]
    ws = client.get(f"/api/workouts?from={day}&to={day}").json()
    assert {w["source"] for w in ws} == {"strava"} and all(w["external_id"].startswith("strava:") for w in ws)


def test_strava_oauth_state_and_connect_redirect(client, monkeypatch):
    monkeypatch.setattr(strava, "is_configured", lambda: True)
    r = client.get("/api/strava/connect", follow_redirects=False)
    assert r.status_code == 307 and "strava.com/oauth/authorize" in r.headers["location"]
    assert "activity%3Aread_all" in r.headers["location"]
    bad = client.get("/api/strava/callback?code=x&state=sbagliato&scope=read,activity:read_all", follow_redirects=False)
    assert "strava_error" in bad.headers["location"]


def test_strava_token_refresh(monkeypatch):
    with session_scope() as db:
        acct = db.query(StravaAccount).first()
        acct.expires_at = 0

    async def fake_token(payload):
        assert payload["grant_type"] == "refresh_token"
        return {"access_token": "nuovo", "refresh_token": "r2", "expires_at": 9999999999}

    monkeypatch.setattr(strava, "_token_request", fake_token)
    assert asyncio.run(strava._access_token()) == "nuovo"


# ---------------- FIT ----------------
def _fit_crc(data: bytes) -> int:
    table = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]
    crc = 0
    for b in data:
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[b & 0xF]
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[(b >> 4) & 0xF]
    return crc


def make_fit(sessions: list[dict]) -> bytes:
    """Minimo encoder FIT: solo messaggi 'session' (global 18)."""
    fields = [  # (num, size, base_type, struct fmt, key, scale)
        (2, 4, 0x86, "I", "start", 1), (5, 1, 0x00, "B", "sport", 1), (6, 1, 0x00, "B", "sub", 1),
        (7, 4, 0x86, "I", "time", 1000), (8, 4, 0x86, "I", "time", 1000), (9, 4, 0x86, "I", "dist", 100),
        (16, 1, 0x02, "B", "hr", 1), (17, 1, 0x02, "B", "maxhr", 1), (22, 2, 0x84, "H", "ascent", 1),
        (20, 2, 0x84, "H", "power", 1), (44, 2, 0x84, "H", "pool", 100),
    ]
    body = bytes([0x40, 0, 0]) + struct.pack("<HB", 18, len(fields))
    body += b"".join(bytes([n, sz, bt]) for n, sz, bt, *_ in fields)
    for s in sessions:
        rec = bytes([0x00])
        for _, _, _, fmt, key, scale in fields:
            v = s.get(key, 0)
            if key == "start":
                v = int(v.timestamp()) - 631065600
            rec += struct.pack("<" + fmt, int(round(v * scale)))
        body += rec
    header = struct.pack("<BBHI4s", 14, 0x10, 2100, len(body), b".FIT")
    header += struct.pack("<H", _fit_crc(header))
    data = header + body
    return data + struct.pack("<H", _fit_crc(data))


def test_fit_parse_multisport_and_pool():
    start = datetime(2026, 10, 20, 6, 0, tzinfo=UTC)
    data = make_fit([
        {"start": start, "sport": 5, "sub": 17, "time": 2400, "dist": 2000, "hr": 140, "maxhr": 160, "pool": 50},
        {"start": start + timedelta(hours=1), "sport": 2, "sub": 6, "time": 3600, "dist": 30000, "power": 190},
        {"start": start + timedelta(hours=2), "sport": 1, "sub": 3, "time": 1800, "dist": 5000, "ascent": 120},
    ])
    items = parse_upload("brick.fit", data)
    assert [w.sport for _, w in items] == ["swim", "bike", "run"]
    swim, bike, run = (w for _, w in items)
    assert swim.distance_km == 2.0 and swim.pool_length == "50m" and swim.duration_sec == 2400 and swim.avg_hr == 140
    assert bike.workout_type == "Rulli" and bike.avg_power_w == 190
    assert run.notes == "Trail" and run.elevation_m == 120
    assert len({eid for eid, _ in items}) == 3


def test_fit_upload_endpoint_and_dedup_with_strava(client):
    day = datetime(2026, 10, 25, 7, 0, tzinfo=UTC)
    data = make_fit([{"start": day, "sport": 1, "time": 3000, "dist": 10000, "hr": 148}])
    files = {"files": ("run.fit", data, "application/octet-stream")}
    r = client.post("/api/import/fit", files=files).json()
    assert r["created"] == 1 and not r["errors"]
    r = client.post("/api/import/fit", files={"files": ("run.fit", data, "application/octet-stream")}).json()
    assert r["updated"] == 1 and r["created"] == 0
    # la stessa corsa poi arriva da Strava → unita, non duplicata
    with session_scope() as db:
        action, _ = upsert_external(db, strava.map_activity(strava_activity(300, "Run", 10050, 2990, day=day.date())),
                                    "strava:300")
    assert action == "merged"
    bad = client.post("/api/import/fit", files={"files": ("x.fit", b"non un fit", "application/octet-stream")}).json()
    assert bad["errors"]


# ---------------- Provider AI ----------------
def test_settings_provider_and_profile(client):
    r = client.put("/api/coach/settings", json={"provider": "openai", "athlete_profile": "Maratona in 3:30, ginocchio dx delicato"})
    assert r.json()["provider"] == "openai"
    from backend.agent.context import build_context
    with session_scope() as db:
        assert "ginocchio dx delicato" in build_context(db, 5)
    assert client.put("/api/coach/settings", json={"provider": "gemini"}).status_code == 400
    client.put("/api/coach/settings", json={"provider": "none"})


def test_openai_request_shape(monkeypatch):
    import httpx2
    import openai

    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        text = json.dumps({"intent": "question", "workouts": []}) if "text" in seen["body"] else "Ciao dal coach"
        return httpx2.Response(200, json={
            "id": "resp_1", "object": "response", "created_at": 0, "status": "completed", "model": "gpt-6.3-astra",
            "output": [{"type": "message", "id": "m1", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        })

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "_openai_client", openai.AsyncOpenAI(
        api_key="sk-test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))))
    out = asyncio.run(llm.complete("sistema", [{"role": "user", "content": "ciao"}], provider="openai"))
    assert out == "Ciao dal coach"
    b = seen["body"]
    assert b["model"] == "gpt-6.3-astra" and b["instructions"] == "sistema" and b["store"] is False
    assert b["reasoning"] == {"effort": "medium"}
    res = asyncio.run(llm.complete_json("s", [{"role": "user", "content": "x"}], {"type": "object"}, provider="openai"))
    assert res["intent"] == "question"
    assert seen["body"]["text"]["format"]["type"] == "json_schema" and seen["body"]["text"]["format"]["strict"] is True


def test_compare_and_vote(client, monkeypatch):
    async def fake_complete(system, messages, max_tokens=16000, provider=None):
        if provider == "openai":
            raise llm.LLMError("OPENAI_API_KEY mancante nel file .env.")
        return f"risposta di {provider}"

    monkeypatch.setattr(llm, "complete", fake_complete)
    r = client.post("/api/coach/compare", json={"message": "Domani lento o ripetute?"}).json()
    assert r["answers"]["anthropic"]["ok"] and r["answers"]["anthropic"]["result"] == "risposta di anthropic"
    assert r["answers"]["openai"]["ok"] is False and "OPENAI" in r["answers"]["openai"]["error"]
    assert client.post(f"/api/coach/compare/{r['id']}/vote", json={"winner": "anthropic"}).status_code == 200
    assert client.post(f"/api/coach/compare/{r['id']}/vote", json={"winner": "gemini"}).status_code == 400
    stats = client.get("/api/coach/compare/stats").json()
    assert stats["votes"]["anthropic"] >= 1
    assert client.post("/api/coach/compare", json={"message": "x", "providers": ["openai"]}).status_code == 400


# ---------------- Palestra ----------------
def test_gym_force_and_last_session(client):
    r = client.post("/api/coach/parse", json={"text": "gambe 50min: squat 5x5 80kg, affondi 3x12 a 20 kg",
                                              "force_sport": "gym"}).json()
    w = r["workouts"][0]
    assert r["intent"] == "log_workout" and w["sport"] == "gym" and w["gym_focus"] == "Forza gambe"
    assert [(e["name"], e["sets"], e["reps"], e["weight_kg"]) for e in w["exercises"]] == [
        ("Squat", 5, 5, 80.0), ("Affondi", 3, 12, 20.0)]
    client.post("/api/workouts", json={**w, "date": date.today().isoformat()})
    last = coach.last_gym_session()
    assert last["exercises"][0]["name"] == "Squat"


def test_migration_adds_columns_to_old_db(tmp_path):
    import sqlite3

    from sqlalchemy import create_engine, inspect

    from backend import database

    old = tmp_path / "old.db"
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE workouts (id INTEGER PRIMARY KEY, sport VARCHAR(10), date DATE, source VARCHAR(20), created_at DATETIME)")
    con.execute("INSERT INTO workouts (sport, date, source) VALUES ('run', '2026-01-01', 'web')")
    con.commit()
    con.close()
    eng = create_engine(f"sqlite:///{old}")
    orig = database.engine
    database.engine = eng
    try:
        database.init_db()
    finally:
        database.engine = orig
    cols = {c["name"] for c in inspect(eng).get_columns("workouts")}
    assert {"external_id", "distance_km", "rpe"} <= cols
    with eng.connect() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM workouts").scalar() == 1
