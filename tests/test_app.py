"""Test end-to-end delle API (DB SQLite temporaneo, LLM disattivato, nessun bot)."""
import os
import tempfile
from datetime import date, timedelta

import pytest

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["LLM_PROVIDER"] = "none"
os.environ["TELEGRAM_TOKEN"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend.agent.coach import heuristic_parse  # noqa: E402
from backend.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_status(client):
    r = client.get("/api/system/status")
    assert r.status_code == 200
    assert r.json()["llm"]["enabled"] is False


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Training Hub" in r.text


def test_workout_crud_and_metrics(client):
    today = date.today().isoformat()
    r = client.post("/api/workouts", json={"sport": "run", "date": today, "distance_km": 10, "duration_sec": 2880, "rpe": 5})
    assert r.status_code == 201, r.text
    w = r.json()
    assert round(w["pace_min_km"], 2) == 4.8
    assert w["training_load"] == 240

    r = client.post("/api/workouts", json={"sport": "swim", "date": today, "distance_km": 1.5, "duration_sec": 1800})
    assert r.json()["pace_100m_sec"] == 120

    r = client.post("/api/workouts", json={
        "sport": "gym", "date": today, "duration_sec": 3600, "gym_focus": "Forza gambe",
        "exercises": [{"name": "Squat", "sets": 4, "reps": 8, "weight_kg": 60}],
    })
    gym = r.json()
    assert gym["tonnage_kg"] == 1920
    assert gym["exercises"][0]["name"] == "Squat"

    upd = {**{k: gym[k] for k in ("sport", "date", "duration_sec", "gym_focus")}, "exercises": [{"name": "Stacco", "sets": 3, "reps": 5, "weight_kg": 100}]}
    r = client.put(f"/api/workouts/{gym['id']}", json=upd)
    assert r.json()["tonnage_kg"] == 1500

    assert len(client.get("/api/workouts?sport=run").json()) == 1
    assert client.delete(f"/api/workouts/{gym['id']}").status_code == 204
    assert client.get(f"/api/workouts/{gym['id']}").status_code == 404


def test_validation(client):
    r = client.post("/api/workouts", json={"sport": "yoga", "date": "2026-01-01"})
    assert r.status_code == 422


def test_goal_and_summary(client):
    race = (date.today() + timedelta(days=70)).isoformat()
    r = client.post("/api/goals", json={"goal_type": "half_marathon", "name": "Mezza di Test", "race_date": race})
    assert r.status_code == 201
    s = client.get("/api/stats/summary?weeks=4").json()
    assert len(s["weekly"]) == 4
    assert s["goal"]["name"] == "Mezza di Test"
    assert s["goal"]["disciplines"][0]["sport"] == "run"
    assert s["goal"]["disciplines"][0]["longest_km"] == 10
    assert s["this_week"]["sessions"]["run"] == 1


def test_plan_and_planned_link(client):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = client.post("/api/plans", json={"title": "Settimana test", "sessions": [
        {"date": tomorrow, "sport": "bike", "title": "Uscita facile", "target_duration_min": 90, "intensity": "facile"},
    ]})
    assert r.status_code == 201
    plan = r.json()
    assert plan["start_date"] == tomorrow
    # registrare una bici quel giorno completa la sessione pianificata
    client.post("/api/workouts", json={"sport": "bike", "date": tomorrow, "distance_km": 40, "duration_sec": 5400})
    planned = client.get(f"/api/planned?from={tomorrow}&to={tomorrow}").json()
    assert planned[0]["completed"] is True


def test_coach_disabled_returns_503(client):
    r = client.post("/api/coach/chat", json={"message": "ciao"})
    assert r.status_code == 503


def test_parse_without_llm(client):
    r = client.post("/api/coach/parse", json={"text": "Oggi ho corso 10km in 48 minuti, ottime sensazioni"})
    data = r.json()
    assert data["intent"] == "log_workout"
    assert data["workouts"][0]["sport"] == "run"
    assert data["workouts"][0]["distance_km"] == 10
    assert data["workouts"][0]["duration_sec"] == 2880


def test_heuristic_parse_variants():
    t = date(2026, 12, 12)
    swim = heuristic_parse("ieri nuotato 2000 metri in 42 minuti", t)["workouts"][0]
    assert swim["sport"] == "swim" and swim["distance_km"] == 2.0 and swim["date"] == "2026-12-11"
    bike = heuristic_parse("bici 60 km in 2h10", t)["workouts"][0]
    assert bike["duration_sec"] == 7800
    assert heuristic_parse("come sto andando?", t)["intent"] == "question"


def test_coach_context_builds(client):
    from backend.agent.context import build_context
    from backend.database import SessionLocal

    db = SessionLocal()
    ctx = build_context(db, 10)
    db.close()
    assert "Mezza di Test" in ctx and "ACWR" in ctx and "Corsa" in ctx


def test_morning_message():
    from backend.agent.coach import morning_message

    msg = morning_message(date.today() + timedelta(days=1))
    assert "Uscita facile" in msg


def test_telegram_html_formatting():
    from backend.telegram_bot.formatting import chunks, md_to_tg_html

    assert md_to_tg_html("## Titolo\n**forte** <x>") == "<b>Titolo</b>\n<b>forte</b> &lt;x&gt;"
    assert all(len(c) <= 3800 for c in chunks("riga\n" * 3000))


def test_static_not_cached(client):
    r = client.get("/js/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert client.get("/js/app.js", headers={"if-none-match": r.headers["etag"]}).status_code == 304


def test_index_versions_assets(client):
    html = client.get("/").text
    assert '/js/app.js?v=' in html and '/css/app.css?v=' in html
    assert client.get("/js/app.js?v=123").status_code == 200


def test_main_lifts_progress(client):
    from backend.services.stats import lift_key

    assert lift_key("Panca piana") == "bench"
    assert lift_key("Stacchi rumeni") == "deadlift"
    assert lift_key("Panca inclinata") is None  # variante, non il fondamentale
    assert lift_key("Trazioni zavorrate") == "pullup"
    d1 = (date.today() - timedelta(days=7)).isoformat()
    d2 = date.today().isoformat()
    for d, kg, zav in ((d1, 60, 0), (d2, 70, 10)):
        r = client.post("/api/workouts", json={"sport": "gym", "date": d, "exercises": [
            {"name": "Squat", "sets": 4, "reps": 5, "weight_kg": kg},
            {"name": "Squat", "sets": 1, "reps": 1, "weight_kg": kg - 5},
            {"name": "Dip zavorrati", "sets": 3, "reps": 8, "weight_kg": zav},
            {"name": "Squat bulgaro", "sets": 3, "reps": 10, "weight_kg": 100},
        ]})
        assert r.status_code == 201
    lifts = {l["key"]: l for l in client.get("/api/stats/summary?weeks=4").json()["lifts"]}
    sq = lifts["squat"]
    assert sq["metric"] == "e1rm" and len(sq["sessions"]) == 2
    assert sq["last"]["value"] == round(70 * (1 + 5 / 30), 1)  # serie migliore 5×70, non il bulgaro
    assert sq["last"]["sets"] == 5 and sq["delta"] == round(70 * 7 / 6 - 60 * 7 / 6, 1)
    dip = lifts["dip"]
    assert dip["metric"] == "weight" and [s["value"] for s in dip["sessions"]] == [0, 10]
    assert lifts["bench"]["sessions"] == []


def test_workout_replaces_planned_session(client):
    day = (date.today() - timedelta(days=20)).isoformat()
    other = (date.today() - timedelta(days=19)).isoformat()

    def planned(pid):
        return next(p for p in client.get(f"/api/planned?from={day}&to={other}").json() if p["id"] == pid)

    # 1) allenamento registrato dopo il piano → collega la sessione dello stesso giorno/disciplina
    p1 = client.post("/api/planned", json={"date": day, "sport": "gym", "title": "Forza A"}).json()
    w = client.post("/api/workouts", json={"sport": "gym", "date": day, "duration_sec": 3000}).json()
    assert planned(p1["id"])["workout_id"] == w["id"] and planned(p1["id"])["completed"]

    # 2) spostato in un altro giorno → la sessione torna da fare
    body = {"sport": "gym", "date": other, "duration_sec": 3000}
    client.put(f"/api/workouts/{w['id']}", json=body)
    assert planned(p1["id"])["workout_id"] is None and not planned(p1["id"])["completed"]

    # 3) sessione aggiunta dopo l'allenamento (anche se già segnata «Fatto») → collegata subito
    p2 = client.post("/api/planned", json={"date": other, "sport": "gym", "title": "Forza B", "completed": True}).json()
    assert p2["workout_id"] == w["id"]

    # 4) «Riapri» scollega; eliminare l'allenamento riapre la sessione
    client.put(f"/api/planned/{p2['id']}", json={**p2, "completed": False})
    assert planned(p2["id"])["workout_id"] is None
    client.put(f"/api/planned/{p2['id']}", json={**p2, "completed": True, "workout_id": w["id"]})
    client.delete(f"/api/workouts/{w['id']}")
    assert planned(p2["id"])["workout_id"] is None and not planned(p2["id"])["completed"]


def test_plan_saved_after_workout_links_it(client):
    day = (date.today() - timedelta(days=30)).isoformat()
    w = client.post("/api/workouts", json={"sport": "run", "date": day, "distance_km": 8, "duration_sec": 2700}).json()
    plan = client.post("/api/plans", json={"title": "Piano tardivo", "sessions": [
        {"date": day, "sport": "run", "title": "Lento 8 km"}]}).json()
    assert plan["sessions"][0]["workout_id"] == w["id"] and plan["sessions"][0]["completed"]

    from backend.models import PlannedWorkout, Workout
    from backend.services.plan_notify import week_text

    p = PlannedWorkout(**{k: v for k, v in plan["sessions"][0].items() if k in ("sport", "title", "workout_id")},
                       date=date.fromisoformat(day))
    ww = Workout(id=w["id"], sport="run", date=p.date, distance_km=8, duration_sec=2700)
    txt = week_text(p.date - timedelta(days=p.date.weekday()), [p], "Settimana", {w["id"]: ww})
    assert "✅ Corsa" in txt and "8 km" in txt and "(previsto: Lento 8 km)" in txt
