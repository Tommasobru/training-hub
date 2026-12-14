# Step 12 — Bot di riserva con l'app spenta (Google Drive + Apps Script)

**Data:** 2026-12-13

## Cosa è stato fatto
Il bot Telegram risponde ai comandi base anche quando l'app sul Mac è spenta o il Mac dorme.
- L'app salva su **Google Drive** (cartella «Training Hub») uno snapshot con: piano di ogni giorno (da 7 giorni fa a 5 settimane avanti), piano delle settimane, prossima scheda di palestra, ultime 3 palestre con i carichi, storico degli ultimi 5 carichi per ogni esercizio con il carico previsto la prossima volta, ultimi allenamenti e obiettivo.
- Su Drive c'è anche una versione leggibile in `.txt`.
- Un piccolo bot su **Google Apps Script** (`cloud_bot/Code.gs`, gratuito) subentra quando l'app non dà segni di vita e risponde con lo snapshot: `/oggi`, `/domani`, `/settimana`, `/prossima`, `/scheda`, `/palestra`, `/carichi <esercizio>`, `/ultimi`, `/obiettivo` e domande libere («che carichi ho fatto a panca?», «cosa faccio giovedì?»).

## Uso
Installazione una tantum: vedi `cloud_bot/README.md`, poi imposta `CLOUD_BOT_URL` e `CLOUD_BOT_SECRET` nel `.env`.
Invio manuale: `POST /api/system/cloud-sync`. Lo stato è in `/api/system/status` → `cloud_bot`.

## Come funziona
- Telegram consegna gli aggiornamenti a un solo lettore. Non usiamo webhook: legge sempre chi fa polling. L'app locale fa polling come prima. Il bot di riserva fa `getUpdates` ogni minuto, ma **solo** se l'ultimo battito dell'app ha più di 5 minuti o se l'app ha segnalato lo spegnimento.
- `services/cloud_mirror.py`:
  - `build_snapshot()` prepara testi già formattati in Python (riusa `format_planned_lines` e `describe_workout`), così Apps Script deve solo scegliere quale testo inviare.
  - `background_loop()` gira ogni `CLOUD_SYNC_INTERVAL_MIN` (2) minuti e invia il battito. Invia lo snapshot completo solo se il suo hash è cambiato, o comunque ogni 6 ore.
  - `go_offline()` parte nel `lifespan` dopo lo stop del bot: invia lo snapshot finale con `online: false`.
- Apps Script:
  - `doPost` verifica `SECRET` e scrive i file su Drive.
  - `poll` dopo aver risposto conferma gli update (`getUpdates` con offset successivo), così l'app non li rielabora alla riaccensione.
  - `answer()` è una funzione pura, testata con node da `tests/test_cloud_mirror.py`.
- I nomi degli esercizi sono normalizzati allo stesso modo in Python (`norm`) e in JS (minuscolo, senza accenti e simboli).

## File toccati
- `backend/services/cloud_mirror.py` (nuovo), `backend/config.py`, `backend/main.py`, `backend/api/system.py`
- `cloud_bot/Code.gs`, `cloud_bot/appsscript.json`, `cloud_bot/README.md` (nuovi)
- `.env.example`, `README.md`
- `tests/test_cloud_mirror.py` (nuovo)
