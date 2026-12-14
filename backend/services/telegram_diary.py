"""Diario Telegram: gli allenamenti scritti al bot durante la giornata, elaborati quando apri l'app.

Durante l'allenamento scrivi al bot in modo libero («inizio palestra», «squat 8 60kg», «8 65», «+1»,
«fine»). Solo il bot legge i messaggi (Bot API): nessun accesso al tuo account né ad altre chat.

- App accesa: il bot salva subito i messaggi di allenamento in `diary_messages` (`record`) e mette una ✍.
- App spenta: Telegram conserva i messaggi per **24 ore**. Alla riaccensione il bot li riceve e li salva in
  silenzio, senza rispondere in ritardo (`is_backlog`). Oltre le 24 ore Telegram li scarta.
- Le modifiche ai messaggi arrivano al bot e aggiornano il diario. Le eliminazioni invece non vengono
  notificate ai bot: per togliere qualcosa si usa «annulla» / «elimina sessione», /cancella N o l'app.

Con «Sincronizza Telegram» l'agente ricostruisce gli allenamenti di ogni giorno con messaggi nuovi
(`draft_day`) e li propone nell'app: li correggi e li confermi (`confirm_day`), oppure scarti il giorno.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.agent import llm
from backend.agent.coach import _GYM_FOCUS_WORDS, _SPORT_WORDS, heuristic_parse
from backend.agent.context import WEEKDAYS
from backend.agent.prompts import DIARY_SCHEMA, DIARY_SYSTEM
from backend.config import get_settings
from backend.database import session_scope
from backend.models import SPORT_LABELS, DiaryDraft, DiaryMessage, Workout
from backend.schemas import WorkoutCreate
from backend.services import gym_session as gs
from backend.services.importer import find_match
from backend.services.settings import get_setting, set_setting
from backend.services.workouts import create_workout

log = logging.getLogger(__name__)

LAST_SYNC = "diary_last_sync"
OPEN = ("pending", "skipped")  # messaggi di giorni non ancora elaborati (skipped = escluso a mano)
BACKLOG_AFTER = timedelta(minutes=2)  # messaggio più vecchio di così all'arrivo = scritto ad app spenta

# Comandi del bot che non fanno parte del diario (domande, impostazioni…): non vengono salvati.
NON_DIARY_COMMANDS = {"start", "help", "oggi", "settimana", "analisi", "piano", "adatta", "reset", "sync",
                      "ai", "diario"}
START_RX = re.compile(r"^\s*/?(inizi[oa]|iniziato|start|comincio)\b(?P<rest>[^\d?]{0,40})$", re.I)
SCARTA_RX = re.compile(r"^\s*/scarta\b", re.I)
_CMD_RX = re.compile(r"^/(\w+)(?:@\w+)?\s*(.*)$", re.S)


# ---------------- Stato ----------------
def configured() -> bool:
    return bool(get_settings().telegram_token)


def status() -> dict:
    from backend import runtime

    with session_scope() as db:
        days = db.scalar(select(func.count(func.distinct(DiaryMessage.day)))
                         .where(DiaryMessage.status.in_(OPEN))) or 0
    return {
        "configured": configured(),
        "bot_running": runtime.telegram_app is not None,
        "last_sync": get_setting(LAST_SYNC),
        "pending_days": days,
    }


# ---------------- Registrazione dei messaggi (dal bot) ----------------
def diary_text(raw: str) -> str | None:
    """Testo da salvare nel diario, oppure None se è un comando che col diario non c'entra."""
    s = raw.strip()
    if not s:
        return None
    if m := _CMD_RX.match(s):
        cmd, arg = m[1].lower(), m[2].strip()
        if cmd in NON_DIARY_COMMANDS:
            return None
        if cmd == "palestra":
            return f"palestra: {arg}" if arg else None  # /palestra senza testo mostra solo l'ultima sessione
        if cmd == "registra":
            return arg or None
        if cmd == "cancella" and arg:
            return None  # /cancella N: gestito dal bot ad app accesa
    return s


def _local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(ZoneInfo(get_settings().timezone)).replace(tzinfo=None)


