# Step 15 — Piano su Telegram al posto del bot di riserva

**Data:** 2026-12-14

## Cosa è stato fatto
Il bot di riserva su Google Apps Script e Drive (step 12 e 13) è stato **rimosso**. Al suo posto l'app manda il piano direttamente nella chat del bot, così resta consultabile anche con l'app spenta.

L'app invia la **settimana in corso** e la **successiva**, un messaggio per settimana, giorno per giorno, con esercizi e fasi di ogni seduta:
- quando salvi un piano, dal web o con «✅ Salva nel calendario» su Telegram;
- quando applichi un adattamento del coach;
- col tasto **📤 Invia a Telegram** nel calendario (scheda Piano);
- la domenica sera, insieme al report settimanale, quando arriva solo la settimana che inizia.

Il messaggio della settimana è **fissato in alto** nella chat. Quando ne arriva uno nuovo, il bot toglie quello vecchio dai messaggi fissati.

## Uso
Non serve configurare nulla oltre a `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`. Le variabili `CLOUD_BOT_*` del `.env` non servono più e si possono cancellare.

## Come funziona
- `services/plan_notify.py`:
  - `build_weeks()` legge le sessioni pianificate (di tutti i piani) da lunedì a domenica e le formatta con `coach.format_planned_lines`; i giorni senza sessioni compaiono come «riposo».
  - `chunks()` divide i testi lunghi sui giorni, poi sulle righe, per restare sotto il limite di 4096 caratteri di Telegram.
  - `send_weeks()` invia i messaggi senza notifica sonora e fissa il primo; l'id del messaggio fissato è salvato in `app_settings.plan_pinned_message_id`. `send_weeks_safe()` viene usata nei task in background e non fa mai fallire il salvataggio.
- Trigger:
  - `POST /api/plans` (task in background);
  - `POST /api/coach/apply-adaptation`, solo se è stato applicato qualcosa;
  - callback `plan:save` e `adapt:apply` del bot;
  - `notifications.weekly_job`;
  - `POST /api/plans/send-telegram`, che risponde 400 se il bot non è attivo.
- Rimossi: `cloud_bot/`, `services/cloud_mirror.py`, `tests/test_cloud_mirror.py`, le impostazioni `cloud_bot_*`, l'endpoint `/api/system/cloud-sync` e la callback `offq:del`.

## File toccati
- `backend/services/plan_notify.py`, `tests/test_plan_notify.py` (nuovi)
- `backend/api/plans.py`, `backend/api/coach.py`, `backend/api/system.py`, `backend/main.py`, `backend/config.py`
- `backend/telegram_bot/bot.py`, `backend/telegram_bot/notifications.py`
- `frontend/index.html`, `frontend/js/app.js`, `.env.example`, `README.md`, `CLAUDE.md`
