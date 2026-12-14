# Step 13 — Allenamenti scritti con l'app spenta

**Data:** 2026-12-13

## Cosa è stato fatto
Con l'app spenta puoi scrivere i tuoi allenamenti al bot Telegram come sempre. Il bot di riserva (Apps Script) li mette in coda su Google Drive. Quando l'app si riaccende li registra, ti manda il riepilogo con un pulsante per annullarli e li toglie dalla coda.

## Uso
- Messaggi liberi con numeri e unità («10 km in 50 minuti», «2000 m», «45'», «4x8 60kg») → in coda.
- `/palestra <esercizi>` → in coda come palestra; `/registra <testo>` → in coda, qualunque cosa sia.
- Domande riconosciute (`/oggi`, «che carichi ho fatto a squat?») → risposta immediata dallo snapshot.
- Testo non riconosciuto come domanda → in coda. Alla riaccensione, se non risulta un allenamento, viene elencato come «non salvato».

## Come funziona
- **Apps Script**: `route(text, snap, today)` decide tra coda, risposta immediata o snapshot mancante. La coda è `training-hub-inbox.json`, con `{id: update_id, kind, text, date, time}`, dove data e ora sono quelle del messaggio nel fuso dell'atleta. `doPost` restituisce la coda nel campo `inbox` (vuota se `online: false`) e toglie gli id ricevuti in `ack`, sotto `LockService` per non litigare con `poll`.
- **App**: `cloud_mirror.push()` riceve la coda e chiama `process_inbox()`, poi manda subito un secondo POST con `ack`.
  - Ogni messaggio passa da `coach.parse_message(text, today=<data del messaggio>)`, con `force_sport="gym"` per `/palestra`. Senza LLM si usa il parser euristico.
  - Per corsa, bici e nuoto, `importer.find_match` evita doppioni con Strava: completa note, RPE e tipo dell'allenamento esistente.
  - Gli id già registrati sono salvati in `app_settings.cloud_inbox_done` (ultimi 500), quindi una consegna ripetuta, per esempio se l'ack si perde, non duplica nulla.
  - Se l'LLM fallisce l'elaborazione si ferma e riprova al battito successivo, mantenendo l'ordine.
- **Bot**: la callback `offq:del:<id,…>` elimina solo gli allenamenti creati dalla coda, non quelli uniti a Strava.

## File toccati
- `backend/services/cloud_mirror.py`, `backend/telegram_bot/bot.py`
- `cloud_bot/Code.gs`, `cloud_bot/README.md`, `README.md`
- `tests/test_cloud_mirror.py`
