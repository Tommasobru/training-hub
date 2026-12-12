# Step 6 — Integrazione Strava (Garmin) e import file FIT

**Data:** 2026-12-12

## Cosa è stato fatto
- Sincronizzazione automatica di **corsa, bici e nuoto** tramite l'API ufficiale di Strava (v3). Il percorso dei dati è Garmin → Garmin Connect → Strava → app.
- Import manuale di **file FIT** (Garmin Connect, "Esporta originale", file `.fit` o `.zip`) come alternativa.
- **Deduplica**: un allenamento già registrato a mano o da Telegram non viene duplicato quando arriva da Strava o da un file FIT.
- Notifica Telegram con feedback del coach quando arriva una nuova attività.
- Migrazione automatica del database: le nuove colonne si aggiungono senza perdere dati.

La palestra **non** viene importata da Strava: si registra da Telegram (vedi Step 8).

## Configurazione (una volta sola)
1. Vai su <https://www.strava.com/settings/api> e crea un'applicazione. Nome e sito sono liberi.
2. In **Authorization Callback Domain** scrivi `localhost`.
3. Copia nel file `.env`:
   ```
   STRAVA_CLIENT_ID=...
   STRAVA_CLIENT_SECRET=...
   ```
4. Spegni e riapri l'app, poi vai su **Impostazioni → Collega Strava** e autorizza (permesso di lettura delle attività).
5. Alla prima connessione vengono importati gli ultimi `STRAVA_BACKFILL_DAYS` giorni (default 120).

## Come funziona
### OAuth (`services/strava.py`)
- `GET /api/strava/connect` porta su Strava con scope `read,activity:read_all` e un parametro `state` casuale contro le richieste contraffatte.
- `GET /api/strava/callback` scambia il codice con i token e li salva nella tabella `strava_account`, poi avvia l'import iniziale in background.
- L'access token scade dopo 6 ore e viene rinnovato in automatico con il refresh token.

### Sincronizzazione
- Le notifiche push di Strava (webhook) richiedono un URL pubblico, quindi in locale si usa il **polling**: un task in background parte con l'app e controlla ogni `STRAVA_SYNC_INTERVAL_MIN` minuti (default 30).
- Sincronizzazione manuale: pulsante **Sincronizza ora**, comando Telegram `/sync`, oppure `POST /api/strava/sync`.
- A ogni giro vengono riscaricati anche gli ultimi 3 giorni, per cogliere le modifiche fatte dopo il caricamento (titolo, tipo di allenamento).

### Mappatura delle attività
| Strava `sport_type` | App | Note |
|---|---|---|
| Run, TrailRun, VirtualRun | Corsa | `workout_type` Strava: 1 → Gara, 2 → Lungo, 3 → Ripetute |
| Ride, GravelRide, EBikeRide | Bici "Strada" | `trainer: true` → "Rulli"; workout_type 11 → Gara |
| VirtualRide | Bici "Rulli" | |
| MountainBikeRide, EMountainBikeRide | Bici "MTB" | |
| Swim | Nuoto | |
| Tutto il resto (palestra, yoga, camminata…) | ignorato | |

Durata = tempo in movimento. La potenza media viene importata solo se misurata da un sensore (`device_watts`), non se stimata da Strava.

### Deduplica (`services/importer.py`)
1. Attività con lo stesso id esterno (`strava:<id>` o `fit:<hash>:<n>`) già presente → si aggiornano le metriche.
2. Allenamento dello stesso giorno e sport con distanza (o durata) entro il **15%**, oppure inserito a mano senza numeri → si **unisce**: le metriche del dispositivo (durata, distanza, FC, dislivello, potenza) sostituiscono quelle inserite a mano, mentre **note e RPE dell'utente restano**.
3. Altrimenti si crea un nuovo allenamento con fonte `strava` o `fit`.

Due sedute lo stesso giorno con distanze diverse restano due allenamenti separati. Lo stesso vale per il collegamento con le sessioni pianificate: ogni nuovo allenamento completa la sessione pianificata dello stesso giorno e sport.

### Import FIT (`services/fit_import.py`)
- Libreria `fitdecode`. Ogni messaggio `session` diventa un allenamento: un'attività multisport (es. brick bici + corsa) genera più allenamenti.
- Dal FIT arrivano anche dati che Strava non dà: **lunghezza vasca** (25m/50m) e **acque libere**, rulli vs strada, trail e tapis roulant.
- I valori non plausibili (FC 0, sentinelle dei dati assenti) vengono ignorati.
- Endpoint: `POST /api/import/fit` (multipart, più file, max 25 MB l'uno).

## Termini d'uso Strava
I termini delle API Strava (in vigore dal 1° giugno 2026) non contengono clausole su AI o machine learning. Impongono che i dati di un utente siano mostrati **solo a quell'utente**, e questa app è locale e personale. L'AI coach invia i tuoi allenamenti al provider AI scelto (Anthropic o OpenAI) per generare le risposte.

## Interfaccia
- **Impostazioni → Strava**: istruzioni di configurazione, Collega/Scollega, Sincronizza ora, Reimporta storico, stato e ultimo errore, import FIT.
- **Allenamenti**: nuova colonna "Fonte" (Strava, FIT, Telegram).

## File toccati
- Nuovi: `backend/services/strava.py`, `backend/services/importer.py`, `backend/services/fit_import.py`, `backend/api/integrations.py`, `tests/test_integrations.py`
- Modificati: `backend/models.py` (colonna `Workout.external_id`, tabella `StravaAccount`), `backend/database.py` (migrazione automatica delle colonne), `backend/config.py`, `backend/main.py` (task di sync), `backend/api/system.py`, `backend/schemas.py`, `frontend/index.html`, `frontend/js/app.js`, `requirements.txt`, `.env.example`
