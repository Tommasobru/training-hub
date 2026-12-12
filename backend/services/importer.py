"""Import di attività da fonti esterne (Strava, file FIT) con deduplica.

Regole:
1. stesso `external_id` già presente → aggiorna le metriche del dispositivo (mantiene note e RPE dell'utente);
2. esiste un allenamento dello stesso giorno e sport con distanza (o durata) entro il 15% e senza id della
   stessa fonte (es. inserito a mano o da Telegram) → lo unisce: completa i campi mancanti e prende
   le metriche misurate dal dispositivo;
3. altrimenti crea un nuovo allenamento.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Workout
from backend.schemas import WorkoutCreate
from backend.services.workouts import create_workout

# metriche misurate dal dispositivo: in caso di unione prevalgono sui valori inseriti a mano
DEVICE_FIELDS = ("duration_sec", "distance_km", "avg_hr", "max_hr", "elevation_m", "avg_power_w")
# campi descrittivi: si completano solo se vuoti
SOFT_FIELDS = ("title", "workout_type", "swim_style", "pool_length", "gym_focus")


def _close(a: float | None, b: float | None, tol: float = 0.15) -> bool:
    if not a or not b:
        return False
    return abs(a - b) / max(a, b) <= tol


def find_match(db: Session, data: WorkoutCreate, source_prefix: str) -> Workout | None:
    candidates = db.scalars(
        select(Workout).where(Workout.date == data.date, Workout.sport == data.sport)
    ).all()
    for w in candidates:
        if w.external_id and w.external_id.startswith(source_prefix + ":"):
            continue  # stessa fonte, attività diversa
        if _close(w.distance_km, data.distance_km) or (
            not (w.distance_km and data.distance_km) and _close(w.duration_sec, data.duration_sec)
        ):
            return w
        if not w.distance_km and not w.duration_sec:  # inserito a mano senza numeri
            return w
    return None


def _apply_device(w: Workout, data: WorkoutCreate, overwrite_soft: bool) -> None:
    for f in DEVICE_FIELDS:
        v = getattr(data, f)
        if v is not None:
            setattr(w, f, v)
    for f in SOFT_FIELDS:
        v = getattr(data, f)
        if v is not None and (overwrite_soft or getattr(w, f) is None):
            setattr(w, f, v)
    if data.notes and not w.notes:
        w.notes = data.notes


def upsert_external(db: Session, data: WorkoutCreate, external_id: str) -> tuple[str, Workout]:
    """Ritorna ("created" | "updated" | "merged", workout). Fa commit."""
    prefix = external_id.split(":", 1)[0]
    existing = db.scalars(select(Workout).where(Workout.external_id == external_id)).first()
    if existing:
        _apply_device(existing, data, overwrite_soft=True)
        db.commit()
        return "updated", existing

    match = find_match(db, data, prefix)
    if match:
        _apply_device(match, data, overwrite_soft=False)
        if not match.external_id:
            match.external_id = external_id
        db.commit()
        return "merged", match

    data.source = prefix
    w = create_workout(db, data)
    w.external_id = external_id
    db.commit()
    return "created", w
