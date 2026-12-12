"""Test: piani di più settimane, adattamento del piano e chat con azioni (LLM simulato)."""
import asyncio
import os
import tempfile
from datetime import date, timedelta

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("TELEGRAM_TOKEN", "")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.agent import coach, llm  # noqa: E402
from backend.agent.prompts import ADAPT_SCHEMA, CHAT_SCHEMA, PLAN_SCHEMA, PROGRAM_SCHEMA  # noqa: E402
from backend.main import app  # noqa: E402

START = date.today() + timedelta(days=7 - date.today().weekday())  # prossimo lunedì


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def fake_llm(monkeypatch, chat_reply=None, adapt=None):
    calls = []

    async def fake_complete_json(system, messages, schema, max_tokens=16000, provider=None):
        text = messages[-1]["content"]
        calls.append(schema)
        if schema is PROGRAM_SCHEMA:
            n = int(text.split("Durata: ")[1].split(" ")[0])
            return {"title": "Verso la mezza", "goal": "Mezza maratona", "summary": "Base poi specifico.",
                    "weeks": [{"week": i + 1, "phase": "Scarico" if i == 3 else "Base", "focus": f"focus {i + 1}",
                               "target_hours": 5, "notes": None} for i in range(n)]}
        if schema is PLAN_SCHEMA:
            start = date.fromisoformat(text.split("Periodo della scheda: da ")[1].split(" ")[1])
            return {"title": "Settimana", "goal": "x", "summary": "Logica della settimana",
                    "sessions": [
                        {"date": (start + timedelta(days=1)).isoformat(), "sport": "run", "title": "Lento",
                         "description": "40' Z2", "target_duration_min": 40, "target_distance_km": None, "intensity": "facile"},
                        {"date": (start + timedelta(days=30)).isoformat(), "sport": "run", "title": "Fuori periodo",
                         "description": "", "target_duration_min": 40, "target_distance_km": None, "intensity": "facile"},
                    ]}
        if schema is ADAPT_SCHEMA:
            return adapt(text)
        if schema is CHAT_SCHEMA:
            return chat_reply
        raise AssertionError("schema inatteso")

    monkeypatch.setattr(llm, "complete_json", fake_complete_json)
    monkeypatch.setattr(llm, "active_provider", lambda: "anthropic")
    return calls


def test_generate_program_multi_week(client, monkeypatch):
    calls = fake_llm(monkeypatch)
    r = client.post("/api/coach/generate-program", json={"request": "8 settimane per la mezza", "weeks": 8,
                                                        "start_date": START.isoformat(), "provider": "anthropic"})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert len(plan["weeks"]) == 8 and plan["weeks"][3]["phase"] == "Scarico"
    assert plan["weeks"][7]["end_date"] == (START + timedelta(days=55)).isoformat()
    assert len(plan["sessions"]) == 8  # le sessioni fuori dalla settimana vengono scartate
    assert calls.count(PROGRAM_SCHEMA) == 1 and calls.count(PLAN_SCHEMA) == 8

    r = client.post("/api/plans", json={**{k: plan[k] for k in ("title", "goal", "summary", "weeks", "sessions")},
                                        "created_by": "ai"})
    assert r.status_code == 201, r.text
    saved = r.json()
    assert len(saved["weeks"]) == 8 and saved["weeks"][0]["focus"] == "focus 1"
    assert saved["start_date"] == START.isoformat() and len(saved["sessions"]) == 8
    listed = next(p for p in client.get("/api/plans").json() if p["id"] == saved["id"])
    assert listed["weeks"][7]["week"] == 8


def test_short_program_single_call(monkeypatch):
    calls = fake_llm(monkeypatch)
    plan = asyncio.run(coach.generate_program("settimana", START, 1))
    assert calls == [PLAN_SCHEMA] and len(plan["weeks"]) == 1