def is_backlog(sent_at: datetime, now: datetime | None = None) -> bool:
    """Il messaggio è arrivato in ritardo (scritto mentre l'app era spenta)?"""
    now = now or datetime.now(UTC)
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=UTC)
    return now - sent_at > BACKLOG_AFTER


def record(tg_id: int, sent_at: datetime, text: str) -> bool:
    """Salva un messaggio nel diario (idempotente: un messaggio già salvato non si duplica)."""
    with session_scope() as db:
        if db.scalar(select(DiaryMessage.id).where(DiaryMessage.tg_id == tg_id)):
            return False
        sent = _local(sent_at)
        db.add(DiaryMessage(tg_id=tg_id, sent_at=sent, day=sent.date(), text=text))
    return True


def record_edit(tg_id: int, raw: str) -> bool:
    """Messaggio modificato in Telegram: aggiorna il diario se il giorno non è ancora stato salvato."""
    with session_scope() as db:
        m = db.scalars(select(DiaryMessage).where(DiaryMessage.tg_id == tg_id)).first()
        if not m or m.status not in OPEN:
            return False
        text = diary_text(raw)
        if text is None:
            db.delete(m)
        elif text != m.text:
            m.text, m.edited = text, True
        return True


async def sync() -> dict:
    """Tasto «Sincronizza Telegram»: prepara le proposte per i giorni con messaggi nuovi o cambiati.

    I messaggi sono già nel DB (li salva il bot, anche quelli arretrati ricevuti all'avvio).
    """
    drafted = await build_drafts()
    set_setting(LAST_SYNC, datetime.now().isoformat(timespec="seconds"))
    return {"drafted": drafted}


# ---------------- Comandi nel diario ----------------
def _msg_dict(m: DiaryMessage) -> dict:
    return {"id": m.id, "tg_id": m.tg_id, "time": m.sent_at.strftime("%H:%M"), "sent_at": m.sent_at,
            "text": m.text, "edited": m.edited, "status": m.status}


def preprocess(msgs: list[dict]) -> tuple[list[dict], dict[int, str]]:
    """Applica «annulla» / «elimina sessione» e toglie le domande. Ritorna (messaggi validi, {id: motivo})."""
    kept: list[dict] = []
    ignored: dict[int, str] = {}
    for m in msgs:
        t = m["text"].strip()
        if SCARTA_RX.match(t) or gs.DISCARD_RX.match(t):
            ignored[m["id"]] = "comando"
            while kept:
                x = kept.pop()
                ignored[x["id"]] = "scartato con «elimina sessione»"
                if START_RX.match(x["text"]):
                    break
            continue
        if gs.UNDO_RX.match(t):
            ignored[m["id"]] = "comando"
            if kept:
                x = kept.pop()
                ignored[x["id"]] = f"annullato con «{t[:20]}»"
            continue
        if t.endswith("?"):
            ignored[m["id"]] = "domanda"
            continue
        kept.append(m)
    return kept, ignored


# ---------------- Elaborazione di un giorno ----------------
def _hash(msgs: list[dict]) -> str:
    return hashlib.sha256(json.dumps([(m["tg_id"], m["text"]) for m in msgs], ensure_ascii=False)
                          .encode()).hexdigest()


def _sport_of(text: str) -> str | None:
    t = text.lower()
    return next((s for s, rx in _SPORT_WORDS if re.search(rx, t)), None)


def _new_session(start: datetime | None, sport: str | None) -> dict:
    return {"start": start, "last": start, "end": None, "dur": None, "sport": sport, "sets": [], "texts": [],
            "distance_km": None, "names": {}}


def _close_session(day: date, s: dict) -> WorkoutCreate | None:
    dur = s["dur"]
    if dur is None and s["start"] and (s["end"] or s["last"]):
        elapsed = (s["end"] or s["last"]) - s["start"]
        if timedelta(minutes=5) <= elapsed <= gs.MAX_AUTO_DURATION:
            dur = int(elapsed.total_seconds())
    notes = "; ".join(s["texts"])[:500] or None
    sport = s["sport"] or ("gym" if s["sets"] else None)
    if sport == "gym" or s["sets"]:
        names = " ".join(x["name"] for x in s["sets"]).lower()
        focus = next((f for f, rx in _GYM_FOCUS_WORDS if re.search(rx, names)), None)
        return WorkoutCreate(sport="gym", date=day, duration_sec=dur, gym_focus=focus, notes=notes,
                             exercises=gs.group_exercises(s["sets"]), source="telegram")
    if sport:
        return WorkoutCreate(sport=sport, date=day, duration_sec=dur, distance_km=s["distance_km"], notes=notes,
                             source="telegram")
    return None


