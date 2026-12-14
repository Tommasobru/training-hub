# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Training Hub: a single-user, local macOS web app for tracking run/swim/bike/gym training (marathon and triathlon prep), with an AI Coach and a two-way Telegram bot. The UI, code comments, docstrings, prompts and docs are written in **Italian**: keep new user-facing text and docs in Italian. The original spec is `specifica_progetto_triathlon_gym_tracker.md`.

## Commands

```bash
./create_mac_launcher.sh                 # first-time setup: creates .venv, installs requirements, creates .env and the Desktop icon
.venv/bin/python run_app.py --open       # run server + Telegram bot (no-op that opens the browser if already running)
.venv/bin/python run_app.py --stop       # stop a running instance (or ./scripts/stop.sh)
.venv/bin/python -m scripts.seed_demo    # add 12 weeks of demo data to the DB

.venv/bin/python -m pytest -q                                    # all tests
.venv/bin/python -m pytest -q tests/test_app.py::test_status     # single test
```

There is no linter or build step. The frontend is static (`frontend/index.html` + `js/app.js` + `css/app.css`, using Tailwind, Alpine.js and Chart.js from CDN) and is served by FastAPI.

Runtime files: the DB is `data/training.db` (SQLite in WAL mode), the PID file is `data/app.pid`, and logs go to `logs/app.log` and `logs/launcher.log`. The app answers on `http://127.0.0.1:8000` by default; `/api/system/status` returns `{"app": "training-hub", ...}`, and the launcher scripts use it to check whether the app is running.

## Architecture

**One process, one event loop.** `run_app.py` starts uvicorn on `backend.main:app`. The FastAPI `lifespan` in `backend/main.py` calls `init_db()`, starts the Telegram bot (`telegram_bot.bot.start_bot`, which does nothing without `TELEGRAM_TOKEN`), and starts the Strava background sync loop as an asyncio task. `backend/runtime.py` holds global references to the uvicorn server and the Telegram `Application`, so API endpoints can shut the server down (`/api/system/shutdown`) and services can send Telegram notifications.

**Layers:**
- `backend/api/*`: FastAPI routers. Keep them thin; they use the `get_db` dependency.
- `backend/services/*`: business logic (workouts CRUD and linking to planned workouts, stats/ACWR/goal readiness, plans, Strava OAuth and sync, FIT parsing, key/value app settings).
- `backend/agent/*`: the AI Coach. `llm.py` abstracts over providers (Anthropic / OpenAI / Ollama / none) with `complete()` and `complete_json(schema)`. `context.py` builds a text summary of the athlete's recent history from the DB, which `coach.py` injects into the system prompt on every call. `prompts.py` holds the system prompts and JSON schemas.
- `backend/telegram_bot/*`: commands (`/palestra`, `/sync`, `/ai`, `/piano`, …), confirm/cancel inline keyboards, scheduled jobs (morning reminder, weekly report), and Markdown→Telegram HTML conversion. The bot only answers `TELEGRAM_CHAT_ID`.
- Code outside FastAPI (bot, scheduler, agent, Strava loop) uses `database.session_scope()`, which commits on success. API code uses `get_db()`.

**Key cross-cutting behaviors:**
- **Active LLM provider** = the `app_settings` DB row (set from the UI or `/ai`), falling back to `LLM_PROVIDER` in `.env`. Read it with `llm.active_provider()`. With provider `none`, the coach falls back to heuristic, non-AI paths such as `coach.heuristic_parse` and `parse_exercises` (regex for `name SETSxREPS [@|a|con] LOADkg`). Keep these fallbacks working, because the tests run with the LLM disabled.
- **Chat with actions**: web and Telegram chat go through `coach.chat_with_actions()`, which asks for JSON (`CHAT_SCHEMA`: a reply plus an action, `none` | `create_plan` | `adapt_plan`) and then calls `generate_program()` (an outline, then one detailed week per parallel call) or `adapt_plan()`. Both return proposals only: plans are saved through `POST /api/plans`, and adaptations through `POST /api/coach/apply-adaptation`. Quick actions and comparison mode still use plain-text `coach.chat()` / `llm.complete()`.
- **Telegram diary** (`services/telegram_diary.py`): bot only, with no access to the user's account. The bot saves workout messages to `diary_messages` (`record`) and gives them a ✍ reaction. Messages written while the app was off are delivered at startup by `start_polling(drop_pending_updates=False)`; Telegram keeps them for 24h at most. The group -1 `on_backlog` handler stores them silently so the bot never replies late. Edits update the diary; deletions are invisible to bots. "Sincronizza Telegram" turns each day into a draft (`DIARY_SCHEMA`, or `heuristic_day` without an LLM) that the user reviews and confirms through `/api/diary/*`.
- **Plan in the Telegram chat** (`services/plan_notify.py`): saving a plan, applying an adaptation, the weekly job and `POST /api/plans/send-telegram` all send the current and next week to the bot chat and pin the current week. This is how the plan stays readable while the app is off; there is no cloud component.
- **Chat memory is shared** between web and Telegram (`chat_messages` table, last 20 messages).
- **Comparison mode** runs the same request on several providers in parallel and stores the results in `llm_comparisons` so the user can vote on them.
- **Import dedup** (`services/importer.upsert_external`): activities from Strava/FIT carry `external_id` values like `strava:123`. If the same id exists, device metrics are updated and the user's notes and RPE are kept. Otherwise, a same-day, same-sport workout within 15% distance (or duration) from another source is merged into. Failing both, a new workout is created. Device metrics (`DEVICE_FIELDS`) override manually entered values; descriptive fields (`SOFT_FIELDS`) only fill blanks.
- **Data model**: a single `workouts` table for all sports (sport-specific columns are nullable), plus `exercises` for gym sessions. Distances are always stored in **km**; swimming is entered and shown in meters by the UI. Derived metrics (pace, speed, tonnage, session-RPE `training_load` = minutes × RPE with a default RPE of 5) are model `@property`s, not columns.
- **Migrations**: there is no Alembic. `init_db()` runs `create_all` and then `_add_missing_columns()`, which `ALTER TABLE ADD COLUMN`s any new model column. New columns must therefore be nullable (or have a default), and renames or type changes need manual handling.
- `Settings` (`backend/config.py`) is `lru_cache`d, and `load_dotenv` also exports `.env` into `os.environ` so the Anthropic SDK finds its key (or uses the `ant auth login` profile when the key is empty).

## Tests

Tests are end-to-end through `fastapi.testclient.TestClient` (which runs the lifespan) against a temporary SQLite DB. Each test module sets `DATABASE_URL`, `LLM_PROVIDER=none` and `TELEGRAM_TOKEN=""` in `os.environ` **before** importing `backend`, because the SQLAlchemy engine is created at import time. Follow the same pattern in new test modules. External APIs (Strava, OpenAI) are simulated by monkeypatching, not called.

## Development log convention

Each development step is documented in `doc/` as `YYYY-MM-DD_NN_<slug>.md` (Italian; sections: *Cosa è stato fatto*, *Uso*, *Come funziona*, *File toccati*). When you complete a significant feature, add the next numbered file and update `README.md` if the user-facing behavior changed.
