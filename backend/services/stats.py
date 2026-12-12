"""Analytics: volumi settimanali/mensili, trend, carico di allenamento, avanzamento obiettivo."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.models import GOAL_TYPES, SPORTS, Goal, Workout


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _workouts_since(db: Session, since: date) -> list[Workout]:
    q = (
        select(Workout)
        .options(selectinload(Workout.exercises))
        .where(Workout.date >= since)
        .order_by(Workout.date)
    )
    return list(db.scalars(q))


def weekly_volumes(workouts: list[Workout], weeks: int, today: date) -> list[dict]:
    start = _monday(today) - timedelta(weeks=weeks - 1)
    buckets = {start + timedelta(weeks=i): _empty_bucket() for i in range(weeks)}
    for w in workouts:
        wk = _monday(w.date)
        if wk in buckets:
            _add(buckets[wk], w)
    return [{"week_start": k.isoformat(), **v} for k, v in buckets.items()]


def monthly_volumes(workouts: list[Workout]) -> list[dict]:
    buckets: dict[str, dict] = defaultdict(_empty_bucket)
    for w in workouts:
        _add(buckets[w.date.strftime("%Y-%m")], w)
    return [{"month": k, **v} for k, v in sorted(buckets.items())]


def _empty_bucket() -> dict:
    return {
        "distance_km": {s: 0.0 for s in SPORTS},
        "duration_h": {s: 0.0 for s in SPORTS},
        "sessions": {s: 0 for s in SPORTS},
        "load": 0.0,
    }


def _add(b: dict, w: Workout) -> None:
    b["distance_km"][w.sport] = round(b["distance_km"][w.sport] + (w.distance_km or 0), 2)
    b["duration_h"][w.sport] = round(b["duration_h"][w.sport] + (w.duration_sec or 0) / 3600, 2)
    b["sessions"][w.sport] += 1
    b["load"] = round(b["load"] + w.training_load, 1)


def trends(workouts: list[Workout]) -> dict:
    return {
        "run_pace": [
            {"date": w.date.isoformat(), "value": round(w.pace_min_km, 3), "type": w.workout_type}
            for w in workouts if w.pace_min_km
        ],
        "swim_pace": [
            {"date": w.date.isoformat(), "value": round(w.pace_100m_sec, 1)} for w in workouts if w.pace_100m_sec
        ],
        "bike_speed": [
            {"date": w.date.isoformat(), "value": round(w.speed_kmh, 2), "power": w.avg_power_w}
            for w in workouts if w.sport == "bike" and w.speed_kmh
        ],
        "gym_tonnage": [
            {"date": w.date.isoformat(), "value": round(w.tonnage_kg, 0)} for w in workouts if w.tonnage_kg
        ],
    }


def load_status(workouts: list[Workout], today: date) -> dict:
    """Rapporto carico acuto/cronico (ACWR) su session-RPE.

    acuto = carico ultimi 7 giorni; cronico = media settimanale ultimi 28 giorni.
    Zona ottimale ~0.8–1.3; >1.5 rischio sovraccarico.
    """
    acute = sum(w.training_load for w in workouts if (today - w.date).days < 7)
    chronic_total = sum(w.training_load for w in workouts if (today - w.date).days < 28)
    chronic = chronic_total / 4
    ratio = round(acute / chronic, 2) if chronic else None
    if ratio is None:
        zone = "dati insufficienti"
    elif ratio < 0.8:
        zone = "scarico"
    elif ratio <= 1.3:
        zone = "ottimale"
    elif ratio <= 1.5:
        zone = "attenzione"
    else:
        zone = "rischio sovraccarico"
    return {"acute": round(acute, 1), "chronic": round(chronic, 1), "acwr": ratio, "zone": zone}


def goal_progress(db: Session, workouts: list[Workout], today: date) -> dict | None:
    goal = db.scalars(select(Goal).where(Goal.active.is_(True)).order_by(Goal.race_date)).first()
    if not goal:
        return None
    label, swim_km, bike_km, run_km = GOAL_TYPES.get(goal.goal_type, (goal.goal_type, 0, 0, 0))
    recent = [w for w in workouts if (today - w.date).days < 56]

    def longest(sport: str) -> float:
        return max((w.distance_km or 0 for w in recent if w.sport == sport), default=0)

    disciplines = []
    for sport, target in (("swim", swim_km), ("bike", bike_km), ("run", run_km)):
        if target:
            best = longest(sport)
            disciplines.append({
                "sport": sport,
                "race_km": target,
                "longest_km": round(best, 2),
                "pct": round(min(best / target, 1.0) * 100),
            })
    days_left = (goal.race_date - today).days
    return {
        "id": goal.id,
        "name": goal.name,
        "goal_type": goal.goal_type,
        "label": label,
        "race_date": goal.race_date.isoformat(),
        "target_time": goal.target_time,
        "days_left": days_left,
        "weeks_left": round(days_left / 7, 1),
        "disciplines": disciplines,
        "readiness_pct": round(sum(d["pct"] for d in disciplines) / len(disciplines)) if disciplines else 0,
    }


def this_week(workouts: list[Workout], today: date) -> dict:
    b = _empty_bucket()
    mon = _monday(today)
    for w in workouts:
        if w.date >= mon:
            _add(b, w)
    return b


def summary(db: Session, weeks: int = 12, today: date | None = None) -> dict:
    today = today or date.today()
    since = min(_monday(today) - timedelta(weeks=weeks - 1), today - timedelta(days=56))
    ws = _workouts_since(db, since)
    in_range = [w for w in ws if w.date >= _monday(today) - timedelta(weeks=weeks - 1)]
    return {
        "today": today.isoformat(),
        "weekly": weekly_volumes(ws, weeks, today),
        "monthly": monthly_volumes(in_range),
        "trends": trends(in_range),
        "load": load_status(ws, today),
        "this_week": this_week(ws, today),
        "goal": goal_progress(db, ws, today),
        "totals": {
            "sessions": len(in_range),
            "hours": round(sum((w.duration_sec or 0) for w in in_range) / 3600, 1),
        },
    }
