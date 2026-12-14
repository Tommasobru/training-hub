"""Notifiche proattive App → Utente: feedback post-allenamento, promemoria mattutino, report settimanale."""
import logging

from backend import runtime
from backend.agent import coach, llm
from backend.config import get_settings
from backend.telegram_bot.formatting import send_markdown

log = logging.getLogger(__name__)


def telegram_ready() -> bool:
    return runtime.telegram_app is not None and bool(get_settings().telegram_chat_id)


async def send(text: str) -> None:
    if not telegram_ready():
        return
    await send_markdown(runtime.telegram_app.bot, get_settings().telegram_chat_id, text)


async def send_post_workout_feedback(workout_id: int) -> None:
    """Chiamato dopo l'inserimento di un allenamento dal web."""
    if not telegram_ready() or not llm.is_enabled():
        return
    try:
        fb = await coach.workout_feedback(workout_id)
        if fb:
            await send(f"🏁 **Nuovo allenamento registrato**\n\n{fb}")
    except Exception:
        log.exception("Feedback post-allenamento non inviato")


# --- Job dello scheduler (firma richiesta da python-telegram-bot JobQueue) ---
async def morning_job(context) -> None:
    try:
        await send(coach.morning_message())
    except Exception:
        log.exception("Promemoria mattutino fallito")


async def weekly_job(context) -> None:
    try:
        if llm.is_enabled():
            report = await coach.weekly_report()
        else:
            report = "Report settimanale non disponibile: AI Coach disattivato."
        await send(f"📊 **Report settimanale**\n\n{report}")
    except Exception as e:
        log.exception("Report settimanale fallito")
        await send(f"⚠️ Report settimanale non generato: {e}")
    # Piano della settimana che inizia, fissato in alto nella chat (consultabile anche ad app spenta)
    from backend.services import plan_notify

    await plan_notify.send_weeks_safe(weeks=(1,))
