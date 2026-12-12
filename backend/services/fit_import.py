"""Import di file FIT (export Garmin Connect "Esporta originale") o archivi .zip che li contengono.

Ogni messaggio `session` del file diventa un allenamento: un'attività multisport (es. brick bici+corsa)
genera più allenamenti.
"""
from __future__ import annotations

import hashlib
import io
import logging
import zipfile
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import fitdecode

from backend.config import get_settings
from backend.schemas import WorkoutCreate

log = logging.getLogger(__name__)

SPORT_MAP = {"running": "run", "cycling": "bike", "swimming": "swim", "training": "gym", "fitness_equipment": "gym"}


class FitError(Exception):
    pass


def _fit_files(name: str, data: bytes) -> list[tuple[str, bytes]]:
    if name.lower().endswith(".zip") or data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return [(n, z.read(n)) for n in z.namelist() if n.lower().endswith(".fit")]
        except zipfile.BadZipFile as e:
            raise FitError(f"{name}: archivio zip non valido") from e
    return [(name, data)]


def _val(frame, field):
    try:
        return frame.get_value(field, fallback=None)
    except Exception:
        return None


def _num(v, lo: float, hi: float):
    """Valore numerico plausibile o None (i FIT usano 0 / valori sentinella per i dati assenti)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if lo <= f <= hi else None


def _int(v, lo: float, hi: float):
    f = _num(v, lo, hi)
    return round(f) if f is not None else None


def parse_fit(data: bytes) -> list[tuple[str, WorkoutCreate]]:
    """Ritorna [(external_id, WorkoutCreate)] per ogni sessione supportata nel file."""
    digest = hashlib.sha1(data).hexdigest()[:16]
    tz = ZoneInfo(get_settings().timezone)
    out = []
    try:
        with fitdecode.FitReader(io.BytesIO(data), check_crc=fitdecode.CrcCheck.WARN) as fit:
            idx = 0
            for frame in fit:
                if not (isinstance(frame, fitdecode.FitDataMessage) and frame.name == "session"):
                    continue
                idx += 1
                sport = SPORT_MAP.get(str(_val(frame, "sport") or ""))
                if not sport:
                    continue
                sub = str(_val(frame, "sub_sport") or "")
                start = _val(frame, "start_time")
                if isinstance(start, datetime):
                    start = (start if start.tzinfo else start.replace(tzinfo=UTC)).astimezone(tz)
                else:
                    start = datetime.now(tz)
                dist_m = _num(_val(frame, "total_distance"), 1, 1_000_000)
                pool = _val(frame, "pool_length")
                workout_type = None
                if sport == "bike":
                    workout_type = "Rulli" if sub in ("indoor_cycling", "virtual_activity") else (
                        "MTB" if sub in ("mountain", "downhill") else "Strada")
                pool_length = None
                if sport == "swim":
                    if sub == "open_water":
                        pool_length = "Acque libere"
                    elif pool:
                        pool_length = "50m" if round(float(pool)) >= 45 else "25m"
                out.append((f"fit:{digest}:{idx}", WorkoutCreate(
                    sport=sport,
                    date=start.date(),
                    duration_sec=_int(_val(frame, "total_timer_time") or _val(frame, "total_elapsed_time"), 1, 172800),
                    distance_km=round(dist_m / 1000, 3) if dist_m and sport != "gym" else None,
                    avg_hr=_int(_val(frame, "avg_heart_rate"), 30, 250),
                    max_hr=_int(_val(frame, "max_heart_rate"), 30, 250),
                    elevation_m=_num(_val(frame, "total_ascent"), 1, 20000) if sport in ("run", "bike") else None,
                    avg_power_w=_int(_val(frame, "avg_power"), 1, 2500) if sport == "bike" else None,
                    workout_type=workout_type,
                    pool_length=pool_length,
                    notes={"trail": "Trail", "treadmill": "Tapis roulant"}.get(sub),
                    source="fit",
                )))
    except fitdecode.FitError as e:
        raise FitError(f"File FIT non leggibile: {e}") from e
    return out


def parse_upload(name: str, data: bytes) -> list[tuple[str, WorkoutCreate]]:
    items = []
    for fname, content in _fit_files(name, data):
        try:
            items.extend(parse_fit(content))
        except FitError as e:
            raise FitError(f"{fname}: {e}") from e
    return items
