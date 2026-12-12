# Step 4 — Bot Telegram

**Data:** 2026-12-12

## Cosa è stato fatto
- Bot asincrono con `python-telegram-bot` in modalità **polling**: niente webhook, porte pubbliche o ngrok.
- Gira **nello stesso processo e nello stesso event loop** del server FastAPI: parte e si ferma con il ciclo di vita dell'app (`lifespan` in `backend/main.py`).
- Inserimento allenamenti in linguaggio naturale con conferma, chat con il coach, comandi e notifiche pianificate.

## Configurazione
1. Crea il bot con [@BotFather](https://t.me/BotFather) e copia il token in `TELEGRAM_TOKEN` nel file `.env`.
2. Avvia l'app e scrivi `/start` al bot: risponde con il tuo chat id.
3. Inserisci il chat id in `TELEGRAM_CHAT_ID` e riavvia l'app.

**Sicurezza:** il bot risponde solo al chat id configurato; chiunque altro riceve un rifiuto.

## Come funziona
### Utente → App
- **Testo libero**: il messaggio passa al parser AI (`coach.parse_message`).
  - Se descrive uno o più allenamenti (es. *«Oggi ho corso 10km in 48 minuti, ottime sensazioni»*), il bot mostra un'anteprima con passo calcolato e i pulsanti **✅ Salva / ❌ Annulla**. Dopo il salvataggio invia il feedback del coach.
  - Altrimenti il messaggio va al coach. La memoria della chat è condivisa con la web app.
- **Comandi**:
  - `/oggi`: allenamento pianificato per oggi
  - `/settimana`: report settimanale
  - `/analisi`: carico e rischio di sovrallenamento
  - `/piano <richiesta>`: genera una scheda, con anteprima e pulsante per salvarla nel calendario
  - `/reset`: azzera la memoria della chat
  - `/help`: elenco dei comandi
- I messaggi vocali ricevono un avviso: non sono ancora supportati.

### App → Utente (notifiche)
| Notifica | Quando | Configurazione |
|---|---|---|
| Promemoria mattutino con le sessioni del giorno | ogni giorno | `MORNING_REMINDER_TIME` (default 07:00) |
| Report settimanale del coach | giorno e ora configurati | `WEEKLY_REPORT_DAY` (0=lun…6=dom, default 6), `WEEKLY_REPORT_TIME` (default 20:00) |
| Feedback post-allenamento | subito dopo un inserimento dalla web app (in background) o da Telegram | sempre attivo se bot + AI configurati |

Orari nel fuso `TIMEZONE` (default Europe/Rome). Lo scheduler è la JobQueue di python-telegram-bot (APScheduler).

### Formattazione
L'output Markdown del coach viene convertito nell'HTML supportato da Telegram, diviso in blocchi da 3800 caratteri; se Telegram rifiuta l'HTML, il bot invia testo semplice (`telegram_bot/formatting.py`).

### Robustezza
Con un token non valido o senza rete il bot registra l'errore in `logs/app.log`, ma il server web continua a funzionare. Lo stato è visibile nella sezione **Obiettivi → Stato sistema**.

## File toccati
- `backend/telegram_bot/__init__.py`, `backend/telegram_bot/bot.py`, `backend/telegram_bot/notifications.py`, `backend/telegram_bot/formatting.py`
- `backend/main.py` (avvio/arresto bot), `backend/api/workouts.py` (feedback post-inserimento)