def heuristic_day(day: date, kept: list[dict]) -> dict:
    """Ricostruzione senza AI: sessioni «inizio … fine», serie di palestra una per messaggio, frasi tipo
    «corsa 10 km 50 min». È anche il paracadute se l'AI non risponde."""
    workouts: list[WorkoutCreate] = []
    ignored: list[int] = []
    session: dict | None = None  # sessione aperta con «inizio»
    loose: dict | None = None  # serie scritte senza «inizio»

    def add_sets(target: dict, sets: list[dict]) -> None:
        for x in sets:
            x["name"] = target["names"].setdefault(gs._norm(x["name"]), x["name"].strip().capitalize())
        target["sets"] += sets

    def close(target: dict | None) -> None:
        if target and (w := _close_session(day, target)):
            workouts.append(w)

    for m in kept:
        t, at = m["text"].strip(), m["sent_at"]
        if sm := START_RX.match(t):
            close(session)
            session = _new_session(at, _sport_of(sm["rest"]))
            continue
        if em := gs.END_RX.match(t):
            target = session or loose
            if not target:
                ignored.append(m["id"])
                continue
            target["end"] = at
            target["dur"] = gs.parse_duration(em["rest"])
            if em["rest"].strip(" .,:-") and target["dur"] is None:
                target["texts"].append(em["rest"].strip(" .,:-"))
            close(target)
            if target is session:
                session = None
            else:
                loose = None
            continue
        target = session or loose
        if rm := gs.REPEAT_RX.match(t):
            if target and target["sets"]:
                n = max(1, min(int(rm["n"]) if rm["n"] else 1, 20))
                target["sets"] += [dict(target["sets"][-1]) for _ in range(n)]
                target["last"] = at
            else:
                ignored.append(m["id"])
            continue
        if not (session and session["sport"] in ("run", "bike", "swim")):
            last_name = target["sets"][-1]["name"] if target and target["sets"] else None
            if sets := gs.parse_entry(t.removeprefix("palestra:").strip(), last_name):
                if target is None:
                    loose = target = _new_session(at, "gym")
                add_sets(target, sets)
                target["last"] = at
                continue
        if session:
            session["last"] = at
            if session["sport"] in ("run", "bike", "swim"):
                p = heuristic_parse(t, day, force_sport=session["sport"])
                if p["workouts"]:
                    w = p["workouts"][0]
                    session["distance_km"] = w.get("distance_km") or session["distance_km"]
                    if w.get("duration_sec"):
                        session["dur"] = w["duration_sec"]
                    if re.sub(r"[\d\s.,:'hkmintuo]+", "", t.lower()):  # c'è altro oltre ai numeri: lo tengo nelle note
                        session["texts"].append(t)
                    continue
            session["texts"].append(t)
            continue
        p = heuristic_parse(t, day)
        if p["workouts"]:
            workouts += [WorkoutCreate(**w) for w in p["workouts"]]
        else:
            ignored.append(m["id"])
    close(session)
    close(loose)
    return {"workouts": [w.model_dump(mode="json") for w in workouts], "ignored": ignored, "comments": ""}


async def _llm_day(day: date, kept: list[dict]) -> dict:
    lines = [f"#{i} [{m['time']}] {m['text']}" for i, m in enumerate(kept, 1)]
    user = (f"Data: {WEEKDAYS[day.weekday()]} {day.isoformat()}\n\nMessaggi della giornata ({len(kept)}):\n"
            + "\n".join(lines))
    data = await llm.complete_json(DIARY_SYSTEM, [{"role": "user", "content": user}], DIARY_SCHEMA,
                                   max_tokens=8000)
    workouts, comments = [], (data.get("comments") or "").strip()
    for w in data.get("workouts", []):
        try:
            workouts.append(WorkoutCreate(**{**w, "source": "telegram"}).model_dump(mode="json"))
        except (ValueError, TypeError) as e:
            log.warning("Allenamento del diario non valido: %s", e)
            comments = (comments + " · " if comments else "") + "un allenamento proposto dall'AI non era valido"
    ignored = [kept[i - 1]["id"] for i in data.get("ignored", []) if isinstance(i, int) and 1 <= i <= len(kept)]
    return {"workouts": workouts, "ignored": ignored, "comments": comments}


