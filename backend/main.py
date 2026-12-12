"""Applicazione FastAPI: API REST + frontend statico + ciclo di vita del bot Telegram."""
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api import coach, integrations, plans, system, workouts
from backend.config import FRONTEND_DIR
from backend.database import init_db
from backend.telegram_bot.bot import start_bot, stop_bot

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.services import strava

    init_db()
    await start_bot()
    strava_task = asyncio.create_task(strava.background_loop())
    yield
    strava_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await strava_task
    await stop_bot()


app = FastAPI(title="Training Hub", version="1.0.0", lifespan=lifespan)
app.include_router(workouts.router)
app.include_router(plans.router)
app.include_router(coach.router)
app.include_router(integrations.router)
app.include_router(system.router)

app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})
