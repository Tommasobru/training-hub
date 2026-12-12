"""Test: sessione di palestra live da Telegram (parsing serie, raggruppamento, salvataggio)."""
import os
import tempfile
from datetime import datetime, timedelta

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("TELEGRAM_TOKEN", "")

import pytest  # noqa: E402

from backend.database import init_db, session_scope  # noqa: E402
from backend.schemas import WorkoutCreate  # noqa: E402
from backend.services import gym_session as gs  # noqa: E402
from backend.services.workouts import create_workout  # noqa: E402


@pytest.fixture(autouse=True)
def _db():
    init_db()
    gs.discard()
    yield
    gs.discard()


@pytest.mark.parametrize("text,expected", [
    ("squat 8 60kg", [("squat", 8, 60.0, False)]),
    ("Squat 8 @60", [("Squat", 8, 60.0, False)]),
    ("squat 8 rip a 62,5", [("squat", 8, 62.5, False)]),
    ("panca 10x50kg", [("panca", 10, 50.0, False)]),
    ("trazioni 3x10", [("trazioni", 10, None, False)] * 3),
    ("stacco rumeno 2x8 70", [("stacco rumeno", 8, 70.0, False)] * 2),
    ("plank 60s", [("plank", 60, None, True)]),
    ("plank 1 min", [("plank", 60, None, True)]),
    ("8 65kg", [("prev", 8, 65.0, False)]),
    ("12", [("prev", 12, None, False)]),
    ("affondi 12 16kg, curl 10 12kg", [("affondi", 12, 16.0, False), ("curl", 10, 12.0, False)]),
])
def test_parse_entry(text, expected):
    got = gs.parse_entry(text, "prev")
    assert [(s["name"], s["reps"], s["weight_kg"], s["timed"]) for s in got] == expected


@pytest.mark.parametrize("text", ["ciao come va", "oggi ho corso 10km", ""])
def test_parse_entry_rejects(text):
    assert gs.parse_entry(text, None) is None


def test_commands_regex():
    assert gs.START_RX.match("Inizio allenamento") and gs.START_RX.match("inizio") and gs.START_RX.match("/inizio")
    assert not gs.START_RX.match("inizio a correre domani?")
    m = gs.END_RX.match("Fine allenamento 55 min")
    assert m and gs.parse_duration(m["rest"]) == 3300
    assert gs.END_RX.match("finito") and gs.END_RX.match("fine palestra")
    assert gs.REPEAT_RX.match("+3")["n"] == "3" and gs.REPEAT_RX.match("ancora")
    assert gs.UNDO_RX.match("annulla") and gs.UNDO_RX.match("togli ultima serie")
    assert gs.DISCARD_RX.match("elimina sessione") and not gs.UNDO_RX.match("elimina sessione")
    assert gs.STATUS_RX.match("riepilogo")


def test_live_session_flow_and_save():
    t0 = datetime(2026, 12, 12, 18, 0)
    state = gs.start(now=t0)
    gs.add_sets(state, gs.parse_entry("squat 8 60kg", None))
    gs.add_sets(state, gs.parse_entry("SQUAT 8 60", gs.last_name(state)))  # stesso esercizio, maiuscole diverse
    gs.repeat_last(state)
    gs.add_sets(state, gs.parse_entry("6 70kg", gs.last_name(state)))
    gs.add_sets(state, gs.parse_entry("plank 45s", gs.last_name(state)))
    gs.add_sets(state, gs.parse_entry("curl 10 12", gs.last_name(state)))
    assert gs.undo(state)["name"] == "Curl"
    assert gs.set_number(state) == 1 and len(state["sets"]) == 5

    state = gs.get()  # persistito nel DB
    assert state["sets"][1]["name"] == "Squat"
    workout, warning = gs.finish(state, now=t0 + timedelta(minutes=52), focus="Forza gambe")
    assert warning is None and workout["duration_sec"] == 52 * 60 and workout["date"] == "2026-12-12"
    assert [(e["name"], e["sets"], e["reps"], e["weight_kg"]) for e in workout["exercises"]] == [
        ("Squat", 3, 8, 60.0), ("Squat", 1, 6, 70.0), ("Plank", 1, 45, None)]
    assert workout["exercises"][2]["notes"] == "a tempo (secondi)"
    assert gs.get()["ended_at"]  # resta salvata finché non si conferma

    with session_scope() as db:
        w = create_workout(db, WorkoutCreate(**workout))
        assert w.tonnage_kg == 3 * 8 * 60 + 6 * 70


def test_finish_long_session_and_stale():
    t0 = datetime(2026, 12, 12, 8, 0)
    state = gs.start(now=t0)
    gs.add_sets(state, gs.parse_entry("panca 10 50", None))
    workout, warning = gs.finish(state, now=t0 + timedelta(hours=6))
    assert workout["duration_sec"] is None and warning
    workout, _ = gs.finish(state, now=t0 + timedelta(hours=6), duration_sec=gs.parse_duration(" 1h10"))
    assert workout["duration_sec"] == 4200
    assert gs.is_stale(state, now=t0 + timedelta(hours=9)) and not gs.is_stale(state, now=t0 + timedelta(hours=1))
