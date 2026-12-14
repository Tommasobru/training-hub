"""Bot Telegram asincrono (polling), avviato nello stesso event loop del server FastAPI.

Funzioni:
- diario: i messaggi di allenamento («inizio palestra», «squat 8 60kg», «fine») vengono salvati e ricevono solo
  una reazione ✍; quelli scritti ad app spenta (max 24 ore) arrivano all'avvio e vengono salvati in silenzio.
  L'app li elabora con «Sincronizza Telegram» (services/telegram_diary.py)
- domande e richieste → chat con l'AI Coach (memoria condivisa con la web app)
- /inizio, /fine, /annulla, /scarta, /diario, /cancella N, /palestra, /sync, /ai, /oggi, /settimana, /analisi,
  /piano <richiesta>, /reset, /help
- job pianificati: promemoria mattutino e report settimanale
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ReactionEmoji
from telegram.ext import (
    Application,
    ApplicationBuilder,
    ApplicationHandlerStop,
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
from backend.services import gym_session, plan_notify
from backend.services.plans import apply_changes, save_plan
from backend.services.workouts import create_workout
from backend.telegram_bot import notifications
from backend.telegram_bot.formatting import send_markdown

log = logging.getLogger(__name__)

HELP = (
    "🏊‍♂️🚴‍♂️🏃‍♂️🏋️ <b>Training Hub</b>\n\n"
    "Scrivimi in linguaggio naturale:\n"
    "• <i>«inizio palestra»</i>, <i>«squat 8 60kg»</i>, <i>«corsa 10km in 48 minuti, ottime sensazioni»</i> → "
    "lo segno nel diario (✍); lo elaboro e lo salvi dall'app con «Sincronizza Telegram»\n"
    "• <i>«Domani faccio ripetute o lento?»</i> → risponde il coach\n\n"
    "Corsa, bici e nuoto arrivano da soli da Garmin → Strava.\n\n"
    "Comandi:\n"
    "/inizio, /fine — apre e chiude una sessione nel diario\n"
    "/annulla — non considerare il messaggio precedente · /scarta — butta la sessione in corso\n"
    "/diario — messaggi di oggi da elaborare · /cancella N — escludi il messaggio N\n"
    "/palestra &lt;esercizi&gt; — segna una palestra intera nel diario (es. /palestra squat 4x8 60kg, affondi 3x12 16kg)\n"
    "/palestra — mostra l'ultima sessione e ti permette di ripeterla\n"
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
    await update.message.reply_html(HELP + "\n\n" + DIARY_HELP)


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
    await _noted(update)  # finisce nel diario: lo elaboro con «Sincronizza Telegram»


# ---------------- Diario degli allenamenti ----------------
DIARY_HELP = (
    "📝 <b>Diario dell'allenamento</b>\n"
    "Scrivimi come vuoi mentre ti alleni, anche ad app spenta: i messaggi restano nella chat e li elaboro "
    "quando nell'app premi <b>Sincronizza Telegram</b>.\n"
    "• <code>inizio palestra</code> (o <code>inizio corsa</code>…) → apre la sessione\n"
    "• <code>squat 8 60kg</code> · <code>8 65</code> · <code>+1</code> · <code>panca 4x10 50kg</code> · "
    "<code>plank 60s</code> · <code>gambe pesanti</code>\n"
    "• <code>fine</code> (o <code>fine 60 min</code>) → chiude la sessione\n"
    "• <code>annulla</code> → non considerare il messaggio precedente · <code>elimina sessione</code> → "
    "butta tutta la sessione\n"
    "• Se modifichi un messaggio aggiorno il diario. Se lo elimini in Telegram invece non me ne accorgo: "
    "usa «annulla», /cancella N oppure l'app.\n"
    "• /diario → messaggi di oggi · /cancella N → escludi il messaggio N (solo con l'app accesa)\n"
    "⏳ Con l'app spenta Telegram mi conserva i messaggi per 24 ore: riaccendila almeno una volta al giorno."
)
OPEN_SESSION = "diary_open_session"  # app_settings: ora d'inizio della sessione aperta (solo per le risposte del bot)


def _session_open() -> bool:
    from backend.services.settings import get_setting

    started = get_setting(OPEN_SESSION)
    return bool(started) and datetime.now() - datetime.fromisoformat(started) < timedelta(hours=8)


def _set_session(open_: bool) -> None:
    from backend.services.settings import set_setting

    set_setting(OPEN_SESSION, datetime.now().isoformat(timespec="seconds") if open_ else None)


def _record(update: Update) -> None:
    """Salva nel diario il messaggio ricevuto (testo già ripulito dai comandi non pertinenti)."""
    from backend.services import telegram_diary as diary

    msg = update.effective_message
    if msg and msg.text and (text := diary.diary_text(msg.text)):
        diary.record(msg.message_id, msg.date, text)


async def _noted(update: Update) -> None:
    """Salva nel diario e conferma con una reazione ✍ (non genera notifiche)."""
    _record(update)
    try:
        await update.effective_message.set_reaction(ReactionEmoji.WRITING_HAND)
    except Exception:  # reazioni non disponibili: piccolo messaggio
        await update.effective_message.reply_text("📝")


async def _diary_start(update: Update) -> None:
    _record(update)
    _set_session(True)
    await update.effective_message.reply_html(
        f"🏁 Sessione iniziata alle {datetime.now():%H:%M}. Scrivi esercizi e serie come ti viene, "
        "poi «fine». Elaboro tutto quando premi <b>Sincronizza Telegram</b> nell'app.")
    if plan := coach.planned_gym_today():
        await update.effective_message.reply_text("📋 Scheda di oggi:\n" + plan)


async def _diary_end(update: Update) -> None:
    _record(update)
    _set_session(False)
    await update.effective_message.reply_text(
        "✅ Sessione chiusa e segnata nel diario. Apri l'app → Diario → «Sincronizza Telegram» per rivederla e salvarla.")


async def _diary_command(update: Update, text: str) -> bool:
    """Comandi del diario (inizio/fine/annulla/elimina sessione). Ritorna True se gestito."""
    from backend.services import telegram_diary as diary

    if diary.START_RX.match(text):
        await _diary_start(update)
        return True
    if gym_session.END_RX.match(text) and (_session_open() or not text.rstrip().endswith("?")):
        await _diary_end(update)
        return True
    if diary.SCARTA_RX.match(text) or gym_session.DISCARD_RX.match(text):
        _record(update)
        _set_session(False)
        await update.effective_message.reply_text(
            "🗑 Ok: la sessione dall'ultimo «inizio» non verrà considerata quando elaboro il diario.")
        return True
    if gym_session.UNDO_RX.match(text):
        _record(update)
        await update.effective_message.reply_text("↩️ Ok: il messaggio precedente non verrà considerato.")
        return True
    return False


async def cmd_diary_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _guard(update):
        await _diary_start(update)


async def cmd_diary_end(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _guard(update):
        await _diary_end(update)


async def cmd_undo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _guard(update):
        await _diary_command(update, "annulla")


async def cmd_discard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _guard(update):
        await _diary_command(update, "/scarta")


async def _today_list(update: Update) -> list:
    """Messaggi del diario di oggi non ancora elaborati: (id, ora, testo, stato)."""
    from backend.services import telegram_diary as diary

    with session_scope() as db:
        return [(m.id, m.sent_at, m.text, m.status) for m in diary.today_messages(db)]


async def cmd_diary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    rows = await _today_list(update)
    if not rows:
        await update.message.reply_text("📝 Nessun messaggio da elaborare per oggi.")
        return
    lines = [f"📝 Diario di oggi ({len(rows)} messaggi da elaborare):"]
    for i, (_, at, text, st) in enumerate(rows, 1):
        lines.append(f"{i}. {at:%H:%M} {text[:120]}" + (" — escluso" if st == "skipped" else ""))
    lines.append("\nPer escluderne uno: /cancella N (es. /cancella 3). Per rimetterlo: /cancella N di nuovo.")
    await update.message.reply_text("\n".join(lines)[:4000])


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if not context.args:
        await _diary_command(update, "annulla")  # /cancella senza numero = annulla il messaggio precedente
        return
    if not context.args[0].isdigit():
        await update.message.reply_text("Usa /cancella N, con N il numero mostrato da /diario.")
        return
    from backend.services import telegram_diary as diary

    rows = await _today_list(update)
    n = int(context.args[0])
    if not 1 <= n <= len(rows):
        await update.message.reply_text(f"Non c'è il messaggio {n}: oggi ne ho {len(rows)}. Guarda /diario.")
        return
    msg_id, _, text, st = rows[n - 1]
    with session_scope() as db:
        diary.set_skipped(db, msg_id, st != "skipped")
    await update.message.reply_text(("🗑 Escluso" if st != "skipped" else "↩️ Rimesso") + f": «{text[:120]}»")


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


# ---------------- Messaggi arretrati e modifiche ----------------
async def on_backlog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Gruppo -1: i messaggi scritti ad app spenta (consegnati all'avvio, max 24 ore) vanno nel diario in
    silenzio, senza risposte in ritardo. Le modifiche aggiornano il diario. Il resto prosegue normalmente."""
    from backend.services import telegram_diary as diary

    if not _authorized(update):
        return
    if update.edited_message:
        m = update.edited_message
        if m.text:
            diary.record_edit(m.message_id, m.text)
        raise ApplicationHandlerStop
    msg = update.message
    if msg and msg.text and diary.is_backlog(msg.date):
        if text := diary.diary_text(msg.text):
            diary.record(msg.message_id, msg.date, text)
        raise ApplicationHandlerStop


