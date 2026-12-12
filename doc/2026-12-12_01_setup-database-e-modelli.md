# Step 1 — Setup progetto e database

**Data:** 2026-12-12

## Cosa è stato fatto
- Struttura delle cartelle come da specifica (`backend/`, `frontend/`, `doc/`, `scripts/`, `tests/`, `data/`).
  Il progetto vive nella root del repository `training-hub` (equivale a `triathlon-tracker/` della specifica).
- `requirements.txt` con FastAPI, Uvicorn, SQLAlchemy 2, Pydantic 2, python-telegram-bot (con JobQueue), SDK Anthropic, httpx, pytest.
- `.env.example` con tutte le variabili (server, AI coach, Telegram, orari notifiche). `.env` è in `.gitignore`.
- Configurazione centralizzata con `pydantic-settings` (`backend/config.py`).
- Database SQLite in `data/training.db` (creato automaticamente all'avvio) con WAL e foreign key attive.
- Modelli SQLAlchemy per le quattro discipline, i piani di allenamento, gli obiettivi gara e lo storico chat del coach.
- Script `scripts/seed_demo.py` per popolare il DB con 12 settimane di dati di esempio.

## Come funziona

### Modello dati
| Tabella | Scopo |
|---|---|
| `workouts` | Un allenamento di qualsiasi disciplina (`sport` = `run`/`swim`/`bike`/`gym`). I campi specifici di disciplina sono nullable. |
| `exercises` | Esercizi di una sessione di palestra (nome, serie, ripetizioni, carico kg). |
| `goals` | Obiettivo gara (10k, mezza, maratona, triathlon sprint/olimpico/70.3/Ironman) con data e tempo obiettivo. |
| `training_plans` | Scheda/piano (generata dall'AI o manuale). |
| `planned_workouts` | Sessioni pianificate nel calendario, collegabili a un piano e all'allenamento svolto. |
| `chat_messages` | Memoria condivisa delle conversazioni con il coach (web + Telegram). |

Scelte:
- **Una tabella unica per gli allenamenti**: semplifica analytics cross-disciplina (volumi, carico totale) e le query del coach.
- **Distanze sempre in km** nel DB; il nuoto viene inserito e mostrato in metri dall'interfaccia.
- **Metriche derivate come proprietà** (non salvate): passo min/km (corsa), passo /100m (nuoto), velocità km/h, tonnellaggio palestra, carico di allenamento *session-RPE* (minuti × RPE, RPE di default 5).
- Quando si salva un allenamento, se esiste una sessione pianificata stesso giorno e stesso sport non completata, viene marcata come completata e collegata (`services/workouts.py`).

### Configurazione
Copiare `.env.example` in `.env`. `config.py` carica il `.env` anche in `os.environ`, così l'SDK Anthropic trova `ANTHROPIC_API_KEY`.

## File toccati
- `requirements.txt`, `.gitignore`, `.env.example`
- `backend/__init__.py`, `backend/config.py`, `backend/database.py`, `backend/models.py`, `backend/schemas.py`
- `backend/services/__init__.py`, `backend/services/workouts.py`
- `scripts/__init__.py`, `scripts/seed_demo.py`
