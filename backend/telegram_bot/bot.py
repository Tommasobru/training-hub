"""Bot Telegram asincrono (polling), avviato nello stesso event loop del server FastAPI.

Funzioni:
- testo libero: se descrive un allenamento → anteprima + conferma → salvataggio + feedback coach;
  altrimenti → chat con l'AI Coach (memoria condivisa con la web app)
- /palestra, /sync, /ai, /oggi, /settimana, /analisi, /piano <richiesta>, /reset, /help
- job pianificati: promemoria mattutino e report settimanale
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import delete
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from backend import runtime
from backend.agent import coach, llm
from backend.agent.context import describe_workout
from backend.config import get_settings
from backend.database import session_scope
from backend.models import SPORT_LABELS, ChatMessage, Exercise, Workout
from backend.schemas import AdaptChange, PlannedWorkoutIn, PlanWeek, TrainingPlanIn, WorkoutCreate
from backend.services import gym_session
from backend.services.plans import apply_changes, save_plan
from backend.services.workouts import create_workout
from backend.telegram_bot import notifications
from backend.telegram_bot.formatting import send_markdown

log = logging.getLogger(__name__)

HELP = (
    "🏊‍♂️🚴‍♂️🏃‍♂️🏋️ <b>Training Hub</b>\n\n"
    "Scrivimi in linguaggio naturale:\n"
    "• <i>«Oggi ho corso 10km in 48 minuti, ottime sensazioni»</i> → registro l'allenamento (dopo conferma)\n"
    "• <i>«Domani faccio ripetute o lento?»</i> → risponde il coach\n\n"
    "Corsa, bici e nuoto arrivano da soli da Garmin → Strava.\n\n"
    "Comandi:\n"
    "/palestra &lt;esercizi&gt; — registra la palestra (es. /palestra gambe 55min: squat 4x8 60kg, affondi 3x12 16kg)\n"
    "/palestra — mostra l'ultima sessione e ti permette di ripeterla\n"
    "/inizio — palestra in diretta: scrivi una serie per messaggio (es. «squat 8 60kg»), poi «fine allenamento»\n"
    "/oggi — allenamento pianificato per oggi\n"
    "/settimana — report settimanale del coach\n"
    "/analisi — analisi del carico e consigli\n"
    "/piano &lt;richiesta&gt; — genera un piano (es. /piano 8 settimane per la mezza maratona)\n"
    "/adatta &lt;sensazioni&gt; — adatta i prossimi allenamenti (es. /adatta dormito male, gambe pesanti)\n"
    "/sync — scarica subito le nuove attività da Strava\n"
    "/ai [anthropic|openai|ollama] — mostra o cambia il modello AI\n"
    "/reset — azzera la memoria della chat col coach\n"
    "/help — questo messaggio"
)


def _authorized(update: Update) -> bool:
    allowed = get_settings().telegram_chat_id.strip()
    return bool(allowed) and update.effective_chat is not None and str(update.effective_chat.id) == allowed


async def _guard(update: Update) -> bool:
    if _authorized(update):
        return True
    if update.effective_message:
        await update.effective_message.reply_text(
            "⛔ Bot privato. Il tuo chat id è "
            f"{update.effective_chat.id}: inseriscilo in TELEGRAM_CHAT_ID nel file .env e riavvia l'app."
        )
    return False


async def _typing(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)


# ---------------- Comandi ----------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await update.message.reply_html(HELP)


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await update.message.reply_text(coach.morning_message())


async def cmd_week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await _typing(update, context)
    try:
        await send_markdown(context.bot, update.effective_chat.id, await coach.weekly_report())
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")


async def cmd_analysis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await _typing(update, context)
    try:
        answer = await coach.chat(coach.QUICK_ACTIONS["overtraining"], channel="telegram")
        await send_markdown(context.bot, update.effective_chat.id, answer)
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    with session_scope() as db:
        db.execute(delete(ChatMessage))
    await update.message.reply_text("🧹 Memoria della chat azzerata.")


async def _show_plan(update: Update, context: ContextTypes.DEFAULT_TYPE, plan: dict) -> None:
    context.user_data["pending_plan"] = plan
    lines = [f"📋 **{plan['title']}**", plan.get("summary", "")]
    weeks = plan.get("weeks") or []
    for w in weeks or [None]:
        sess = [s for s in plan["sessions"] if not w or w["start_date"] <= s["date"] <= w["end_date"]]
        if w and len(weeks) > 1:
            lines += ["", f"**Settimana {w['week']}**" + (f" · {w['phase']}" if w.get("phase") else "")]
        else:
            lines.append("")
        for s in sess:
            d = date.fromisoformat(s["date"]).strftime("%a %d/%m")
            lines.append(f"• **{d}** {SPORT_LABELS[s['sport']]} — {s['title']} ({s['intensity']})")
    for warn in plan.get("warnings") or []:
        lines.append(f"⚠️ {warn}")
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Salva nel calendario", callback_data="plan:save"),
        InlineKeyboardButton("❌ Scarta", callback_data="plan:discard"),
    ]])
    await send_markdown(context.bot, update.effective_chat.id, "\n".join(lines), reply_markup=kb)


async def _show_adaptation(update: Update, context: ContextTypes.DEFAULT_TYPE, ad: dict) -> None:
    if not ad["changes"]:
        return
    context.user_data["pending_adapt"] = ad
    lines = ["🔄 **Modifiche proposte**", *[coach.describe_change(c) for c in ad["changes"]]]
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Applica", callback_data="adapt:apply"),
        InlineKeyboardButton("❌ Lascia così", callback_data="adapt:discard"),
    ]])
    await send_markdown(context.bot, update.effective_chat.id, "\n".join(lines), reply_markup=kb)


async def cmd_plan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    request = " ".join(context.args) if context.args else ""
    if not request:
        await update.message.reply_text("Scrivi cosa vuoi, es: /piano 8 settimane per la mezza maratona")
        return
    m = re.search(r"(\d{1,2})\s*settiman", request, re.I)
    weeks = int(m.group(1)) if m else 1
    await update.message.reply_text("🧠 Sto preparando il piano, può richiedere qualche minuto…")
    await _typing(update, context)
    try:
        plan = await coach.generate_program(request, weeks=weeks)
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    await _show_plan(update, context, plan)


async def cmd_adapt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    request = " ".join(context.args) if context.args else ""
    if not request:
        await update.message.reply_text("Dimmi come ti senti, es: /adatta dormito male e gambe pesanti, domani ho poco tempo")
        return
    await _typing(update, context)
    try:
        ad = await coach.adapt_plan(request)
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    await send_markdown(context.bot, update.effective_chat.id, ad["summary"] or "Nessuna modifica necessaria.")
    await _show_adaptation(update, context, ad)


async def _ask_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE, workouts: list[dict],
                       intro: str = "Ho capito questo allenamento:") -> None:
    context.user_data["pending_workouts"] = workouts
    preview = []
    for w in workouts:
        obj = WorkoutCreate(**w)
        tmp = Workout(**obj.model_dump(exclude={"exercises", "source"}))
        tmp.exercises = [Exercise(position=i, **e.model_dump()) for i, e in enumerate(obj.exercises)]
        preview.append("• " + describe_workout(tmp))
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Salva", callback_data="wk:save"),
        InlineKeyboardButton("❌ Annulla", callback_data="wk:cancel"),
    ]])
    await update.effective_message.reply_text(f"{intro}\n\n" + "\n".join(preview) + "\n\nLo salvo?", reply_markup=kb)


async def cmd_gym(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    text = " ".join(context.args) if context.args else ""
    if not text:
        last = coach.last_gym_session()
        if not last:
            await update.message.reply_text(
                "Scrivi la sessione dopo il comando, es:\n"
                "/palestra gambe 55min: squat 4x8 60kg, stacco rumeno 3x10 50kg, plank 3x60s")
            return
        ex = "\n".join(
            f"• {e['name']} {e['sets'] or '?'}x{e['reps'] or '?'}" + (f" {e['weight_kg']:g}kg" if e["weight_kg"] else "")
            for e in last["exercises"]) or "(nessun esercizio)"
        d = date.fromisoformat(last["date"]).strftime("%d/%m")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 Ripeti uguale oggi", callback_data="gym:repeat")]])
        await update.message.reply_text(
            f"🏋️ Ultima palestra ({d}{', ' + last['gym_focus'] if last['gym_focus'] else ''}):\n{ex}\n\n"
            "Per registrarne una nuova: /palestra seguito dagli esercizi.", reply_markup=kb)
        return
    await _typing(update, context)
    try:
        parsed = await coach.parse_message(f"palestra: {text}", force_sport="gym")
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    if not parsed["workouts"]:
        await update.message.reply_text("Non ho riconosciuto gli esercizi. Formato: nome serie x ripetizioni carico, "
                                        "es. squat 4x8 60kg, affondi 3x12 16kg")
        return
    await _ask_confirm(update, context, parsed["workouts"], "🏋️ Sessione di palestra:")


# ---------------- Palestra in diretta ----------------
LIVE_HELP = (
    "Scrivimi ogni serie appena la finisci:\n"
    "• <code>squat 8 60kg</code> → 1 serie da 8 con 60 kg\n"
    "• <code>8 65kg</code> → altra serie dello stesso esercizio\n"
    "• <code>+1</code> o <code>ancora</code> → ripete l'ultima serie (<code>+3</code> tre volte)\n"
    "• <code>panca 4x10 50kg</code> → esercizio intero (4 serie)\n"
    "• <code>plank 60s</code> → serie a tempo\n"
    "• <code>annulla</code> → toglie l'ultima serie · <code>riepilogo</code> → cosa ho segnato\n"
    "• <code>fine allenamento</code> → chiudo e ti chiedo conferma per salvare "
    "(puoi aggiungere la durata: <code>fine allenamento 60 min</code>)\n"
    "• <code>elimina sessione</code> → butto via tutto"
)


async def _live_start(update: Update) -> None:
    state = gym_session.get()
    if state:
        started = datetime.fromisoformat(state["started_at"])
        await update.effective_message.reply_text(
            f"C'è già una sessione aperta dalle {started:%H:%M} ({len(state['sets'])} serie). "
            "Continua a scrivere le serie, oppure «fine allenamento» o «elimina sessione».")
        return
    gym_session.start()
    await update.effective_message.reply_html("🏋️ <b>Sessione di palestra iniziata!</b>\n\n" + LIVE_HELP)
    if plan := coach.planned_gym_today():
        await update.effective_message.reply_text("📋 Scheda di oggi:\n" + plan)


async def _live_finish(update: Update, context: ContextTypes.DEFAULT_TYPE, state: dict, rest: str = "") -> None:
    if not state["sets"]:
        await update.effective_message.reply_text(
            "Non ho ancora nessuna serie. Scrivi gli esercizi oppure «elimina sessione» per chiudere senza salvare.")
        return
    names = " ".join(s["name"] for s in state["sets"]).lower()
    focus = next((f for f, rx in coach._GYM_FOCUS_WORDS if re.search(rx, names)), None)
    workout, warning = gym_session.finish(state, duration_sec=gym_session.parse_duration(rest), focus=focus)
    context.user_data["live_gym"] = True
    intro = "🏁 Fine allenamento! Ecco la sessione:" + (f"\n⚠️ {warning}" if warning else "")
    await _ask_confirm(update, context, [workout], intro)


async def _live_message(update: Update, context: ContextTypes.DEFAULT_TYPE, state: dict, text: str) -> bool:
    """Gestisce un messaggio durante la sessione live. Ritorna False se va passato al flusso normale."""
    reply = update.effective_message.reply_text
    if m := gym_session.END_RX.match(text):
        await _live_finish(update, context, state, m["rest"])
        return True
    if gym_session.DISCARD_RX.match(text):
        gym_session.discard()
        context.user_data.pop("live_gym", None)
        await reply("🗑 Sessione eliminata, non ho salvato nulla.")
        return True
    if gym_session.UNDO_RX.match(text):
        removed = gym_session.undo(state)
        await reply(f"↩️ Tolta: {removed['name']} {gym_session.fmt_set(removed)}" if removed else "Non c'è nulla da togliere.")
        return True
    if gym_session.STATUS_RX.match(text):
        await reply(gym_session.summary(state))
        return True
    if m := gym_session.REPEAT_RX.match(text):
        new = gym_session.repeat_last(state, int(m["n"]) if m["n"] else 1)
        if not new:
            await reply("Non c'è ancora una serie da ripetere: scrivi es. «squat 8 60kg».")
        else:
            await reply(f"✅ {new[0]['name']} · serie {gym_session.set_number(state)}: {gym_session.fmt_set(new[0])}"
                        + (f" (+{len(new)})" if len(new) > 1 else ""))
        return True
    if gym_session.is_stale(state):
        started = datetime.fromisoformat(state["started_at"])
        await reply(f"⚠️ Hai ancora una sessione di palestra aperta dal {started:%d/%m alle %H:%M} "
                    f"({len(state['sets'])} serie): scrivi «fine allenamento» per salvarla o «elimina sessione».")
        return False  # sessione dimenticata: il messaggio segue il flusso normale
    if text.rstrip().endswith("?"):
        return False  # domanda al coach durante la sessione

    sets = gym_session.parse_entry(text, gym_session.last_name(state))
    if sets is None and llm.is_enabled():
        await _typing(update, context)
        try:
            parsed = await coach.parse_message(f"palestra: {text}", force_sport="gym")
        except llm.LLMError:
            parsed = {"workouts": []}
        sets = [{"name": e["name"], "reps": e["reps"] or 0, "weight_kg": e["weight_kg"], "timed": False}
                for w in parsed["workouts"] for e in w.get("exercises", []) for _ in range(max(1, e["sets"] or 1))] or None
    if not sets:
        await reply("Non ho capito 🤔 Scrivi la serie così: «squat 8 60kg», oppure «riepilogo», «annulla», "
                    "«fine allenamento». Se è una domanda per il coach, chiudila con «?».")
        return True
    gym_session.add_sets(state, sets)
    first = sets[0]
    if len(sets) == 1:
        await reply(f"✅ {first['name']} · serie {gym_session.set_number(state)}: {gym_session.fmt_set(first)}")
    else:
        await reply("✅ Segnate " + ", ".join(f"{s['name']} {gym_session.fmt_set(s)}" for s in sets)
                    + f" · totale {len(state['sets'])} serie")
    return True


async def cmd_live_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _guard(update):
        await _live_start(update)


async def cmd_live_end(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    state = gym_session.get()
    if not state:
        await update.message.reply_text("Nessuna sessione aperta. Scrivi /inizio quando cominci.")
        return
    await _live_finish(update, context, state, " ".join(context.args or []))


async def cmd_sync(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from backend.services import strava

    if not strava.status()["connected"]:
        await update.message.reply_text("Strava non è collegato: apri l'app web → Impostazioni → Collega Strava.")
        return
    await _typing(update, context)
    try:
        res = await strava.sync()
    except strava.StravaError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    await update.message.reply_text(
        f"🔄 Strava: {res['created']} nuove, {res['merged']} unite a inserimenti manuali, {res['updated']} aggiornate.")
    if res["new_ids"]:
        await strava.notify_new(res["new_ids"])


async def cmd_ai(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from backend.services.settings import ACTIVE_PROVIDER, set_setting

    if context.args:
        choice = context.args[0].lower()
        if choice not in (*llm.PROVIDERS, "none"):
            await update.message.reply_text("Usa: /ai anthropic | openai | ollama")
            return
        set_setting(ACTIVE_PROVIDER, choice)
    info = llm.describe()
    others = ", ".join(f"{a['label']} ({a['model']})" for a in info["available"] if a["key"] != info["provider"])
    await update.message.reply_text(
        f"🤖 Modello attivo: {info['label']}" + (f" — {info['model']}" if info["model"] else "")
        + f"\nAltri: {others}\nCambia con /ai anthropic | openai | ollama")


# ---------------- Testo libero ----------------
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    text = update.message.text.strip()
    if gym_session.START_RX.match(text):
        await _live_start(update)
        return
    state = gym_session.get()
    if state and await _live_message(update, context, state, text):
        return
    await _typing(update, context)
    try:
        parsed = await coach.parse_message(text)
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return

    if parsed["intent"] == "log_workout" and parsed["workouts"]:
        await _ask_confirm(update, context, parsed["workouts"])
        return

    if not llm.is_enabled():
        await update.message.reply_text("AI Coach disattivato (LLM_PROVIDER=none). Posso solo registrare allenamenti.")
        return
    try:
        res = await coach.chat_with_actions(text, channel="telegram")
    except llm.LLMError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    if res.get("plan_draft"):
        await send_markdown(context.bot, update.effective_chat.id, res["answer"].split("\n\n📋")[0])
        await _show_plan(update, context, res["plan_draft"])
    elif res.get("adaptation") and res["adaptation"]["changes"]:
        await send_markdown(context.bot, update.effective_chat.id, res["answer"].split("\n\n🔄")[0])
        await _show_adaptation(update, context, res["adaptation"])
    else:
        await send_markdown(context.bot, update.effective_chat.id, res["answer"])


async def on_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await update.message.reply_text("🎙️ I messaggi vocali non sono ancora supportati: scrivimi un messaggio di testo.")


# ---------------- Bottoni inline ----------------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _authorized(update):
        await query.answer("Non autorizzato", show_alert=True)
        return
    await query.answer()
    action = query.data

    if action == "wk:save":
        pending = context.user_data.pop("pending_workouts", None)
        if not pending:
            await query.edit_message_text("Nessun allenamento in attesa.")
            return
        ids = []
        with session_scope() as db:
            for w in pending:
                ids.append(create_workout(db, WorkoutCreate(**{**w, "source": "telegram"})).id)
        if context.user_data.pop("live_gym", False):
            gym_session.discard()
        await query.edit_message_text(query.message.text.replace("Lo salvo?", "✅ Salvato!"))
        if llm.is_enabled():
            await _typing(update, context)
            try:
                fb = await coach.workout_feedback(ids[-1])
                await send_markdown(context.bot, update.effective_chat.id, fb)
            except llm.LLMError as e:
                log.warning("Feedback non disponibile: %s", e)
    elif action == "gym:repeat":
        last = coach.last_gym_session()
        if not last:
            await query.edit_message_text("Nessuna sessione da ripetere.")
            return
        w = WorkoutCreate(sport="gym", date=date.today(), duration_sec=last["duration_sec"],
                          gym_focus=last["gym_focus"], exercises=last["exercises"], source="telegram")
        await query.edit_message_reply_markup(None)
        await _ask_confirm(update, context, [w.model_dump(mode="json")],
                           "🔁 Copia dell'ultima sessione per oggi (se hai cambiato carichi, rimandala con /palestra):")
    elif action == "wk:cancel":
        context.user_data.pop("pending_workouts", None)
        if context.user_data.pop("live_gym", False) and gym_session.get():
            await query.edit_message_text("❌ Non ho salvato. La sessione è ancora aperta: puoi aggiungere o togliere "
                                          "serie («annulla»), poi riscrivere «fine allenamento», oppure «elimina sessione».")
            return
        await query.edit_message_text("❌ Annullato, non ho salvato nulla.")
    elif action == "plan:save":
        plan = context.user_data.pop("pending_plan", None)
        if not plan:
            await query.edit_message_text("Nessuna scheda in attesa.")
            return
        with session_scope() as db:
            saved = save_plan(db, TrainingPlanIn(
                title=plan["title"], goal=plan.get("goal"), summary=plan.get("summary"), created_by="ai",
                weeks=[PlanWeek(**w) for w in plan.get("weeks") or []],
                sessions=[PlannedWorkoutIn(**s) for s in plan["sessions"]],
            ))
            n = len(saved.sessions)
        await query.edit_message_reply_markup(None)
        await context.bot.send_message(update.effective_chat.id, f"✅ Scheda salvata nel calendario ({n} sessioni).")
    elif action == "plan:discard":
        context.user_data.pop("pending_plan", None)
        await query.edit_message_reply_markup(None)
        await context.bot.send_message(update.effective_chat.id, "Scheda scartata.")
    elif action == "adapt:apply":
        ad = context.user_data.pop("pending_adapt", None)
        if not ad:
            await query.edit_message_text("Nessuna modifica in attesa.")
            return
        with session_scope() as db:
            res = apply_changes(db, [AdaptChange(**{k: v for k, v in c.items() if k != "before"}) for c in ad["changes"]])
        coach.record_note(f"✅ Modifiche applicate al calendario: {res['modified']} modificate, "
                          f"{res['added']} aggiunte, {res['deleted']} eliminate.", channel="telegram")
        await query.edit_message_reply_markup(None)
        await context.bot.send_message(update.effective_chat.id, "✅ Calendario aggiornato.")
    elif action == "adapt:discard":
        context.user_data.pop("pending_adapt", None)
        await query.edit_message_reply_markup(None)
        await context.bot.send_message(update.effective_chat.id, "Ok, lascio il piano com'è.")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Errore nel bot Telegram", exc_info=context.error)


# ---------------- Ciclo di vita ----------------
def _parse_time(value: str, tz: ZoneInfo) -> time:
    h, m = (int(x) for x in value.split(":"))
    return time(hour=h, minute=m, tzinfo=tz)


def build_application() -> Application:
    s = get_settings()
    app = ApplicationBuilder().token(s.telegram_token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("oggi", cmd_today))
    app.add_handler(CommandHandler("settimana", cmd_week))
    app.add_handler(CommandHandler("analisi", cmd_analysis))
    app.add_handler(CommandHandler("piano", cmd_plan))
    app.add_handler(CommandHandler("adatta", cmd_adapt))
    app.add_handler(CommandHandler("inizio", cmd_live_start))
    app.add_handler(CommandHandler("fine", cmd_live_end))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("palestra", cmd_gym))
    app.add_handler(CommandHandler("sync", cmd_sync))
    app.add_handler(CommandHandler("ai", cmd_ai))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    tz = ZoneInfo(s.timezone)
    jq = app.job_queue
    jq.run_daily(notifications.morning_job, _parse_time(s.morning_reminder_time, tz), name="morning")
    # python-telegram-bot usa 0=domenica…6=sabato; in .env 0=lunedì…6=domenica
    ptb_day = (s.weekly_report_day + 1) % 7
    jq.run_daily(notifications.weekly_job, _parse_time(s.weekly_report_time, tz), days=(ptb_day,), name="weekly")
    return app


async def start_bot() -> None:
    s = get_settings()
    if not s.telegram_token:
        log.info("TELEGRAM_TOKEN non impostato: bot disattivato")
        return
    try:
        app = build_application()
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=False)
        runtime.telegram_app = app
        log.info("Bot Telegram avviato (polling) alle %s", datetime.now().strftime("%H:%M"))
    except Exception:
        log.exception("Impossibile avviare il bot Telegram (token valido? connessione?)")
        runtime.telegram_app = None


async def stop_bot() -> None:
    app = runtime.telegram_app
    if app is None:
        return
    try:
        if app.updater and app.updater.running:
            await app.updater.stop()
        await app.stop()
        await app.shutdown()
    finally:
        runtime.telegram_app = None
