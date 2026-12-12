# Step 7 — OpenAI come secondo provider, modalità confronto e profilo atleta

**Data:** 2026-12-12

## Cosa è stato fatto
- **OpenAI** aggiunto come provider dell'AI Coach, accanto ad Anthropic e Ollama.
- **Provider attivo modificabile senza riavvio**: dall'app (Impostazioni o menu nella chat del coach) o da Telegram (`/ai openai`). La scelta è salvata nel DB.
- **Modalità confronto**: la stessa domanda, o la stessa richiesta di scheda, va in parallelo ad Anthropic e OpenAI. Le risposte compaiono affiancate con i tempi e puoi votare la migliore. I voti sono riassunti in Impostazioni.
- **Profilo atleta**: testo libero (es. le note della tua sezione allenamenti su ChatGPT) che il coach legge a ogni risposta, con qualsiasi provider.

## Configurazione
Nel file `.env`:
```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-6.3-astra          # flagship OpenAI (dicembre 2026)
OPENAI_REASONING_EFFORT=medium      # low | medium | high | xhigh | max
```
Lato Anthropic restano `ANTHROPIC_API_KEY` (oppure `ant auth login`), `LLM_MODEL=claude-opus-5-5` e `LLM_EFFORT=medium`. `LLM_PROVIDER` è il provider predefinito finché non lo cambi dall'app.

Per un confronto equo vengono messi di fronte i due modelli di punta (`claude-opus-5-5` e `gpt-6.3-astra`) con lo stesso livello di ragionamento (`medium`), lo stesso prompt di sistema, lo stesso contesto dal DB e lo stesso storico chat.

**Nota:** l'abbonamento ChatGPT e l'API OpenAI sono separati. L'API si paga a consumo su platform.openai.com e non vede i progetti né la memoria di ChatGPT; per questo esiste il campo Profilo atleta.

## Come funziona
### Provider OpenAI (`agent/llm.py`)
- SDK ufficiale `openai`, **Responses API** (`client.responses.create`) con `instructions` (prompt di sistema), `input` (messaggi), `reasoning.effort` e `store=False`, così le conversazioni non vengono conservate lato OpenAI.
- Output strutturati (schede, parsing): `text.format = {type: "json_schema", strict: true}` con gli stessi schemi JSON usati per Anthropic.
- Errori gestiti: chiave mancante o non valida, modello inesistente, credito esaurito o rate limit, rete, risposta troncata, filtro contenuti, rifiuto.

### Confronto (`agent/coach.py`)
- `compare_chat()` e `compare_plan()` lanciano le richieste in parallelo (`asyncio.gather`) e misurano il tempo di ciascuna.
- Se un provider fallisce, l'altro mostra comunque la sua risposta e per il primo compare l'errore.
- Le risposte di confronto **non** finiscono nella memoria della chat, per non condizionare le conversazioni successive. Vengono salvate nella tabella `llm_comparisons` con il voto.
- Per le schede: anteprima affiancata, voto, e "Usa questa" apre la scheda scelta nell'anteprima normale per salvarla nel calendario.

### Endpoint
| Metodo | Percorso | Descrizione |
|---|---|---|
| GET/PUT | `/api/coach/settings` | Provider attivo e profilo atleta |
| POST | `/api/coach/chat`, `/quick`, `/generate-plan` | Accettano `provider` opzionale |
| POST | `/api/coach/compare` | Confronto su una domanda |
| POST | `/api/coach/compare-plan` | Confronto su una scheda |
| POST | `/api/coach/compare/{id}/vote` | Voto (`anthropic`, `openai` o `pari`) |
| GET | `/api/coach/compare/stats` | Riepilogo dei voti |

Ogni messaggio del coach in chat mostra quale provider ha risposto (colonna `chat_messages.provider`).

## File toccati
- `backend/agent/llm.py` (provider OpenAI, provider attivo da DB), `backend/agent/coach.py` (provider per richiesta, confronto), `backend/agent/context.py` (profilo atleta)
- `backend/api/coach.py` (impostazioni, confronto, voti)
- Nuovo: `backend/services/settings.py`; `backend/models.py` (tabelle `AppSetting`, `LLMComparison`, colonna `ChatMessage.provider`)
- `backend/config.py`, `.env.example`, `requirements.txt`
- `frontend/index.html`, `frontend/js/app.js`
