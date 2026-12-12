"""Operazioni CRUD sugli allenamenti, condivise da API web, bot Telegram e agente."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.models import Exercise, PlannedWorkout, Workout
from backend.schemas import WorkoutCreate, WorkoutUpdate


def _apply(w: Workout, data: WorkoutCreate | WorkoutUpdate) -> None:
    fields = data.model_dump(exclude={"exercises", "source"})
    for k, v in fields.items():
        setattr(w, k, v)
    w.exercises = [
        Exercise(position=i, **ex.model_dump()) for i, ex in enumerate(data.exercises if w.sport == "gym" else [])
    ]


def create_workout(db: Session, data: WorkoutCreate) -> Workout:
    w = Workout(source=data.source)
    _apply(w, data)
    db.add(w)
    db.flush()
    _link_planned(db, w)
    db.commit()
    db.refresh(w)
    return w


def update_workout(db: Session, w: Workout, data: WorkoutUpdate) -> Workout:
    _apply(w, data)
    db.commit()
    db.refresh(w)
    return w


def _link_planned(db: Session, w: Workout) -> None:
    """Se esiste una sessione pianificata stesso giorno/sport, la segna completata."""
    planned = db.scalars(
        select(PlannedWorkout).where(
            PlannedWorkout.date == w.date,
            PlannedWorkout.sport == w.sport,
            PlannedWorkout.completed.is_(False),
        )
    ).first()
    if planned:
        planned.completed = True
        planned.workout_id = w.id


def list_workouts(db: Session, sport: str | None = None, date_from=None, date_to=None, limit: int = 200):
    q = select(Workout).options(selectinload(Workout.exercises)).order_by(Workout.date.desc(), Workout.id.desc())
    if sport:
        q = q.where(Workout.sport == sport)
    if date_from:
        q = q.where(Workout.date >= date_from)
    if date_to:
        q = q.where(Workout.date <= date_to)
    return list(db.scalars(q.limit(limit)))