async def draft_day(day: date, msgs: list[dict]) -> dict:
    """Proposta per un giorno: {"workouts", "ignored": {id: motivo}, "comments", "provider"}."""
    kept, ignored = preprocess(msgs)
    provider = llm.active_provider() if llm.is_enabled() else "none"
    if not kept:
        res = {"workouts": [], "ignored": [], "comments": ""}
    elif provider == "none":
        res = heuristic_day(day, kept)
    else:
        try:
            res = await _llm_day(day, kept)
        except llm.LLMError as e:
            log.warning("Diario %s: AI non disponibile (%s), uso il parser semplice", day, e)
            res = heuristic_day(day, kept)
            res["comments"] = f"⚠️ AI non disponibile ({e}): proposta ricavata senza AI, controllala."
            provider = "none"
    for i in res["ignored"]:
        ignored.setdefault(i, "non è un allenamento")
    return {"workouts": res["workouts"], "ignored": {str(k): v for k, v in ignored.items()},
            "comments": res["comments"], "provider": provider}


def _open_by_day(db: Session, day: date | None = None) -> dict[date, list[DiaryMessage]]:
    q = select(DiaryMessage).where(DiaryMessage.status.in_(OPEN)).order_by(DiaryMessage.sent_at, DiaryMessage.tg_id)
    if day:
        q = q.where(DiaryMessage.day == day)
    out: dict[date, list[DiaryMessage]] = {}
    for m in db.scalars(q):
        out.setdefault(m.day, []).append(m)
    return out


async def build_drafts(days: set[date] | None = None) -> int:
    """(Ri)elabora i giorni con messaggi cambiati, o quelli indicati in `days`. Ritorna quanti giorni."""
    with session_scope() as db:
        by_day = {d: [_msg_dict(m) for m in ms if m.status == "pending"] for d, ms in _open_by_day(db).items()}
        drafts = {d.day: d.messages_hash for d in db.scalars(select(DiaryDraft))}
        for d in set(drafts) - set(by_day):  # giorni chiusi o svuotati
            db.delete(db.get(DiaryDraft, d))
    todo = {d: ms for d, ms in by_day.items()
            if (days and d in days) or (not days and drafts.get(d) != _hash(ms))}
    if not todo:
        return 0
    sem = asyncio.Semaphore(4)

    async def one(d: date, ms: list[dict]) -> tuple[date, list[dict], dict]:
        async with sem:
            return d, ms, await draft_day(d, ms)

    results = await asyncio.gather(*(one(d, ms) for d, ms in sorted(todo.items())))
    with session_scope() as db:
        for d, ms, draft in results:
            row = db.get(DiaryDraft, d) or DiaryDraft(day=d)
            row.messages_hash, row.provider = _hash(ms), draft.pop("provider")
            row.draft_json = json.dumps(draft, ensure_ascii=False)
            row.created_at = datetime.now()
            db.add(row)
    return len(results)


# ---------------- Vista, conferma, scarto ----------------
def _warnings(db: Session, day: date, workouts: list[dict]) -> list[str]:
    out = []
    existing = list(db.scalars(select(Workout).where(Workout.date == day)))
    for sport in sorted({w["sport"] for w in workouts}):
        same = [w for w in existing if w.sport == sport]
        if not same:
            continue
        src = ", ".join(sorted({w.source for w in same}))
        if sport == "gym":
            out.append(f"Esiste già una sessione di palestra in questo giorno ({src}): salvando ne aggiungi un'altra.")
        else:
            out.append(f"Esiste già un allenamento di {SPORT_LABELS[sport].lower()} in questo giorno ({src}): "
                       "se è lo stesso, salvando aggiungo solo note, RPE e tipo.")
    return out


