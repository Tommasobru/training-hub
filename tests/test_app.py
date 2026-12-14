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