def test_adapt_and_apply(client, monkeypatch):
    tomorrow = date.today() + timedelta(days=1)
    hard = client.post("/api/planned", json={"date": tomorrow.isoformat(), "sport": "run", "title": "Ripetute 6x1000",
                                             "intensity": "intenso", "target_duration_min": 60}).json()
    gone = client.post("/api/planned", json={"date": tomorrow.isoformat(), "sport": "gym", "title": "Gambe"}).json()
    done = client.post("/api/planned", json={"date": tomorrow.isoformat(), "sport": "swim", "title": "Nuoto",
                                             "completed": True}).json()

    def adapt(text):
        assert "dormito male" in text and f'"id": {hard["id"]}' in text and f"sessione id {hard['id']}" in text
        base = {"description": None, "target_distance_km": None, "reason": "stanco"}
        return {"summary": "Alleggerisco.", "changes": [
            {**base, "action": "modify", "planned_id": hard["id"], "date": tomorrow.isoformat(), "sport": "run",
             "title": "Lento rigenerante", "target_duration_min": 35, "intensity": "recupero"},
            {**base, "action": "delete", "planned_id": gone["id"], "date": None, "sport": None, "title": None,
             "target_duration_min": None, "intensity": None},
            {**base, "action": "delete", "planned_id": done["id"], "date": None, "sport": None, "title": None,
             "target_duration_min": None, "intensity": None},  # completata: va ignorata
            {**base, "action": "add", "planned_id": None, "date": (tomorrow + timedelta(days=2)).isoformat(),
             "sport": "run", "title": "Ripetute 6x1000", "target_duration_min": 60, "intensity": "intenso"},
            {**base, "action": "modify", "planned_id": 99999, "date": tomorrow.isoformat(), "sport": "run",
             "title": "Inesistente", "target_duration_min": 1, "intensity": "facile"},  # id sconosciuto
        ]}

    fake_llm(monkeypatch, adapt=adapt)
    r = client.post("/api/coach/adapt", json={"request": "dormito male, gambe pesanti", "session_id": hard["id"]})
    assert r.status_code == 200, r.text
    ad = r.json()
    assert [c["action"] for c in ad["changes"]] == ["modify", "delete", "add"]
    assert ad["changes"][0]["before"]["title"] == "Ripetute 6x1000"
    assert "Lento rigenerante" in coach.describe_change(ad["changes"][0])

    r = client.post("/api/coach/apply-adaptation", json={"changes": ad["changes"]})
    assert r.json() == {"modified": 1, "deleted": 1, "added": 1, "skipped": 0}
    planned = {p["id"]: p for p in client.get("/api/planned").json()}
    assert planned[hard["id"]]["title"] == "Lento rigenerante" and planned[hard["id"]]["intensity"] == "recupero"
    assert gone["id"] not in planned and done["id"] in planned
    assert "Modifiche applicate" in client.get("/api/coach/history").json()[-1]["content"]


