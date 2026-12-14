# Step 14 — Diario Telegram: allenamenti scritti al bot, elaborati dall'app

**Data:** 2026-12-14

## Cosa è stato fatto
Il bot Telegram diventa il «quaderno» degli allenamenti. Durante la giornata scrivi messaggi liberi («inizio palestra», «squat 8 60kg», «8 65», «+1», «gambe pesanti», «fine»), anche con l'app spenta. Quando apri l'app e premi **Sincronizza Telegram** (scheda **Diario**), un agente rielabora i messaggi di ogni giornata e propone gli allenamenti. Li controlli, li correggi (esercizi, serie, carichi, durata…) e li salvi. Dopo il salvataggio puoi correggerli dalla scheda Allenamenti, dove vedi i messaggi originali.

- **Solo bot, nessun servizio cloud**: l'app usa esclusivamente la Bot API. Non ha accesso al tuo account Telegram né ad altre chat: Telegram consegna al bot solo i messaggi scritti a lui.
- **App spenta**: il bot non risponde e Telegram conserva i messaggi per **24 ore**. Alla riaccensione li riceve tutti, li salva nel diario in silenzio (nessuna risposta in ritardo) e alle domande arretrate non risponde. I messaggi più vecchi di 24 ore vengono scartati da Telegram, quindi l'app va accesa almeno una volta al giorno.
- **App accesa**: i messaggi di allenamento vengono salvati e ricevono solo una reazione ✍. Le domande («…?») e le richieste vanno all'AI Coach come prima.
- Il vecchio flusso con conferma immediata e la «palestra in diretta» sono sostituiti dal diario.

## Uso
App → **Diario** → **🔄 Sincronizza Telegram**. Per ogni giorno vedi i messaggi a sinistra e gli allenamenti ricostruiti (modificabili) a destra. Poi scegli **✅ Salva allenamenti**, **🔁 Rielabora** o **🗑 Scarta giorno**.

Cancellare o correggere quanto scritto:
| Dove | Come |
|---|---|
| Telegram, sempre | `annulla` / `/annulla` / `/cancella` → ignora il messaggio precedente; `elimina sessione` / `/scarta` → ignora tutto dall'ultimo «inizio» |
| Telegram, sempre | modifica il messaggio: il diario si aggiorna (se il giorno non è ancora salvato) |
| Telegram, app accesa | `/diario` → messaggi di oggi numerati; `/cancella N` → escludi (o rimetti) il messaggio N |
| App | ✕ accanto a un messaggio → escluso dall'elaborazione |

Eliminare un messaggio in Telegram **non** basta: Telegram non avvisa i bot delle eliminazioni.

## Come funziona
- **Bot** (`telegram_bot/bot.py`):
  - `start_polling(drop_pending_updates=False)`: all'avvio riceve gli arretrati delle ultime 24 ore.
  - L'handler `on_backlog` (gruppo -1) intercetta i messaggi più vecchi di 2 minuti all'arrivo (`telegram_diary.is_backlog`). Li salva con `record()` e ferma la catena (`ApplicationHandlerStop`): nessuna risposta in ritardo. Intercetta anche le modifiche (`edited_message`), che passano da `record_edit()`.
  - Con l'app accesa, `on_text` salva nel diario (`_noted` → `record` + reazione ✍):
    - i comandi di sessione;
    - i messaggi di una sessione aperta;
    - le serie;
    - ciò che `parse_message` riconosce come allenamento.

    Il resto va al coach.
- **`services/telegram_diary.py`**:
  - `diary_text()` esclude i comandi non pertinenti (`/oggi`, `/piano`…) e trasforma `/palestra x` in «palestra: x». `record()` è idempotente sull'id del messaggio.
  - `preprocess()` applica «annulla» ed «elimina sessione» e mette da parte le domande.
  - `draft_day()`: con l'AI usa `DIARY_SYSTEM`/`DIARY_SCHEMA` (`agent/prompts.py`), un solo prompt per giornata con messaggi numerati e orari. Raggruppa le serie uguali in righe «serie × rip @ kg» e calcola la durata da «inizio» a «fine». Senza AI, o se l'AI non risponde, usa `heuristic_day()`, che riusa i parser di `gym_session` e `heuristic_parse`.
  - Le proposte sono salvate in `diary_drafts` con l'impronta dei messaggi. Se i messaggi cambiano, la proposta risulta «da rielaborare» e un salvataggio con un'impronta vecchia è rifiutato (409).
  - `confirm_day()` crea gli allenamenti (`source = telegram`). Per corsa, bici e nuoto già arrivati da Strava li unisce a quelli esistenti (`find_match`), aggiungendo note, RPE e tipo.
- **API** (`api/diary.py`): `GET /api/diary`, `POST /api/diary/sync`, `POST /api/diary/days/{giorno}/rebuild|confirm|discard`, `POST /api/diary/messages/{id}/skip?skipped=`, `GET /api/diary/workout/{id}`.
- **DB**: nuove tabelle `diary_messages` e `diary_drafts`, create da `init_db()`.

## File toccati
- `backend/services/telegram_diary.py`, `backend/api/diary.py`, `tests/test_diary.py` (nuovi)
- `backend/models.py`, `backend/agent/prompts.py`, `backend/main.py`, `backend/api/system.py`, `backend/telegram_bot/bot.py`
- `frontend/index.html`, `frontend/js/app.js`
- `README.md`, `CLAUDE.md`
