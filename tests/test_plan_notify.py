"""Test: invio su Telegram della settimana in corso e della successiva (bot simulato)."""
import os
import tempfile
from datetime import date, timedelta
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("TELEGRAM_TOKEN", "")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import runtime  # noqa: E402
from backend.config import get_settings  # noqa: E402
from backend.main import app  # noqa: E402
from backend.services import plan_notify  # noqa: E402

MONDAY = plan_notify.monday_of(date.today())


class FakeBot:
    def __init__(self):
        self.sent, self.pinned, self.unpinned, self.next_id = [], [], [], 0

    async def send_message(self, chat_id, text, **kw):
        assert len(text) <= 4096
        self.next_id += 1
        self.sent.append(text)
        return SimpleNamespace(message_id=self.next_id)

    async def pin_chat_message(self, chat_id, message_id, **kw):
        self.pinned.append(message_id)

    async def unpin_chat_message(self, chat_id, message_id=None, **kw):
        self.unpinned.append(message_id)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def bot(client, monkeypatch):
    fake = FakeBot()
    monkeypatch.setattr(runtime, "telegram_app", SimpleNamespace(bot=fake))
    monkeypatch.setattr(get_settings(), "telegram_chat_id", "42")
    return fake


def _session(d, sport="run", title="Lento", **kw):
    return {"date": d.isoformat(), "sport": sport, "title": title, "intensity": "facile", **kw}


def test_plan_save_sends_current_and_next_week(client, bot):
    sessions = [_session(MONDAY + timedelta(days=1), target_distance_km=8),
                _session(MONDAY + timedelta(days=9), "gym", "Forza",
                         exercises=[{"name": "Squat", "sets": 4, "reps": "8", "load": "60 kg"}]),
                _session(MONDAY + timedelta(days=20), title="Fuori finestra")]
    r = client.post("/api/plans", json={"title": "Verso la mezza", "created_by": "ai", "sessions": sessions})
    assert r.status_code == 201, r.text
    assert bot.sent[0].startswith("📋 Nuovo piano salvato: «Verso la mezza»")
    current, nxt = bot.sent[1], bot.sent[2]
    assert current.startswith("🗓️ Settimana in corso") and "Lento" in current and "riposo" in current
    assert nxt.startswith("🗓️ Prossima settimana") and "Squat 4×8" in nxt
    assert "Fuori finestra" not in "".join(bot.sent)
    assert bot.pinned == [2]  # fissata la settimana in corso

    # invio manuale: il vecchio messaggio fissato viene tolto
    assert client.post("/api/plans/send-telegram").json() == {"sent": True}
    assert bot.unpinned == [2] and bot.pinned == [2, 4]


def test_send_without_bot(client, monkeypatch):
    monkeypatch.setattr(runtime, "telegram_app", None)
    assert client.post("/api/plans/send-telegram").status_code == 400


def test_chunks_respect_limit():
    week = "\n\n".join(f"▶ Giorno {i}\n" + "\n".join(f"   {j}. esercizio con descrizione" * 3 for j in range(60))
                       for i in range(7))
    parts = plan_notify.chunks(week)
    assert len(parts) > 1 and all(len(p) <= plan_notify.MAX_LEN for p in parts)
    assert "".join(p.replace("\n", "") for p in parts) == week.replace("\n", "")
