# Step 11 — Schede strutturate (esercizi e fasi)

**Data:** 2026-12-12

## Cosa è stato fatto
Le sessioni pianificate non sono più un blocco di testo: hanno una **struttura**.
- **Palestra** → tabella degli esercizi: nome, serie × ripetizioni, carico, recupero e note di esecuzione.
- **Corsa / bici / nuoto** → fasi in ordine (riscaldamento, parte centrale, defaticamento…) con durata, distanza e obiettivo (passo, zona, FC, watt). La parte centrale è evidenziata.

Dove si vede:
- **Calendario**: riquadro compatto con riepilogo («🏋️ 7 esercizi · 12 serie» oppure la parte centrale). Un clic apre la **scheda completa**, con i pulsanti Fatto, Adatta con il coach, Modifica, Elimina.
- **Piani e schede**: ogni sessione delle settimane è cliccabile. Il pulsante **✨ Rendi chiare le schede** converte i piani già salvati (testo → struttura) senza cambiarne il contenuto.
- **Anteprima dei piani generati** e **modifiche proposte** dal coach: mostrano direttamente la struttura.
- **Modifica sessione**: editor di esercizi (palestra) o di fasi (resistenza).
- **Telegram**: `/oggi` e il promemoria mattutino elencano esercizi e fasi. All'«inizio allenamento» il bot mostra la scheda di palestra prevista per oggi.

Corretto anche un bug che esisteva già: nei form, i menu a tendina con opzioni generate (disciplina, tipo di gara, tipo di allenamento…) mostravano la prima opzione invece del valore salvato. Ad esempio una sessione di palestra appariva come «Nuoto» e, salvandola, cambiava disciplina.

## Come funziona
- `planned_workouts.details_json` (nuova colonna) contiene `{"exercises": [...]}` oppure `{"blocks": [...]}`. Il modello espone le proprietà `exercises` e `blocks` (con setter), quindi API, `save_plan` e `PUT /api/planned` funzionano senza codice speciale.
- Schemi: `PlannedExercise` (name, sets, reps testo, load testo, rest testo, notes) e `PlanBlock` (phase, description, duration_min, distance_km, target). I testi troppo lunghi vengono accorciati, non scartati.
- Prompt: `STRUCTURE_RULES` è condiviso tra generazione dei piani (`PLAN_SCHEMA`), adattamento (`ADAPT_SCHEMA`, la struttura viene mantenuta se la modifica non la riporta) e conversione (`STRUCTURE_SYSTEM`).
- `coach.structure_sessions(plan_id)` / `POST /api/coach/structure-sessions?plan_id=`: converte a gruppi di 8 sessioni (massimo 4 chiamate in parallelo), solo le sessioni senza struttura e con descrizione.
- Frontend: `sessionHtml()` genera la vista (con escaping dei testi) e viene usato in tutte le finestre.

## File toccati
- `backend/models.py`, `backend/schemas.py`, `backend/services/plans.py`
- `backend/agent/prompts.py`, `backend/agent/coach.py`, `backend/api/coach.py`, `backend/telegram_bot/bot.py`
- `frontend/index.html`, `frontend/js/app.js`, `frontend/css/app.css`
- `tests/test_coach_plans.py`
