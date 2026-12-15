# 🏅 Training Hub

Web app locale per macOS per tracciare e analizzare gli allenamenti di **corsa, nuoto, bici e palestra** in preparazione a maratone e triathlon. Include un **AI Coach** che legge il tuo storico e un **bot Telegram** bidirezionale.

- Dashboard con volumi, trend di passo e velocità, tonnellaggio, progressi nei fondamentali (squat, panca, stacchi, military press, trazioni, dip), carico (ACWR) e countdown con prontezza per la gara
- Corsa, bici e nuoto importati in automatico da **Garmin → Strava** (oppure da file FIT), senza doppioni
- **Diario Telegram**: mentre ti alleni scrivi al bot come ti viene ("inizio palestra", "squat 8 60kg", "8 65", "+1", "gambe pesanti", "fine"), **anche con l'app spenta** (Telegram conserva i messaggi per 24 ore: alla riaccensione il bot li recupera). Nell'app, scheda **Diario** → **Sincronizza Telegram**: l'agente rielabora i messaggi di ogni giornata e propone gli allenamenti, che correggi e salvi. Per cancellare: "annulla" / "elimina sessione", con l'app accesa `/diario` e `/cancella N`, oppure ✕ nell'app
- AI Coach con **Anthropic o OpenAI** (o Ollama in locale): chat, analisi del carico, **piani di più settimane divisi in schede**, **adattamento degli allenamenti in base alle sensazioni** (dalla chat, dal calendario o con `/adatta`), **modalità confronto** con voto e profilo atleta personalizzato
- Notifiche Telegram: promemoria mattutino, report settimanale, feedback dopo ogni allenamento
- Icona sul Desktop: doppio click per avviare e pulsante per spegnere
- **L'allenamento svolto sostituisce quello previsto**: quando registri un allenamento (web, Telegram, diario, Strava, FIT) nel giorno e nella disciplina di una sessione pianificata, nel calendario e nel messaggio del piano su Telegram compare quello che hai fatto davvero; il previsto resta consultabile
- **Piano nella chat Telegram**: quando salvi un piano (o applichi un adattamento) il bot ti manda la settimana in corso e la successiva, e fissa in alto quella corrente. Così il piano si consulta anche con l'app spenta. La domenica sera arriva la settimana che inizia; dal calendario c'è il tasto «📤 Invia a Telegram»

## Avvio rapido
```bash
./create_mac_launcher.sh        # crea .venv, installa le dipendenze, crea .env e l'icona sul Desktop
open -e .env                    # inserisci le chiavi (vedi sotto)
```
Poi doppio click su **Training Hub** sul Desktop, oppure:
```bash
.venv/bin/python run_app.py --open
```
Per spegnere: pulsante **⏻ Spegni** nell'app oppure `./scripts/stop.sh`.

Per vedere subito la dashboard con dati finti: `.venv/bin/python -m scripts.seed_demo` (aggiunge 12 settimane di esempio al DB).

## Configurazione (`.env`)
| Variabile | Descrizione |
|---|---|
| `LLM_PROVIDER` | Provider iniziale: `anthropic` (default), `openai`, `ollama` o `none`. Si cambia anche dall'app o con `/ai` |
| `ANTHROPIC_API_KEY` | Chiave API. In alternativa lascia vuoto ed esegui `ant auth login` |
| `LLM_MODEL` / `LLM_EFFORT` | Default `claude-opus-5-5` / `medium` |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_REASONING_EFFORT` | Default `gpt-6.3-astra` / `medium` |
| `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` | Dalla tua app su strava.com/settings/api (callback domain: `localhost`) |
| `STRAVA_SYNC_INTERVAL_MIN`, `STRAVA_BACKFILL_DAYS` | Frequenza della sync (30 min) e storico importato alla prima connessione (120 giorni) |
| `TELEGRAM_TOKEN` | Token da @BotFather |
| `TELEGRAM_CHAT_ID` | Il tuo chat id (scrivi `/start` al bot per scoprirlo) |
| `MORNING_REMINDER_TIME`, `WEEKLY_REPORT_DAY`, `WEEKLY_REPORT_TIME` | Orari delle notifiche |

## Struttura
```
run_app.py               entry point (FastAPI + bot Telegram)
create_mac_launcher.sh   installer + app sul Desktop
backend/                 config, database, modelli, schemi
  api/                   endpoint REST
  services/              allenamenti, statistiche, piani, Strava, import FIT, deduplica
  agent/                 AI Coach (contesto dal DB, prompt, provider LLM)
  telegram_bot/          bot, notifiche, formattazione
frontend/                index.html + css + js (Tailwind, Alpine.js, Chart.js)
scripts/                 start/stop, icona, dati demo
doc/                     documentazione di ogni fase di sviluppo
tests/                   test automatici (pytest)
```
Dati in `data/training.db` (SQLite: per il backup basta copiare il file). Log in `logs/`.

## Test
```bash
.venv/bin/python -m pytest -q
```