def test_chat_with_actions(client, monkeypatch):
    reply = {"reply": "Ti preparo il piano.", "action": "create_plan", "plan_request": "mezza in 4 settimane",
             "weeks": 4, "start_date": START.isoformat(), "adapt_request": None, "days_ahead": None}
    fake_llm(monkeypatch, chat_reply=reply)
    r = client.post("/api/coach/chat", json={"message": "fammi un piano di 4 settimane per la mezza"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["action"] == "create_plan" and len(res["plan_draft"]["weeks"]) == 4
    assert "Proposta" in res["answer"]

    fake_llm(monkeypatch, chat_reply={**reply, "action": "none", "reply": "Fai lento."})
    res = client.post("/api/coach/chat", json={"message": "domani cosa faccio?"}).json()
    assert res == {"action": "none", "answer": "Fai lento."}
    hist = client.get("/api/coach/history").json()
    assert hist[-1]["content"] == "Fai lento." and hist[-2]["content"] == "domani cosa faccio?"


# ---------------- Schede strutturate ----------------
GYM_EX = [{"name": "Squat", "sets": 4, "reps": "8", "load": "60 kg", "rest": "2'", "notes": "Schiena neutra"},
          {"name": "Plank", "sets": 3, "reps": "45 s", "load": "corpo libero", "rest": "60 s", "notes": None}]
RUN_BLOCKS = [{"phase": "Riscaldamento", "description": "Corsa facile", "duration_min": 15, "distance_km": None, "target": "Z2"},
              {"phase": "Parte centrale", "description": "6 × 1000 m, rec. 2'", "duration_min": None, "distance_km": 6, "target": "4:20/km"}]


def test_planned_structure_roundtrip(client):
    day = (date.today() + timedelta(days=3)).isoformat()
    r = client.post("/api/planned", json={"date": day, "sport": "gym", "title": "Forza A", "exercises": GYM_EX})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["exercises"][0]["rest"] == "2'" and p["exercises"][1]["reps"] == "45 s" and p["blocks"] == []
    r = client.put(f"/api/planned/{p['id']}", json={**{k: p[k] for k in ("date", "sport", "title")},
                                                    "exercises": GYM_EX[:1], "completed": True})
    assert len(r.json()["exercises"]) == 1 and r.json()["completed"] is True
    run = client.post("/api/planned", json={"date": day, "sport": "run", "title": "Ripetute", "blocks": RUN_BLOCKS}).json()
    assert run["blocks"][1]["target"] == "4:20/km"
    plan = client.post("/api/plans", json={"title": "P", "sessions": [
        {"date": day, "sport": "gym", "title": "G", "exercises": GYM_EX}]}).json()
    assert plan["sessions"][0]["exercises"][0]["name"] == "Squat"


def test_adapt_keeps_or_replaces_structure(client):
    from backend.database import session_scope
    from backend.schemas import AdaptChange
    from backend.services.plans import apply_changes

    day = (date.today() + timedelta(days=2)).isoformat()
    p = client.post("/api/planned", json={"date": day, "sport": "gym", "title": "Forza", "exercises": GYM_EX}).json()
    with session_scope() as db:
        apply_changes(db, [AdaptChange(action="modify", planned_id=p["id"], title="Forza leggera", intensity="facile")])
    got = next(x for x in client.get("/api/planned").json() if x["id"] == p["id"])
    assert got["title"] == "Forza leggera" and len(got["exercises"]) == 2  # struttura mantenuta
    with session_scope() as db:
        apply_changes(db, [AdaptChange(action="modify", planned_id=p["id"], exercises=GYM_EX[1:])])
    got = next(x for x in client.get("/api/planned").json() if x["id"] == p["id"])
    assert [e["name"] for e in got["exercises"]] == ["Plank"]


def test_structure_existing_sessions(client, monkeypatch):
    from backend.agent.prompts import STRUCTURE_SCHEMA

    day = (date.today() + timedelta(days=4)).isoformat()
    plan = client.post("/api/plans", json={"title": "Vecchio piano", "sessions": [
        {"date": day, "sport": "gym", "title": "Forza", "description": "squat 4x8 60kg rec 2', plank 3x45s"},
        {"date": day, "sport": "run", "title": "Lento", "description": "40' facili in Z2"},
        {"date": day, "sport": "run", "title": "Vuota", "description": "boh"},
    ]}).json()
    ids = [s["id"] for s in plan["sessions"]]

    async def fake(system, messages, schema, max_tokens=16000, provider=None):
        assert schema is STRUCTURE_SCHEMA and "squat 4x8" in messages[0]["content"]
        return {"sessions": [
            {"id": ids[0], "description": "Nessuna serie a cedimento.", "exercises": GYM_EX, "blocks": RUN_BLOCKS},
            {"id": ids[1], "description": "", "exercises": [], "blocks": RUN_BLOCKS[:1]},
            {"id": ids[2], "description": "boh", "exercises": [], "blocks": []},
            {"id": 999999, "description": "", "exercises": GYM_EX, "blocks": []},  # id estraneo: ignorato
        ]}

    monkeypatch.setattr(llm, "complete_json", fake)
    r = client.post(f"/api/coach/structure-sessions?plan_id={plan['id']}&provider=anthropic")
    assert r.json() == {"structured": 2, "unchanged": 1, "errors": []}
    got = {s["id"]: s for s in next(p for p in client.get("/api/plans").json() if p["id"] == plan["id"])["sessions"]}
    assert len(got[ids[0]]["exercises"]) == 2 and got[ids[0]]["blocks"] == []  # palestra: niente fasi
    from backend.schemas import PlannedExercise
    assert PlannedExercise(name="x", load="y" * 300).load.endswith("…")  # testi lunghi accorciati, non scartati
    assert got[ids[0]]["description"] == "Nessuna serie a cedimento."
    assert got[ids[1]]["blocks"][0]["target"] == "Z2" and got[ids[1]]["description"] is None
    assert got[ids[2]]["description"] == "boh" and got[ids[2]]["exercises"] == []


def test_morning_message_structured(client):
    day = date.today() + timedelta(days=9)
    client.post("/api/planned", json={"date": day.isoformat(), "sport": "gym", "title": "Forza B", "exercises": GYM_EX})
    msg = coach.morning_message(day)
    assert "1. Squat 4×8 · 60 kg · rec. 2'" in msg and "↳ Schiena neutra" in msg and "2. Plank 3×45 s" in msg
