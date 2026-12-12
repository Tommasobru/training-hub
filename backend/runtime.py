"""Riferimenti condivisi a runtime (server uvicorn, applicazione Telegram).

Permettono all'API di spegnere il server e di inviare notifiche Telegram.
"""
from typing import Any

server: Any = None  # uvicorn.Server, impostato da run_app.py
telegram_app: Any = None  # telegram.ext.Application, impostato all'avvio del bot
