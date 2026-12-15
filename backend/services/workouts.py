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
    db.flush()
    # Se cambiano giorno o disciplina, la sessione pianificata collegata non è più quella giusta
    for p in db.scalars(select(PlannedWorkout).where(PlannedWorkout.workout_id == w.id)):
        if p.date != w.date or p.sport != w.sport:
            p.workout_id, p.completed = None, False
    db.flush()
    _link_planned(db, w)
    db.commit()
    db.refresh(w)
    return w


def delete_workout(db: Session, w: Workout) -> None:
    """Elimina l'allenamento e riapre la sessione pianificata che aveva sostituito nel calendario."""
    for p in db.scalars(select(PlannedWorkout).where(PlannedWorkout.workout_id == w.id)):
        p.workout_id, p.completed = None, False
    db.delete(w)
    db.commit()


def _link_planned(db: Session, w: Workout) -> None:
    """Collega l'allenamento alla sessione pianificata dello stesso giorno e disciplina.

    Nel calendario la sessione collegata mostra l'allenamento svolto al posto di quello previsto
    (il previsto resta consultabile). Vale anche per le sessioni già segnate «Fatto» a mano.
    """
    if db.scalars(select(PlannedWorkout.id).where(PlannedWorkout.workout_id == w.id)).first():
        return
    planned = db.scalars(
        select(PlannedWorkout)
        .where(PlannedWorkout.date == w.date, PlannedWorkout.sport == w.sport, PlannedWorkout.workout_id.is_(None))
        .order_by(PlannedWorkout.completed, PlannedWorkout.id)  # prima quelle non ancora fatte
    ).first()
    if planned:
        planned.completed = True
        planned.workout_id = w.id


def link_unplanned(db: Session, date_from=None, date_to=None) -> int:
    """Collega gli allenamenti già registrati alle sessioni pianificate dopo (piano salvato, sessione
    aggiunta o adattamento). Ritorna quante sessioni ha collegato. Non fa commit."""
    linked = select(PlannedWorkout.workout_id).where(PlannedWorkout.workout_id.is_not(None))
    q = select(Workout).where(Workout.id.not_in(linked)).order_by(Workout.date, Workout.id)
    if date_from:
        q = q.where(Workout.date >= date_from)
    if date_to:
        q = q.where(Workout.date <= date_to)
    n = 0
    for w in db.scalars(q):
        _link_planned(db, w)
        db.flush()
        n += db.scalars(select(PlannedWorkout.id).where(PlannedWorkout.workout_id == w.id)).first() is not None
    return n


def list_workouts(db: Session, sport: str | None = None, date_from=None, date_to=None, limit: int = 200):
    q = select(Workout).options(selectinload(Workout.exercises)).order_by(Workout.date.desc(), Workout.id.desc())
    if sport:
        q = q.where(Workout.sport == sport)
    if date_from:
        q = q.where(Workout.date >= date_from)
    if date_to:
        q = q.where(Workout.date <= date_to)
    return list(db.scalars(q.limit(limit)))


LINK_BACKFILL = "planned_link_backfill_v1"  # app_settings: collegamento iniziale già fatto


def backfill_links() -> None:
    """Una sola volta, all'avvio: collega gli allenamenti registrati prima di questa funzione."""
    from backend.database import session_scope
    from backend.services.settings import get_setting, set_setting

    if get_setting(LINK_BACKFILL):
        return
    with session_scope() as db:
        link_unplanned(db)
    set_setting(LINK_BACKFILL, "1")
