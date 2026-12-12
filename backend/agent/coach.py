"""AI Coach: chat contestualizzata, analisi, generazione schede, parsing allenamenti, report."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import date, timedelta

from pydantic import ValidationError
from sqlalchemy import select

from backend.agent import llm
from backend.agent.context import WEEKDAYS, build_context, describe_workout
from backend.agent.prompts import (
    ADAPT_SCHEMA,
    ADAPT_SYSTEM,
    CHAT_ACTIONS,
    CHAT_SCHEMA,
    COACH_SYSTEM,
    PARSE_SCHEMA,
    PARSE_SYSTEM,
    PLAN_SCHEMA,
    PLAN_SYSTEM,
    PROGRAM_SCHEMA,
    PROGRAM_SYSTEM,
    STRUCTURE_SCHEMA,
    STRUCTURE_SYSTEM,
)
from backend.config import get_settings
from backend.database import session_scope
from backend.models import SPORT_LABELS, ChatMessage, LLMComparison, PlannedWorkout, Workout
from backend.schemas import AdaptChange, PlanBlock, PlannedExercise, PlannedWorkoutIn, WorkoutCreate

log = logging.getLogger(__name__)
HISTORY_MESSAGES = 20


def _system_with_context() -> str:
    with session_scope() as db:
        ctx = build_context(db, get_settings().coach_history_workouts)
    return f"{COACH_SYSTEM}\n\n# Dati atleta (aggiornati dal database)\n{ctx}"


# ---------------- Chat ----------------
def _history() -> list[dict]:
    with session_scope() as db:
        rows = list(db.scalars(select(ChatMessage).order_by(ChatMessage.id.desc()).limit(HISTORY_MESSAGES)))
        return [{"role": r.role, "content": r.content} for r in reversed(rows)]


async def chat(message: str, channel: str = "web", provider: str | None = None) -> str:
    """Conversazione con memoria condivisa tra web e Telegram."""
    provider = provider or llm.active_provider()
    history = _history()
    with session_scope() as db:
        db.add(ChatMessage(channel=channel, role="user", content=message))
    answer = await llm.complete(_system_with_context(), [*history, {"role": "user", "content": message}],
                                provider=provider)
    with session_scope() as db:
        db.add(ChatMessage(channel=channel, role="assistant", content=answer, provider=provider))
    return answer


# ---------------- Confronto tra provider ----------------
async def _timed(coro) -> dict:
    t0 = time.perf_counter()
    try:
        result = await coro
        return {"ok": True, "result": result, "seconds": round(time.perf_counter() - t0, 1)}
    except llm.LLMError as e:
        return {"ok": False, "error": str(e), "seconds": round(time.perf_counter() - t0, 1)}


async def compare_chat(message: str, providers: list[str]) -> dict:
    """Stessa domanda (stesso contesto e storico) a più provider in parallelo. Non modifica la chat."""
    system = _system_with_context()
    msgs = [*_history(), {"role": "user", "content": message}]
    results = await asyncio.gather(*[_timed(llm.complete(system, msgs, provider=p)) for p in providers])
    answers = {p: {**r, "model": llm.model_for(p)} for p, r in zip(providers, results)}
    return _save_comparison("chat", message, answers)


async def compare_plan(request: str, start: date | None, days: int, providers: list[str]) -> dict:
    results = await asyncio.gather(*[_timed(generate_plan(request, start, days, provider=p)) for p in providers])
    answers = {p: {**r, "model": llm.model_for(p)} for p, r in zip(providers, results)}
    return _save_comparison("plan", request, answers)


def _save_comparison(kind: str, question: str, answers: dict) -> dict:
    with session_scope() as db:
        row = LLMComparison(kind=kind, question=question, answers_json=json.dumps(answers, ensure_ascii=False))
        db.add(row)
        db.flush()
        cid = row.id
    return {"id": cid, "kind": kind, "question": question, "answers": answers}


QUICK_ACTIONS = {
    "analysis": "Analizza i miei ultimi allenamenti: volumi, intensità, progressi e punti deboli. "
                "Chiudi con 3 consigli concreti per la prossima settimana.",
    "overtraining": "Valuta il mio rischio di sovrallenamento o infortunio in base al carico (ACWR), "
                    "alla monotonia e alla progressione dei volumi. Dimmi se devo scaricare.",
    "balance": "Valuta il bilanciamento tra nuoto, bici, corsa e palestra rispetto al mio obiettivo. "
               "Quale disciplina sto trascurando?",
    "race_readiness": "A che punto sono rispetto all'obiettivo gara? Stima realistica e cosa manca.",
}


async def quick_action(action: str, provider: str | None = None) -> str:
    prompt = QUICK_ACTIONS.get(action)
    if not prompt:
        raise llm.LLMError(f"Azione sconosciuta: {action}")
    return await chat(prompt, channel="web", provider=provider)


# ---------------- Generazione schede ----------------
def _ctx() -> str:
    with session_scope() as db:
        return build_context(db, get_settings().coach_history_workouts)


async def generate_plan(request: str, start: date | None = None, days: int = 7, provider: str | None = None,
                        ctx: str | None = None) -> dict:
    start = start or (date.today() + timedelta(days=1))
    end = start + timedelta(days=days - 1)
    ctx = ctx if ctx is not None else _ctx()
    user = (
        f"# Dati atleta\n{ctx}\n\n# Richiesta\n{request}\n\n"
        f"Periodo della scheda: da {WEEKDAYS[start.weekday()]} {start.isoformat()} "
        f"a {WEEKDAYS[end.weekday()]} {end.isoformat()} ({days} giorni)."
    )
    data = await llm.complete_json(PLAN_SYSTEM, [{"role": "user", "content": user}], PLAN_SCHEMA, provider=provider)
    sessions = []
    for s in data.get("sessions", []):
        try:
            sw = PlannedWorkoutIn(**s)
        except ValidationError as e:
            log.warning("Sessione scartata (%s): %s", e.errors()[0]["msg"], s)
            continue
        if start <= sw.date <= end:
            sessions.append(sw.model_dump(mode="json"))
        else:
            log.warning("Sessione fuori periodo scartata: %s", s)
    data["sessions"] = sorted(sessions, key=lambda x: x["date"])
    data["provider"] = provider or llm.active_provider()
    return data


def default_program_start(weeks: int, today: date | None = None) -> date:
    """Una settimana → da domani; piani più lunghi → dal prossimo lunedì (schede allineate alle settimane)."""
    today = today or date.today()
    if weeks <= 1:
        return today + timedelta(days=1)
    return today + timedelta(days=7 - today.weekday())


def _week_slots(start: date, weeks: int) -> list[dict]:
    return [{"week": i + 1, "start_date": (start + timedelta(days=7 * i)).isoformat(),
             "end_date": (start + timedelta(days=7 * i + 6)).isoformat(),
             "phase": None, "focus": None, "target_hours": None, "notes": None} for i in range(weeks)]


async def generate_program(request: str, start: date | None = None, weeks: int = 4,
                           provider: str | None = None) -> dict:
    """Piano di più settimane composto da schede settimanali.

    Fino a 2 settimane: una sola chiamata. Oltre: prima la struttura (fasi e focus per settimana), poi ogni
    settimana viene dettagliata in parallelo, così la risposta non è mai troppo lunga.
    """
    weeks = max(1, min(16, weeks))
    start = start or default_program_start(weeks)
    provider = provider or llm.active_provider()
    ctx = _ctx()
    slots = _week_slots(start, weeks)

    if weeks <= 2:
        data = await generate_plan(request, start, weeks * 7, provider, ctx=ctx)
        data["weeks"] = slots
        data["warnings"] = []
        return data

    end = start + timedelta(days=7 * weeks - 1)
    user = (f"# Dati atleta\n{ctx}\n\n# Richiesta\n{request}\n\n"
            f"Durata: {weeks} settimane, da {WEEKDAYS[start.weekday()]} {start.isoformat()} a "
            f"{WEEKDAYS[end.weekday()]} {end.isoformat()}. La settimana 1 inizia il {start.isoformat()}.")
    outline = await llm.complete_json(PROGRAM_SYSTEM, [{"role": "user", "content": user}], PROGRAM_SCHEMA,
                                      max_tokens=8000, provider=provider)
    by_week = {w.get("week"): w for w in outline.get("weeks", [])}
    for slot in slots:
        o = by_week.get(slot["week"], {})
        slot.update(phase=o.get("phase"), focus=o.get("focus"), target_hours=o.get("target_hours"), notes=o.get("notes"))
    overview = "\n".join(
        f"- Settimana {w['week']} ({w['start_date']} → {w['end_date']}): {w['phase'] or '-'} — {w['focus'] or '-'}"
        + (f" — {w['target_hours']} h" if w["target_hours"] else "") for w in slots
    )

    sem = asyncio.Semaphore(4)

    async def detail(w: dict) -> dict:
        req = (f"{request}\n\n# Piano complessivo «{outline.get('title', '')}»\n{outline.get('summary', '')}\n\n"
               f"{overview}\n\nOra dettaglia SOLO la settimana {w['week']} di {weeks} (fase: {w['phase'] or '-'}). "
               f"Focus: {w['focus'] or '-'}." + (f" Ore totali obiettivo: {w['target_hours']}." if w["target_hours"] else "")
               + (f" Note: {w['notes']}" if w["notes"] else ""))
        async with sem:
            return await generate_plan(req, date.fromisoformat(w["start_date"]), 7, provider, ctx=ctx)

    results = await asyncio.gather(*[detail(w) for w in slots], return_exceptions=True)
    sessions, warnings = [], []
    for w, r in zip(slots, results):
        if isinstance(r, Exception):
            if not isinstance(r, llm.LLMError):
                raise r
            warnings.append(f"Settimana {w['week']}: {r}")
            continue
        sessions += r["sessions"]
        if r.get("summary"):
            w["notes"] = r["summary"]
    if not sessions:
        raise llm.LLMError(warnings[0] if warnings else "Il coach non ha prodotto sessioni valide, riprova.")
    return {"title": outline.get("title", "Piano di allenamento"), "goal": outline.get("goal", ""),
            "summary": outline.get("summary", ""), "weeks": slots, "sessions": sessions,
            "warnings": warnings, "provider": provider}


# ---------------- Adattamento del piano ----------------
def _planned_dict(p: PlannedWorkout) -> dict:
    return {"id": p.id, "date": p.date.isoformat(), "weekday": WEEKDAYS[p.date.weekday()], "sport": p.sport,
            "title": p.title, "description": p.description, "target_duration_min": p.target_duration_min,
            "target_distance_km": p.target_distance_km, "intensity": p.intensity, "completed": p.completed,
            "plan_id": p.plan_id, "exercises": p.exercises, "blocks": p.blocks}


async def adapt_plan(request: str, session_id: int | None = None, days_ahead: int = 7,
                     provider: str | None = None, today: date | None = None) -> dict:
    """Propone modifiche alle sessioni pianificate in base a sensazioni/richieste. Non salva nulla."""
    today = today or date.today()
    provider = provider or llm.active_provider()
    end = today + timedelta(days=max(1, min(14, days_ahead)))
    with session_scope() as db:
        ctx = build_context(db, get_settings().coach_history_workouts, today=today)
        focus = db.get(PlannedWorkout, session_id) if session_id else None
        if focus and focus.date + timedelta(days=3) > end:
            end = focus.date + timedelta(days=3)
        rows = db.scalars(select(PlannedWorkout).where(PlannedWorkout.date >= today, PlannedWorkout.date <= end)
                          .order_by(PlannedWorkout.date, PlannedWorkout.id))
        sessions = [_planned_dict(p) for p in rows]
        focus_line = (f"L'atleta si riferisce in particolare alla sessione id {focus.id} "
                      f"({focus.date.isoformat()}, {focus.title}).\n\n") if focus else ""
    user = (f"# Dati atleta\n{ctx}\n\n# Sessioni pianificate modificabili ({today.isoformat()} → {end.isoformat()})\n"
            f"{json.dumps(sessions, ensure_ascii=False, indent=1) if sessions else 'Nessuna sessione pianificata.'}\n\n"
            f"{focus_line}# Messaggio dell'atleta\n{request}")
    data = await llm.complete_json(ADAPT_SYSTEM, [{"role": "user", "content": user}], ADAPT_SCHEMA,
                                   max_tokens=8000, provider=provider)
    by_id = {s["id"]: s for s in sessions}
    changes = []
    for c in data.get("changes", []):
        try:
            ch = AdaptChange(**c)
        except ValidationError as e:
            log.warning("Modifica scartata (%s): %s", e.errors()[0]["msg"], c)
            continue
        before = by_id.get(ch.planned_id) if ch.planned_id else None
        if ch.action in ("modify", "delete") and (not before or before["completed"]):
            continue
        if ch.action == "add" and not (ch.date and ch.sport and ch.title):
            continue
        if ch.action != "delete" and ch.date and ch.date < today:
            continue
        changes.append({**ch.model_dump(mode="json"), "before": before})
    return {"summary": data.get("summary", ""), "changes": changes, "provider": provider}


# ---------------- Strutturazione delle schede esistenti ----------------
async def structure_sessions(plan_id: int | None = None, provider: str | None = None, batch: int = 8) -> dict:
    """Converte le descrizioni testuali delle sessioni pianificate (senza struttura) in esercizi/fasi.

    Non cambia il contenuto: serve per i piani creati prima della struttura o scritti a mano.
    """
    provider = provider or llm.active_provider()
    with session_scope() as db:
        q = select(PlannedWorkout).where(PlannedWorkout.details_json.is_(None), PlannedWorkout.description.is_not(None),
                                         PlannedWorkout.description != "")
        if plan_id is not None:
            q = q.where(PlannedWorkout.plan_id == plan_id)
        todo = [{"id": p.id, "sport": p.sport, "title": p.title, "description": p.description,
                 "target_duration_min": p.target_duration_min, "target_distance_km": p.target_distance_km,
                 "intensity": p.intensity} for p in db.scalars(q.order_by(PlannedWorkout.date))]
    if not todo:
        return {"structured": 0, "unchanged": 0, "errors": []}

    sem = asyncio.Semaphore(4)
    res = {"structured": 0, "unchanged": 0, "errors": []}

    async def run(chunk: list[dict]) -> None:
        async with sem:
            try:
                data = await llm.complete_json(
                    STRUCTURE_SYSTEM, [{"role": "user", "content": json.dumps(chunk, ensure_ascii=False, indent=1)}],
                    STRUCTURE_SCHEMA, provider=provider)
            except llm.LLMError as e:
                res["errors"].append(str(e))
                return
        ids = {c["id"] for c in chunk}
        with session_scope() as db:
            for item in data.get("sessions", []):
                p = db.get(PlannedWorkout, item.get("id")) if item.get("id") in ids else None
                if not p:
                    continue
                try:
                    ex = [PlannedExercise(**e).model_dump() for e in item.get("exercises", [])]
                    bl = [PlanBlock(**b).model_dump() for b in item.get("blocks", [])]
                except ValidationError as e:
                    log.warning("Struttura scartata per la sessione %s: %s", p.id, e.errors()[0]["msg"])
                    res["unchanged"] += 1
                    continue
                if p.sport == "gym":
                    bl = []
                else:
                    ex = []
                if not (ex or bl):
                    res["unchanged"] += 1
                    continue
                p.exercises, p.blocks = ex, bl
                p.description = (item.get("description") or "").strip() or None
                res["structured"] += 1

    await asyncio.gather(*[run(todo[i:i + batch]) for i in range(0, len(todo), batch)])
    return res


def describe_change(c: dict) -> str:
    """Riga leggibile di una modifica (Telegram e storico chat)."""
    b = c.get("before") or {}
    label = lambda d: f"{date.fromisoformat(d['date']).strftime('%d/%m')} {SPORT_LABELS.get(d['sport'], d['sport'])} — {d['title']}"
    if c["action"] == "delete":
        return f"🗑 {label(b)}"
    after = {**b, **{k: v for k, v in c.items() if k in ("date", "sport", "title") and v}}
    extra = ", ".join(x for x in [c.get("intensity"),
                                  f"{c['target_duration_min']} min" if c.get("target_duration_min") else None,
                                  f"{c['target_distance_km']:g} km" if c.get("target_distance_km") else None] if x)
    line = f"✏️ {label(b)} → {label(after)}" if c["action"] == "modify" else f"➕ {label(after)}"
    return line + (f" ({extra})" if extra else "")


def record_note(text: str, channel: str = "web") -> None:
    """Aggiunge allo storico chat una nota del coach (es. modifiche applicate), così ne resta memoria."""
    with session_scope() as db:
        db.add(ChatMessage(channel=channel, role="assistant", content=text))


# ---------------- Chat con azioni ----------------
def _future_date(v: str | None) -> date | None:
    try:
        d = date.fromisoformat(v) if v else None
    except ValueError:
        return None
    return d if d and d >= date.today() else None


async def chat_with_actions(message: str, channel: str = "web", provider: str | None = None) -> dict:
    """Chat in cui il coach può anche proporre un piano di più settimane o adattare le sessioni pianificate.

    Ritorna {"answer", "action", "plan_draft"?, "adaptation"?}. Le proposte vanno confermate dall'utente.
    """
    provider = provider or llm.active_provider()
    history = _history()
    with session_scope() as db:
        db.add(ChatMessage(channel=channel, role="user", content=message))
    data = await llm.complete_json(_system_with_context() + CHAT_ACTIONS,
                                   [*history, {"role": "user", "content": message}], CHAT_SCHEMA, provider=provider)
    answer = (data.get("reply") or "").strip()
    action = data.get("action") if data.get("action") in ("create_plan", "adapt_plan") else "none"
    result: dict = {"action": action}
    try:
        if action == "create_plan":
            weeks = max(1, min(16, data.get("weeks") or 4))
            plan = await generate_program(data.get("plan_request") or message, _future_date(data.get("start_date")),
                                          weeks, provider)
            result["plan_draft"] = plan
            answer += (f"\n\n📋 *Proposta: «{plan['title']}» — {len(plan['weeks'])} settimane, "
                       f"{len(plan['sessions'])} sessioni (da confermare).*")
        elif action == "adapt_plan":
            ad = await adapt_plan(data.get("adapt_request") or message, days_ahead=data.get("days_ahead") or 7,
                                  provider=provider)
            result["adaptation"] = ad
            answer += f"\n\n{ad['summary']}"
            if ad["changes"]:
                answer += "\n\n🔄 *Modifiche proposte (da confermare):*\n" + "\n".join(
                    f"- {describe_change(c)}" for c in ad["changes"])
    except llm.LLMError as e:
        result["action"] = "none"
        answer += f"\n\n⚠️ Non sono riuscito a preparare la proposta: {e}"
    answer = answer.strip() or "…"
    with session_scope() as db:
        db.add(ChatMessage(channel=channel, role="assistant", content=answer, provider=provider))
    result["answer"] = answer
    return result


# ---------------- Parsing linguaggio naturale → allenamento ----------------
GYM_HINT = ("Il messaggio descrive una sessione di PALESTRA (sport = gym): estrai ogni esercizio con serie, "
            "ripetizioni e carico in kg (es. 'squat 4x8 60kg' → sets 4, reps 8, weight_kg 60; a corpo libero → 0). "
            "Deduci gym_focus dagli esercizi se non indicato.")


async def parse_message(text: str, today: date | None = None, force_sport: str | None = None) -> dict:
    """Ritorna {"intent": ..., "workouts": [WorkoutCreate-compatible dict]}.

    force_sport="gym" (comando /palestra) obbliga l'interpretazione come sessione di palestra.
    """
    today = today or date.today()
    if not llm.is_enabled():
        return heuristic_parse(text, today, force_sport)
    hint = f"{GYM_HINT}\n\n" if force_sport == "gym" else ""
    user = f"{hint}Data di oggi: {WEEKDAYS[today.weekday()]} {today.isoformat()}\n\nMessaggio:\n{text}"
    data = await llm.complete_json(PARSE_SYSTEM, [{"role": "user", "content": user}], PARSE_SCHEMA, max_tokens=4000)
    valid = []
    for w in data.get("workouts", []):
        if force_sport:
            w["sport"] = force_sport
        try:
            valid.append(WorkoutCreate(**{**w, "source": "telegram"}).model_dump(mode="json"))
        except ValidationError as e:
            log.warning("Allenamento estratto non valido: %s", e)
    intent = "log_workout" if force_sport and valid else data.get("intent", "other")
    if intent == "log_workout" and not valid:
        intent = "other"
    return {"intent": intent, "workouts": valid}


_SPORT_WORDS = [
    ("swim", r"nuot|vasca|piscina"),
    ("bike", r"bici|pedal|rulli|ciclis|mtb"),
    ("gym", r"palestra|pesi|squat|panca|stacc|\d+\s*[x×]\s*\d+"),
    ("run", r"cors|corr|run|jogging|lungo|ripetute"),
]
_EXERCISE_RX = re.compile(
    r"^\s*(?P<name>[^\d,;\n]+?)\s+(?P<sets>\d+)\s*[x×]\s*(?P<reps>\d+)"
    r"(?:\s*(?:@|a|con|da)?\s*(?P<kg>\d+(?:[.,]\d+)?)\s*(?:kg|chili)?)?",
    re.I,
)
_GYM_FOCUS_WORDS = [
    ("Forza gambe", r"gamb|squat|affond|leg|stacc"),
    ("Core", r"core|addom|plank"),
    ("Upper body", r"upper|petto|spall|bracci|dorso|panca|trazion|lat"),
    ("Full body", r"full"),
]


def parse_exercises(text: str) -> list[dict]:
    """'squat 4x8 60kg, panca 3x10 @40, plank 3x1' → lista esercizi."""
    out = []
    for chunk in re.split(r"[,;\n]+", text):
        if ":" in chunk:  # "palestra gambe 55 min: squat 4x8 60kg" → "squat 4x8 60kg"
            chunk = chunk.rsplit(":", 1)[1]
        chunk = re.sub(r"^(?:palestra|oggi|ieri|ho fatto)[:\s-]*", "", chunk.strip(), flags=re.I)
        if m := _EXERCISE_RX.match(chunk):
            name = re.sub(r"^(?:gambe|core|upper body|full body)[:\s-]+", "", m["name"].strip(" :-"), flags=re.I)
            out.append({
                "name": name.strip().capitalize()[:80],
                "sets": int(m["sets"]),
                "reps": int(m["reps"]),
                "weight_kg": float(m["kg"].replace(",", ".")) if m["kg"] else None,
            })
    return out


def heuristic_parse(text: str, today: date, force_sport: str | None = None) -> dict:
    """Parser di riserva senza LLM: sport, distanza, tempo, data (oggi/ieri) ed esercizi di palestra."""
    t = text.lower()
    sport = force_sport or next((s for s, rx in _SPORT_WORDS if re.search(rx, t)), None)
    if not sport:
        return {"intent": "question", "workouts": []}
    d = today - timedelta(days=1) if "ieri" in t else today
    dur = None
    if m := re.search(r"(\d+):(\d{2}):(\d{2})", t):
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    elif m := re.search(r"(\d+)\s*h\s*(\d+)?", t):
        dur = int(m.group(1)) * 3600 + int(m.group(2) or 0) * 60
    elif m := re.search(r"(\d+)\s*(?:min|minuti|')", t):
        dur = int(m.group(1)) * 60

    if sport == "gym":
        exercises = parse_exercises(text)
        if not exercises and dur is None:
            return {"intent": "question", "workouts": []}
        focus = next((f for f, rx in _GYM_FOCUS_WORDS if re.search(rx, t)), None)
        w = WorkoutCreate(sport="gym", date=d, duration_sec=dur, gym_focus=focus, exercises=exercises,
                          source="telegram")
        return {"intent": "log_workout", "workouts": [w.model_dump(mode="json")]}

    dist = None
    if m := re.search(r"(\d+(?:[.,]\d+)?)\s*(km|chilometri)", t):
        dist = float(m.group(1).replace(",", "."))
    elif m := re.search(r"(\d+(?:[.,]\d+)?)\s*(m|metri)\b", t):
        dist = float(m.group(1).replace(",", ".")) / 1000
    if dist is None and dur is None:
        return {"intent": "question", "workouts": []}
    w = WorkoutCreate(sport=sport, date=d, distance_km=dist, duration_sec=dur, notes=text[:300], source="telegram")
    return {"intent": "log_workout", "workouts": [w.model_dump(mode="json")]}


def last_gym_session() -> dict | None:
    """Ultima sessione di palestra (per il comando 'ripeti')."""
    with session_scope() as db:
        w = db.scalars(select(Workout).where(Workout.sport == "gym").order_by(Workout.date.desc(), Workout.id.desc())).first()
        if not w:
            return None
        return {
            "id": w.id, "date": w.date.isoformat(), "duration_sec": w.duration_sec, "gym_focus": w.gym_focus,
            "exercises": [{"name": e.name, "sets": e.sets, "reps": e.reps, "weight_kg": e.weight_kg} for e in w.exercises],
        }


# ---------------- Feedback e report ----------------
async def workout_feedback(workout_id: int) -> str:
    with session_scope() as db:
        w = db.get(Workout, workout_id)
        if not w:
            return ""
        desc = describe_workout(w)
    prompt = (f"Ho appena registrato questo allenamento:\n{desc}\n\n"
              "Dammi un feedback breve (max 5 righe): com'è andato rispetto al mio storico e al carico attuale, "
              "e cosa fare nelle prossime 24-48 ore.")
    return await llm.complete(_system_with_context(), [{"role": "user", "content": prompt}], max_tokens=4000)


async def weekly_report() -> str:
    prompt = ("Prepara il mio report settimanale: riepilogo della settimana appena conclusa per disciplina "
              "(numeri), confronto con le settimane precedenti, stato del carico, avanzamento verso l'obiettivo "
              "e priorità per la prossima settimana. Massimo 15 righe.")
    return await llm.complete(_system_with_context(), [{"role": "user", "content": prompt}], max_tokens=6000)


def format_planned_lines(p: PlannedWorkout) -> list[str]:
    """Sessione pianificata in testo semplice (Telegram): intestazione, struttura, note."""
    target = []
    if p.target_distance_km:
        target.append(f"{p.target_distance_km * 1000:.0f} m" if p.sport == "swim" else f"{p.target_distance_km:g} km")
    if p.target_duration_min:
        target.append(f"{p.target_duration_min} min")
    lines = [f"• {SPORT_LABELS.get(p.sport, p.sport)} — {p.title}" + (f" ({', '.join(target)})" if target else "")
             + (f" [{p.intensity}]" if p.intensity else "")]
    for i, e in enumerate(p.exercises, 1):
        sr = f"{e['sets']}×{e['reps']}" if e.get("sets") and e.get("reps") else (e.get("reps") or (f"{e['sets']} serie" if e.get("sets") else ""))
        extra = [x for x in (e.get("load"), f"rec. {e['rest']}" if e.get("rest") else None) if x]
        lines.append(f"   {i}. {e['name']} {sr}".rstrip() + (f" · {' · '.join(extra)}" if extra else "")
                     + (f"\n      ↳ {e['notes']}" if e.get("notes") else ""))
    for b in p.blocks:
        extra = [x for x in (f"{b['duration_min']} min" if b.get("duration_min") else None,
                             (f"{b['distance_km'] * 1000:.0f} m" if p.sport == "swim" else f"{b['distance_km']:g} km")
                             if b.get("distance_km") else None, b.get("target")) if x]
        lines.append(f"   ▸ {b['phase']}: {b['description']}" + (f" ({' · '.join(extra)})" if extra else ""))
    if p.description:
        lines.append(f"   {p.description}")
    return lines


def morning_message(today: date | None = None) -> str:
    """Promemoria mattutino (senza LLM): sessioni pianificate per oggi."""
    today = today or date.today()
    with session_scope() as db:
        planned = list(db.scalars(select(PlannedWorkout).where(PlannedWorkout.date == today)))
        lines = [f"☀️ Buongiorno! Piano di {WEEKDAYS[today.weekday()]} {today.strftime('%d/%m')}:"]
        if not planned:
            lines.append("Nessun allenamento pianificato oggi: giorno di riposo o sessione libera. 😌")
        for p in planned:
            lines.append("")
            lines += format_planned_lines(p)
    return "\n".join(lines)


def planned_gym_today(today: date | None = None) -> str | None:
    """Testo della scheda di palestra pianificata per oggi (promemoria all'inizio della sessione live)."""
    with session_scope() as db:
        rows = list(db.scalars(select(PlannedWorkout).where(PlannedWorkout.date == (today or date.today()),
                                                            PlannedWorkout.sport == "gym")))
        return "\n".join(line for p in rows for line in format_planned_lines(p)) or None
