# Step 9 — Piani di più settimane e adattamento con il coach

**Data:** 2026-12-12

## Cosa è stato fatto
- L'AI Coach crea **piani di più settimane (1-16)** composti da **schede settimanali**, ognuna con fase (Base, Costruzione, Scarico, Tapering…), focus e sessioni. Si salvano nel calendario e compaiono in **Piano → Piani e schede**.
- Il coach **adatta gli allenamenti pianificati** in base alle sensazioni (stanchezza, poco tempo, fastidi, ottima forma): propone modifiche, spostamenti, eliminazioni o sessioni nuove, che si applicano solo dopo conferma.
- Tutto funziona anche **direttamente dalla chat**: il coach capisce da solo se rispondere, creare un piano o adattare il calendario.
- Telegram: `/piano 8 settimane per la mezza`, `/adatta dormito male, gambe pesanti`, oppure testo libero, con i pulsanti ✅ / ❌.

## Uso
- **Chat AI Coach**: *«Fammi un piano di 8 settimane per la mezza, 4 corse e una palestra a settimana»* → anteprima del piano diviso per settimane → 💾 Salva nel calendario.
- **Chat AI Coach**: *«Ho dormito 5 ore e ho le gambe pesanti, adatta l'allenamento di domani»* → modifiche proposte (prima → dopo, con il motivo), selezionabili una per una → ✅ Applica al calendario.
- **Piano**: pulsante **🔄 Adatta con il coach** (rivede i prossimi 3/7/14 giorni) e **🔄** su ogni sessione futura.
- **Genera un piano** (pannello AI Coach): durata da 1 a 16 settimane. Il confronto Anthropic/OpenAI è disponibile fino a 4 settimane.

## Come funziona
- `coach.chat_with_actions()`: la chat web e Telegram chiede al modello un JSON (`CHAT_SCHEMA`) con la risposta e un'azione (`none` | `create_plan` | `adapt_plan`) con i parametri dedotti dalla conversazione. In base all'azione chiama `generate_program()` o `adapt_plan()` e restituisce la proposta (`plan_draft` / `adaptation`). Nello storico chat resta una riga che riassume la proposta.
- `coach.generate_program()`: fino a 2 settimane fa una sola chiamata (`generate_plan`). Oltre, prima imposta la struttura (`PROGRAM_SCHEMA`: fase, focus e ore per settimana), poi dettaglia ogni settimana in parallelo (massimo 4 chiamate contemporanee) con il contesto del piano complessivo. Così la risposta non viene mai troncata. Le settimane che falliscono finiscono in `warnings`. Le sessioni fuori dal periodo vengono scartate. I piani di più settimane partono di default dal lunedì successivo.
- `coach.adapt_plan()`: passa al modello le sessioni pianificate (con id) da oggi ai prossimi N giorni, insieme al contesto dell'atleta, e riceve modifiche `modify` / `delete` / `add` con il motivo (`ADAPT_SCHEMA`). Le modifiche a sessioni completate, sconosciute o nel passato vengono scartate. Non salva nulla.
- `services.plans.apply_changes()` applica le modifiche confermate (`POST /api/coach/apply-adaptation`) e lascia una nota nello storico chat, così il coach ricorda cosa è cambiato.
- Modello dati: nuova colonna `training_plans.weeks_json` (struttura settimanale), aggiunta in automatico dalla migrazione leggera. `TrainingPlanIn` / `TrainingPlanOut` hanno il campo `weeks`.

## Nuovi endpoint
| Metodo | Percorso | Descrizione |
|---|---|---|
| POST | `/api/coach/generate-program` | `{request, weeks, start_date?}` → piano proposto con `weeks` e `sessions` |
| POST | `/api/coach/adapt` | `{request, session_id?, days_ahead}` → `{summary, changes[]}` (ogni modifica con `before`) |
| POST | `/api/coach/apply-adaptation` | `{changes[]}` → conteggi modificate / eliminate / aggiunte |
| POST | `/api/coach/chat` | ora può restituire anche `plan_draft` o `adaptation` |

## File toccati
- `backend/agent/prompts.py` (`CHAT_ACTIONS`, `CHAT_SCHEMA`, `PROGRAM_*`, `ADAPT_*`)
- `backend/agent/coach.py` (`generate_program`, `adapt_plan`, `chat_with_actions`, `describe_change`, `record_note`)
- `backend/api/coach.py`, `backend/services/plans.py`, `backend/models.py`, `backend/schemas.py`
- `backend/telegram_bot/bot.py` (`/adatta`, `/piano N settimane`, proposte dalla chat con pulsanti)
- `frontend/index.html`, `frontend/js/app.js` (piani per settimana, modali di adattamento, generatore con durata in settimane)
- `tests/test_coach_plans.py`
