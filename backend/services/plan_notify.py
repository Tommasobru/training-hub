"""Invio del piano su Telegram: settimana corrente e successiva come messaggi nella chat col bot.

Così il piano resta consultabile nella chat anche con l'app spenta. Parte quando salvi un piano
(dal web o da Telegram), quando applichi un adattamento, col tasto «Invia a Telegram» nel calendario
e la domenica sera (solo la settimana che inizia).
Il messaggio della settimana corrente viene fissato in alto nella chat; quello vecchio viene tolto.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy import select

from backend import runtime
from backend.agent.coach import format_planned_lines
from backend.agent.context import WEEKDAYS, fmt_duration, fmt_pace
from backend.config import get_settings
from backend.database import session_scope
from backend.models import SPORT_LABELS, PlannedWorkout, Workout
from backend.services.settings import get_setting, set_setting

log = logging.getLogger(__name__)

MAX_LEN = 3900  # limite Telegram 4096, con margine
PINNED = "plan_pinned_message_id"  # app_settings: messaggio fissato dal bot


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _day_label(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()].capitalize()} {d.strftime('%d/%m')}"


def done_lines(w: Workout, p: PlannedWorkout) -> list[str]:
    """Allenamento svolto al posto della sessione pianificata: dati reali, poi il previsto in breve."""
    facts = []
    if w.distance_km and w.sport != "gym":
        facts.append(f"{w.distance_km * 1000:.0f} m" if w.sport == "swim" else f"{w.distance_km:g} km")
    if w.duration_sec:
        facts.append(fmt_duration(w.duration_sec))
    if w.pace_min_km:
        facts.append(f"{fmt_pace(w.pace_min_km)}/km")
    elif w.pace_100m_sec:
        facts.append(f"{fmt_pace(w.pace_100m_sec / 60)}/100m")
    elif w.sport == "bike" and w.speed_kmh:
        facts.append(f"{w.speed_kmh:.1f} km/h")
    if w.rpe:
        facts.append(f"RPE {w.rpe}")
    name = w.title or w.workout_type or w.gym_focus or "svolto"
    lines = [f"✅ {SPORT_LABELS.get(w.sport, w.sport)} — {name}" + (f" ({', '.join(facts)})" if facts else "")]
    groups: dict[str, list[str]] = {}
    for e in w.exercises:  # una riga per esercizio, con tutte le serie
        sets = f"{e.sets}×{e.reps}" if (e.sets or 1) > 1 else f"{e.reps}"
        groups.setdefault(e.name, []).append(sets + (f" @{e.weight_kg:g}kg" if e.weight_kg else ""))
    lines += [f"   {i}. {n}: {', '.join(v)}" for i, (n, v) in enumerate(groups.items(), 1)]
    lines.append(f"   (previsto: {p.title})")
    return lines


def week_text(monday: date, sessions: list[PlannedWorkout], title: str,
              done: dict[int, Workout] | None = None) -> str:
    sunday = monday + timedelta(days=6)
    lines = [f"🗓️ {title}: {monday.strftime('%d/%m')} – {sunday.strftime('%d/%m')}"]
    by_day: dict[date, list[PlannedWorkout]] = {}
    for p in sessions:
        by_day.setdefault(p.date, []).append(p)
    for i in range(7):
        d = monday + timedelta(days=i)
        lines.append("")
        if not by_day.get(d):
            lines.append(f"▶ {_day_label(d)} — riposo")
            continue
        lines.append(f"▶ {_day_label(d)}")
        for p in by_day[d]:
            if p.workout_id and (done or {}).get(p.workout_id):
                lines += done_lines(done[p.workout_id], p)
                continue
            body = format_planned_lines(p)
            if p.completed:
                body[0] = body[0].replace("•", "✅", 1)
            lines += body
    if not sessions:
        lines.append("\nNessun allenamento pianificato in questa settimana.")
    return "\n".join(lines)


def build_weeks(today: date | None = None, weeks: tuple[int, ...] = (0, 1)) -> list[str]:
    """Testi delle settimane richieste (0 = corrente, 1 = successiva)."""
    today = today or date.today()
    base = monday_of(today)
    titles = {0: "Settimana in corso", 1: "Prossima settimana"}
    out = []
    with session_scope() as db:
        for w in weeks:
            monday = base + timedelta(days=7 * w)
            sessions = list(db.scalars(select(PlannedWorkout)
                                       .where(PlannedWorkout.date >= monday,
                                              PlannedWorkout.date <= monday + timedelta(days=6))
                                       .order_by(PlannedWorkout.date, PlannedWorkout.id)))
            ids = [p.workout_id for p in sessions if p.workout_id]
            done = {x.id: x for x in db.scalars(select(Workout).where(Workout.id.in_(ids)))} if ids else {}
            out.append(week_text(monday, sessions, titles.get(w, "Settimana"), done))
    return out


def _split_lines(block: str, size: int) -> list[str]:
    if len(block) <= size:
        return [block]
    out, cur = [], ""
    for line in block.split("\n"):
        while len(line) > size:
            out += [cur] if cur else []
            out.append(line[:size])
            cur, line = "", line[size:]
        cand = f"{cur}\n{line}" if cur else line
        if len(cand) > size:
            out.append(cur)
            cand = line
        cur = cand
    return out + ([cur] if cur else [])


def chunks(text: str, size: int = MAX_LEN) -> list[str]:
    """Divide sulle righe vuote (i giorni), poi sulle righe, senza superare il limite di Telegram."""
    parts, cur = [], ""
    for block in text.split("\n\n"):
        for piece in _split_lines(block, size):
            cand = f"{cur}\n\n{piece}" if cur else piece
            if len(cand) > size:
                parts.append(cur)
                cand = piece
            cur = cand
    return parts + ([cur] if cur else [])


def ready() -> bool:
    return runtime.telegram_app is not None and bool(get_settings().telegram_chat_id)


async def send_weeks(intro: str | None = None, weeks: tuple[int, ...] = (0, 1), pin: bool = True) -> bool:
    """Manda le settimane nella chat col bot. Ritorna False se il bot non è attivo."""
    if not ready():
        return False
    bot, chat_id = runtime.telegram_app.bot, get_settings().telegram_chat_id
    first_id = None
    if intro:
        await bot.send_message(chat_id, intro)
    for i, text in enumerate(build_weeks(weeks=weeks)):
        for part in chunks(text):
            msg = await bot.send_message(chat_id, part, disable_notification=True)
            if i == 0 and first_id is None:
                first_id = msg.message_id
    if pin and first_id:
        try:
            if old := get_setting(PINNED):
                await bot.unpin_chat_message(chat_id, message_id=int(old))
        except Exception:  # già tolto a mano: pazienza
            pass
        try:
            await bot.pin_chat_message(chat_id, first_id, disable_notification=True)
            set_setting(PINNED, str(first_id))
        except Exception:
            log.warning("Non riesco a fissare il messaggio del piano", exc_info=True)
    return True


async def send_weeks_safe(intro: str | None = None, **kw) -> None:
    """Per i task in background: non deve mai far fallire chi la chiama."""
    try:
        await send_weeks(intro, **kw)
    except Exception:
        log.exception("Invio del piano su Telegram non riuscito")
