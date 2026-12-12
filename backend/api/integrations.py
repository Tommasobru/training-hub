"""Endpoint REST: Strava (OAuth + sync) e import file FIT."""
import asyncio
import logging
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.services import strava
from backend.services.fit_import import FitError, parse_upload
from backend.services.importer import upsert_external

router = APIRouter(prefix="/api", tags=["integrations"])
log = logging.getLogger(__name__)
MAX_UPLOAD = 25 * 1024 * 1024


# ---------------- Strava ----------------
@router.get("/strava/status")
def strava_status():
    return strava.status()


@router.get("/strava/connect")
def strava_connect():
    try:
        return RedirectResponse(strava.authorize_url())
    except strava.StravaError as e:
        return RedirectResponse(f"/?strava_error={quote(str(e))}#settings")


@router.get("/strava/callback")
async def strava_callback(code: str | None = None, state: str = "", scope: str = "", error: str | None = None):
    if error or not code:
        return RedirectResponse(f"/?strava_error={quote('Autorizzazione annullata su Strava')}#settings")
    try:
        name = await strava.exchange_code(code, state, scope)
    except strava.StravaError as e:
        return RedirectResponse(f"/?strava_error={quote(str(e))}#settings")

    async def _backfill():
        try:
            await strava.sync(full=True)
        except Exception:
            log.exception("Import iniziale Strava fallito")

    asyncio.create_task(_backfill())
    return RedirectResponse(f"/?strava_ok={quote(name)}#settings")


@router.post("/strava/sync")
async def strava_sync(background: BackgroundTasks, full: bool = False):
    try:
        res = await strava.sync(full=full)
    except strava.StravaError as e:
        raise HTTPException(503, str(e))
    if res["new_ids"]:
        background.add_task(strava.notify_new, res["new_ids"])
    return res


@router.post("/strava/disconnect")
async def strava_disconnect():
    await strava.disconnect()
    return {"ok": True}


# ---------------- File FIT ----------------
@router.post("/import/fit")
async def import_fit(files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    result = {"created": 0, "updated": 0, "merged": 0, "skipped": 0, "errors": []}
    for f in files:
        data = await f.read()
        if len(data) > MAX_UPLOAD:
            result["errors"].append(f"{f.filename}: file troppo grande")
            continue
        try:
            items = parse_upload(f.filename or "file.fit", data)
        except FitError as e:
            result["errors"].append(str(e))
            continue
        if not items:
            result["skipped"] += 1
        for ext_id, workout in items:
            action, _ = upsert_external(db, workout, ext_id)
            result[action] += 1
    return result