# ---------------- Testo libero ----------------
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    text = update.message.text.strip()
    # Diario: comandi di sessione, poi tutto ciò che sembra allenamento. Le domande («…?») vanno al coach.
    if await _diary_command(update, text):
        return
    if not text.endswith("?"):
        if _session_open() or gym_session.parse_entry(text, "x") or gym_session.REPEAT_RX.match(text):
            await _noted(update)
            return
        await _typing(update, context)
        try:
            parsed = await coach.parse_message(text)
        except llm.LLMError:
            parsed = {"intent": "other", "workouts": []}
        if parsed["intent"] == "log_workout" and parsed["workouts"]:
            await _noted(update)
            return
    if not llm.is_enabled():
        await _noted(update)  # senza AI non c'è coach: resta nel diario, l'elaborazione deciderà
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
        await plan_notify.send_weeks_safe()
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
        await plan_notify.send_weeks_safe()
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
    app.add_handler(MessageHandler(filters.TEXT, on_backlog), group=-1)
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("oggi", cmd_today))
    app.add_handler(CommandHandler("settimana", cmd_week))
    app.add_handler(CommandHandler("analisi", cmd_analysis))
    app.add_handler(CommandHandler("piano", cmd_plan))
    app.add_handler(CommandHandler("adatta", cmd_adapt))
    app.add_handler(CommandHandler("inizio", cmd_diary_start))
    app.add_handler(CommandHandler("fine", cmd_diary_end))
    app.add_handler(CommandHandler("annulla", cmd_undo))
    app.add_handler(CommandHandler("scarta", cmd_discard))
    app.add_handler(CommandHandler("diario", cmd_diary))
    app.add_handler(CommandHandler("cancella", cmd_delete))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("palestra", cmd_gym))
    app.add_handler(CommandHandler("sync", cmd_sync))
    app.add_handler(CommandHandler("ai", cmd_ai))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, on_text))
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
        await app.updater.start_polling(drop_pending_updates=False)  # arretrati (max 24h): finiscono nel diario via on_backlog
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
