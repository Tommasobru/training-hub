"""Endpoint di sistema: stato e spegnimento sicuro."""
import asyncio
import logging

from fastapi import APIRouter

from backend import runtime
from backend.agent import llm
from backend.config import get_settings
from backend.services import strava, telegram_diary

router = APIRouter(prefix="/api/system", tags=["system"])
log = logging.getLogger(__name__)


@router.get("/status")
def status():
    s = get_settings()
    return {
        "app": "training-hub",
        "ok": True,
        "llm": llm.describe(),
        "telegram": {
            "configured": bool(s.telegram_token),
            "running": runtime.telegram_app is not None,
            "chat_id_set": bool(s.telegram_chat_id),
        },
        "strava": strava.status(),
        "diary": telegram_diary.status(),
        "schedule": {
            "morning_reminder": s.morning_reminder_time,
            "weekly_report_day": s.weekly_report_day,
            "weekly_report_time": s.weekly_report_time,
        },
    }


@router.post("/shutdown")
async def shutdown():
    """Spegne server web e bot. La risposta parte prima dello stop."""
    if runtime.server is None:
        return {"ok": False, "detail": "Server non avviato tramite run_app.py: chiudi dal terminale."}

    async def _stop():
        await asyncio.sleep(0.5)
        log.info("Spegnimento richiesto dall'interfaccia web")
        runtime.server.should_exit = True

    asyncio.create_task(_stop())
    return {"ok": True}
