"""Applicazione FastAPI: API REST + frontend statico + ciclo di vita del bot Telegram."""
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.api import coach, diary, integrations, plans, system, workouts
from backend.config import FRONTEND_DIR
from backend.database import init_db
from backend.telegram_bot.bot import start_bot, stop_bot

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.services import strava

    from backend.services.workouts import backfill_links

    init_db()
    backfill_links()
    await start_bot()
    tasks = [asyncio.create_task(strava.background_loop())]
    yield
    for t in tasks:
        t.cancel()
    for t in tasks:
        with contextlib.suppress(asyncio.CancelledError):
            await t
    await stop_bot()


app = FastAPI(title="Training Hub", version="1.0.0", lifespan=lifespan)
app.include_router(workouts.router)
app.include_router(plans.router)
app.include_router(coach.router)
app.include_router(integrations.router)
app.include_router(system.router)
app.include_router(diary.router)

class _RevalidatedStatic(StaticFiles):
    """JS e CSS sempre ricontrollati (etag → 304 se invariati): dopo un aggiornamento il browser non usa
    più la copia vecchia in cache (es. scheda Diario che non compariva)."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/css", _RevalidatedStatic(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", _RevalidatedStatic(directory=FRONTEND_DIR / "js"), name="js")


@app.get("/", include_in_schema=False)
def index():
    """Pagina con i link a JS/CSS «versionati» (?v=data di modifica): a ogni aggiornamento l'indirizzo cambia
    e il browser scarica per forza la versione nuova, anche se ne aveva una copia in cache."""
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    for path in ("/js/app.js", "/css/app.css"):
        version = int((FRONTEND_DIR / path.lstrip("/")).stat().st_mtime)
        html = html.replace(f'"{path}"', f'"{path}?v={version}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
