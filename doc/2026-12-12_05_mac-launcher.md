# Step 5 — Launcher macOS e spegnimento sicuro

**Data:** 2026-12-12

## Cosa è stato fatto
- `create_mac_launcher.sh`: installer completo che crea l'app **"Training Hub.app"** sul Desktop con un'icona personalizzata.
- `scripts/start.sh`: avvio idempotente con apertura del browser.
- `scripts/stop.sh` e `run_app.py --stop`: arresto da terminale.
- Pulsante **⏻ Spegni** nell'interfaccia web (endpoint `POST /api/system/shutdown`).
- `run_app.py`: entry point unico per server FastAPI + bot Telegram, con PID file e log rotanti.

## Installazione
```bash
./create_mac_launcher.sh
```
Lo script:
1. trova Python ≥ 3.11 e crea `.venv`;
2. installa `requirements.txt`;
3. crea `.env` da `.env.example` se manca (permessi 600);
4. inizializza il database;
5. genera l'icona (`scripts/make_icon.py`, solo libreria standard: tre anelli per nuoto/bici/corsa e un punto per la palestra) e la converte in `.icns` con `sips` e `iconutil`;
6. compila l'app AppleScript con `osacompile`, applica l'icona e la firma ad-hoc (necessaria su Apple Silicon dopo la modifica delle risorse).

Con `--no-app` prepara solo l'ambiente, senza creare l'icona.

## Comportamento al doppio click
`Training Hub.app` esegue `scripts/start.sh`, che:
1. controlla `GET /api/system/status`: se l'app è già attiva **apre solo il browser** (niente istanze doppie);
2. altrimenti attiva il `venv` e avvia `run_app.py` in background (`nohup`, output in `logs/launcher.log`);
3. attende fino a 30 s che il server risponda e apre `http://localhost:8000` nel browser predefinito;
4. se l'avvio non riesce mostra una notifica macOS che rimanda a `logs/app.log`.

## Spegnimento
- **Web**: pulsante "⏻ Spegni" nell'header o nella sezione Obiettivi. Il server chiude bot e web in modo ordinato (`uvicorn.Server.should_exit`) e la pagina mostra una schermata di conferma.
- **Terminale**: `./scripts/stop.sh` oppure `.venv/bin/python run_app.py --stop`. Tenta prima lo shutdown via API, poi `SIGTERM` al PID salvato in `data/app.pid`.

## Log
`logs/app.log` (rotazione a 2 MB, 3 file) e `logs/launcher.log`.

## File toccati
- `run_app.py`, `create_mac_launcher.sh`
- `scripts/start.sh`, `scripts/stop.sh`, `scripts/make_icon.py`
- `backend/api/system.py`, `backend/runtime.py`
- `frontend/index.html`, `frontend/js/app.js` (pulsante Spegni e schermata finale)
