"""Entry point: avvia il server FastAPI e il bot Telegram nello stesso processo.

Uso:
    python run_app.py            # avvia (se già in esecuzione, apre solo il browser con --open)
    python run_app.py --open     # avvia e apre il browser
    python run_app.py --stop     # arresta un'istanza in esecuzione
"""
import argparse
import asyncio
import json
import logging
import os
import signal
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler

from backend.config import DATA_DIR, ROOT_DIR, get_settings

PID_FILE = DATA_DIR / "app.pid"
LOG_DIR = ROOT_DIR / "logs"


def _url() -> str:
    s = get_settings()
    return f"http://{s.app_host}:{s.app_port}"


def is_running() -> bool:
    try:
        with urllib.request.urlopen(f"{_url()}/api/system/status", timeout=1.5) as r:
            return json.load(r).get("app") == "training-hub"
    except Exception:
        return False


def stop_running() -> bool:
    try:
        req = urllib.request.Request(f"{_url()}/api/system/shutdown", method="POST")
        urllib.request.urlopen(req, timeout=3)
        return True
    except Exception:
        pass
    if PID_FILE.exists():
        try:
            os.kill(int(PID_FILE.read_text().strip()), signal.SIGTERM)
            return True
        except (ProcessLookupError, ValueError):
            PID_FILE.unlink(missing_ok=True)
    return False


def setup_logging() -> None:
    LOG_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_h = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file_h.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_h)
    root.addHandler(console)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _open_browser_when_ready() -> None:
    for _ in range(60):
        if is_running():
            webbrowser.open(_url())
            return
        time.sleep(0.5)


async def serve() -> None:
    import uvicorn

    from backend import runtime

    s = get_settings()
    config = uvicorn.Config("backend.main:app", host=s.app_host, port=s.app_port, log_config=None)
    server = uvicorn.Server(config)
    runtime.server = server
    await server.serve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Training Hub")
    parser.add_argument("--open", action="store_true", help="apri il browser")
    parser.add_argument("--stop", action="store_true", help="arresta l'app in esecuzione")
    args = parser.parse_args()

    if args.stop:
        print("Arresto inviato." if stop_running() else "Nessuna istanza in esecuzione.")
        return

    if is_running():
        print(f"Training Hub è già in esecuzione su {_url()}")
        if args.open:
            webbrowser.open(_url())
        return

    setup_logging()
    DATA_DIR.mkdir(exist_ok=True)
    PID_FILE.write_text(str(os.getpid()))
    if args.open:
        threading.Thread(target=_open_browser_when_ready, daemon=True).start()
    try:
        asyncio.run(serve())
    finally:
        PID_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