def pending_days(db: Session) -> list[dict]:
    out = []
    for d, rows in sorted(_open_by_day(db).items(), reverse=True):
        msgs = [_msg_dict(m) for m in rows]
        h = _hash([m for m in msgs if m["status"] == "pending"])
        draft_row = db.get(DiaryDraft, d)
        draft = json.loads(draft_row.draft_json) if draft_row else None
        reasons = (draft or {}).get("ignored", {})
        for m in msgs:
            m["sent_at"] = m["sent_at"].isoformat()
            m["note"] = "escluso da te" if m["status"] == "skipped" else reasons.get(str(m["id"]))
        if draft:
            draft["stale"] = draft_row.messages_hash != h
            draft["provider"] = draft_row.provider
            draft["warnings"] = _warnings(db, d, draft["workouts"])
        out.append({"day": d.isoformat(), "weekday": WEEKDAYS[d.weekday()], "hash": h, "messages": msgs,
                    "draft": draft})
    return out


class DiaryConflict(Exception):
    pass


def _merge_into(w: Workout, data: WorkoutCreate) -> None:
    """Allenamento già presente (es. da Strava): aggiungo solo quello che manca."""
    if data.rpe and not w.rpe:
        w.rpe = data.rpe
    if data.notes and not w.notes:
        w.notes = data.notes
    for f in ("title", "workout_type", "swim_style", "pool_length"):
        if getattr(data, f) and not getattr(w, f):
            setattr(w, f, getattr(data, f))


def confirm_day(db: Session, day: date, workouts: list[WorkoutCreate], expected_hash: str | None) -> dict:
    """Salva gli allenamenti (eventualmente corretti) e chiude il giorno."""
    rows = _open_by_day(db, day).get(day, [])
    if not rows:
        raise DiaryConflict("Nessun messaggio da elaborare per questo giorno.")
    if expected_hash and expected_hash != _hash([_msg_dict(m) for m in rows if m.status == "pending"]):
        raise DiaryConflict("I messaggi di questo giorno sono cambiati: rielabora prima di salvare.")
    created, merged = [], []
    for data in workouts:
        data.source = "telegram"
        match = find_match(db, data, "telegram") if data.sport != "gym" else None
        if match:
            _merge_into(match, data)
            db.flush()
            merged.append(match.id)
        else:
            created.append(create_workout(db, data).id)
    ids = ",".join(map(str, created + merged)) or None
    for m in rows:
        m.status = "saved" if m.status == "pending" else "discarded"
        m.workout_ids = ids
    if draft := db.get(DiaryDraft, day):
        db.delete(draft)
    db.commit()
    return {"created": created, "merged": merged}


def discard_day(db: Session, day: date) -> int:
    rows = _open_by_day(db, day).get(day, [])
    for m in rows:
        m.status = "discarded"
    if draft := db.get(DiaryDraft, day):
        db.delete(draft)
    db.commit()
    return len(rows)


def set_skipped(db: Session, message_id: int, skipped: bool) -> DiaryMessage:
    m = db.get(DiaryMessage, message_id)
    if not m or m.status not in OPEN:
        raise DiaryConflict("Messaggio non trovato o già elaborato.")
    m.status = "skipped" if skipped else "pending"
    db.commit()
    return m


def today_messages(db: Session, day: date | None = None) -> list[DiaryMessage]:
    """Messaggi aperti di un giorno (per /diario e /cancella sul bot)."""
    return _open_by_day(db, day or date.today()).get(day or date.today(), [])


def messages_for_workout(db: Session, workout_id: int) -> list[dict]:
    """Messaggi originali da cui è nato un allenamento (per correggerlo nell'app)."""
    rows = db.scalars(select(DiaryMessage).where(DiaryMessage.workout_ids.like(f"%{workout_id}%"))
                      .order_by(DiaryMessage.sent_at))
    out = []
    for m in rows:
        if str(workout_id) in m.workout_ids.split(","):
            d = _msg_dict(m)
            d["sent_at"] = d["sent_at"].isoformat()
            out.append(d)
    return out
