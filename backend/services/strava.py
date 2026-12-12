"""Integrazione Strava (API ufficiale v3): OAuth, refresh token, sincronizzazione attività.

Flusso: Garmin → (sync automatico Garmin Connect) → Strava → questa app.
Le notifiche push di Strava (webhook) richiedono un URL pubblico: in locale si usa il polling
(sincronizzazione ogni STRAVA_SYNC_INTERVAL_MIN minuti + pulsante / comando /sync).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select

from backend.config import get_settings
from backend.database import session_scope
from backend.models import StravaAccount
from backend.schemas import WorkoutCreate
from backend.services.importer import upsert_external

log = logging.getLogger(__name__)

AUTH_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
DEAUTH_URL = "https://www.strava.com/oauth/deauthorize"
API = "https://www.strava.com/api/v3"
SCOPE = "read,activity:read_all"
OVERLAP_SEC = 3 * 86400  # ri-scarica gli ultimi 3 giorni per cogliere modifiche tardive

RUN_TYPES = {"Run": None, "TrailRun": "Trail", "VirtualRun": "Tapis roulant"}
RIDE_TYPES = {
    "Ride": "Strada", "GravelRide": "Strada", "VirtualRide": "Rulli",
    "MountainBikeRide": "MTB", "EMountainBikeRide": "MTB", "EBikeRide": "Strada", "Velomobile": "Strada",
}
SWIM_TYPES = {"Swim"}

_pending_states: dict[str, float] = {}
_sync_lock = asyncio.Lock()


class StravaError(Exception):
    pass


# ---------------- Configurazione / stato ----------------
def is_configured() -> bool:
    s = get_settings()
    return bool(s.strava_client_id and s.strava_client_secret)


def redirect_uri() -> str:
    # Strava accetta come callback il dominio registrato: "localhost"
    return f"http://localhost:{get_settings().app_port}/api/strava/callback"


def status() -> dict:
    with session_scope() as db:
        acct = _account(db)
        return {
            "configured": is_configured(),
            "connected": acct is not None,
            "athlete": acct.athlete_name if acct else None,
            "last_sync_at": acct.last_sync_at.isoformat() + "Z" if acct and acct.last_sync_at else None,
            "last_error": acct.last_error if acct else None,
            "interval_min": get_settings().strava_sync_interval_min,
            "redirect_uri": redirect_uri(),
        }


def _account(db) -> StravaAccount | None:
    return db.scalars(select(StravaAccount)).first()


# ---------------- OAuth ----------------
def authorize_url() -> str:
    if not is_configured():
        raise StravaError("Imposta STRAVA_CLIENT_ID e STRAVA_CLIENT_SECRET nel file .env e riavvia l'app.")
    now = time.time()
    for k, t in list(_pending_states.items()):
        if now - t > 900:
            _pending_states.pop(k, None)
    state = secrets.token_urlsafe(16)
    _pending_states[state] = now
    params = {
        "client_id": get_settings().strava_client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "approval_prompt": "auto",
        "scope": SCOPE,
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, state: str, scope: str) -> str:
    if state not in _pending_states:
        raise StravaError("Richiesta di autorizzazione scaduta o non valida: riprova da \"Collega Strava\".")
    _pending_states.pop(state, None)
    if "activity:read" not in (scope or ""):
        raise StravaError("Serve il permesso di lettura delle attività: riautorizza lasciando la spunta sulle attività.")
    s = get_settings()
    data = await _token_request({
        "client_id": s.strava_client_id, "client_secret": s.strava_client_secret,
        "code": code, "grant_type": "authorization_code",
    })
    athlete = data.get("athlete") or {}
    name = f"{athlete.get('firstname', '')} {athlete.get('lastname', '')}".strip() or None
    with session_scope() as db:
        old = _account(db)
        if old:
            db.delete(old)
            db.flush()
        db.add(StravaAccount(
            athlete_id=athlete.get("id", 0), athlete_name=name, access_token=data["access_token"],
            refresh_token=data["refresh_token"], expires_at=data["expires_at"], scope=scope,
        ))
    return name or "atleta"


async def _token_request(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(TOKEN_URL, data=payload)
    if r.status_code != 200:
        raise StravaError(f"Errore autenticazione Strava ({r.status_code}): {r.text[:200]}")
    return r.json()


async def _access_token() -> str:
    with session_scope() as db:
        acct = _account(db)
        if not acct:
            raise StravaError("Strava non collegato.")
        if acct.expires_at > time.time() + 120:
            return acct.access_token
        refresh = acct.refresh_token
    s = get_settings()
    data = await _token_request({
        "client_id": s.strava_client_id, "client_secret": s.strava_client_secret,
        "grant_type": "refresh_token", "refresh_token": refresh,
    })
    with session_scope() as db:
        acct = _account(db)
        acct.access_token = data["access_token"]
        acct.refresh_token = data["refresh_token"]
        acct.expires_at = data["expires_at"]
    return data["access_token"]


async def disconnect() -> None:
    try:
        token = await _access_token()
        async with httpx.AsyncClient(timeout=20) as client:
            await client.post(DEAUTH_URL, data={"access_token": token})
    except Exception:
        log.warning("Deautorizzazione Strava non riuscita (procedo comunque)", exc_info=True)
    with session_scope() as db:
        acct = _account(db)
        if acct:
            db.delete(acct)


# ---------------- Mappatura attività ----------------
def map_activity(a: dict) -> WorkoutCreate | None:
    """SummaryActivity Strava → WorkoutCreate. None per sport non gestiti (palestra si inserisce a mano)."""
    st = a.get("sport_type") or a.get("type")
    if st in RUN_TYPES:
        sport = "run"
    elif st in RIDE_TYPES:
        sport = "bike"
    elif st in SWIM_TYPES:
        sport = "swim"
    else:
        return None

    wt = a.get("workout_type")
    workout_type = None
    if sport == "run":
        workout_type = {1: "Gara", 2: "Lungo", 3: "Ripetute"}.get(wt)
    elif sport == "bike":
        workout_type = "Gara" if wt == 11 else ("Rulli" if a.get("trainer") else RIDE_TYPES.get(st))

    notes = RUN_TYPES.get(st) if sport == "run" else None
    distance_m = a.get("distance") or 0
    return WorkoutCreate(
        sport=sport,
        date=date.fromisoformat((a.get("start_date_local") or a["start_date"])[:10]),
        title=(a.get("name") or None) and a["name"][:120],
        duration_sec=a.get("moving_time") or a.get("elapsed_time"),
        distance_km=round(distance_m / 1000, 3) if distance_m else None,
        avg_hr=round(a["average_heartrate"]) if a.get("average_heartrate") else None,
        max_hr=round(a["max_heartrate"]) if a.get("max_heartrate") else None,
        elevation_m=a.get("total_elevation_gain") if sport != "swim" else None,
        avg_power_w=round(a["average_watts"]) if a.get("average_watts") and a.get("device_watts") else None,
        workout_type=workout_type,
        swim_style="Stile libero" if sport == "swim" else None,
        notes=notes,
        source="strava",
    )


# ---------------- Sincronizzazione ----------------
async def _fetch_activities(token: str, after: int) -> list[dict]:
    out, page = [], 1
    async with httpx.AsyncClient(timeout=30, headers={"Authorization": f"Bearer {token}"}) as client:
        while True:
            r = await client.get(f"{API}/athlete/activities", params={"after": after, "per_page": 100, "page": page})
            if r.status_code == 429:
                raise StravaError("Limite di richieste Strava raggiunto: riprovo al prossimo giro.")
            if r.status_code == 401:
                raise StravaError("Autorizzazione Strava non valida o revocata: ricollega l'account.")
            if r.status_code != 200:
                raise StravaError(f"Errore API Strava ({r.status_code}): {r.text[:200]}")
            batch = r.json()
            out.extend(batch)
            if len(batch) < 100 or page >= 20:
                return out
            page += 1


async def sync(full: bool = False) -> dict:
    """Scarica le attività nuove/modificate. Ritorna conteggi e id dei nuovi allenamenti."""
    async with _sync_lock:
        token = await _access_token()
        with session_scope() as db:
            acct = _account(db)
            last = acct.last_activity_epoch
        backfill = int((datetime.now(UTC) - timedelta(days=get_settings().strava_backfill_days)).timestamp())
        after = backfill if full or not last else max(last - OVERLAP_SEC, backfill)

        try:
            activities = await _fetch_activities(token, after)
        except StravaError as e:
            with session_scope() as db:
                _account(db).last_error = str(e)
            raise

        result = {"created": 0, "updated": 0, "merged": 0, "skipped": 0, "new_ids": []}
        newest = last or 0
        with session_scope() as db:
            for a in sorted(activities, key=lambda x: x["start_date"]):
                newest = max(newest, int(datetime.fromisoformat(a["start_date"].replace("Z", "+00:00")).timestamp()))
                data = map_activity(a)
                if data is None:
                    result["skipped"] += 1
                    continue
                action, w = upsert_external(db, data, f"strava:{a['id']}")
                result[action] += 1
                if action == "created":
                    result["new_ids"].append(w.id)
            acct = _account(db)
            acct.last_activity_epoch = newest or None
            acct.last_sync_at = datetime.now(UTC).replace(tzinfo=None)
            acct.last_error = None
        log.info("Sync Strava: %s", {k: v for k, v in result.items() if k != "new_ids"})
        return result


async def notify_new(workout_ids: list[int]) -> None:
    """Feedback Telegram per le attività appena arrivate (solo ultime 48 ore, max 3)."""
    from backend.agent import coach, llm
    from backend.agent.context import describe_workout
    from backend.models import Workout
    from backend.telegram_bot import notifications

    if not notifications.telegram_ready():
        return
    recent = []
    with session_scope() as db:
        for wid in workout_ids:
            w = db.get(Workout, wid)
            if w and (date.today() - w.date).days <= 2:
                recent.append((wid, describe_workout(w)))
    for wid, desc in recent[-3:]:
        try:
            text = f"🔄 **Nuova attività da Strava**\n{desc}"
            if llm.is_enabled():
                text += "\n\n" + await coach.workout_feedback(wid)
            await notifications.send(text)
        except Exception:
            log.exception("Notifica attività Strava non inviata")


async def background_loop() -> None:
    """Sincronizzazione periodica finché l'app è attiva."""
    await asyncio.sleep(20)
    while True:
        try:
            if status()["connected"]:
                res = await sync()
                if res["new_ids"]:
                    await notify_new(res["new_ids"])
        except StravaError as e:
            log.warning("Sync Strava: %s", e)
        except Exception:
            log.exception("Errore inatteso nella sync Strava")
        await asyncio.sleep(max(5, get_settings().strava_sync_interval_min) * 60)
