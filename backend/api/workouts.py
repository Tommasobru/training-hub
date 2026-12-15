"""Endpoint REST: allenamenti e statistiche."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Workout
from backend.schemas import WorkoutCreate, WorkoutOut, WorkoutUpdate
from backend.services import stats
from backend.services.workouts import create_workout, delete_workout as remove_workout, list_workouts, update_workout

router = APIRouter(prefix="/api", tags=["workouts"])


@router.get("/workouts", response_model=list[WorkoutOut])
def get_workouts(
    sport: str | None = None,
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=200, le=2000),
    db: Session = Depends(get_db),
):
    return list_workouts(db, sport, date_from, date_to, limit)


@router.post("/workouts", response_model=WorkoutOut, status_code=201)
def post_workout(data: WorkoutCreate, background: BackgroundTasks, db: Session = Depends(get_db)):
    w = create_workout(db, data)
    # Feedback automatico del coach su Telegram (se il bot è configurato)
    from backend.telegram_bot.notifications import send_post_workout_feedback

    background.add_task(send_post_workout_feedback, w.id)
    return w


@router.get("/workouts/{workout_id}", response_model=WorkoutOut)
def get_workout(workout_id: int, db: Session = Depends(get_db)):
    w = db.get(Workout, workout_id)
    if not w:
        raise HTTPException(404, "Allenamento non trovato")
    return w


@router.put("/workouts/{workout_id}", response_model=WorkoutOut)
def put_workout(workout_id: int, data: WorkoutUpdate, db: Session = Depends(get_db)):
    w = db.get(Workout, workout_id)
    if not w:
        raise HTTPException(404, "Allenamento non trovato")
    return update_workout(db, w, data)


@router.delete("/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: int, db: Session = Depends(get_db)):
    w = db.get(Workout, workout_id)
    if not w:
        raise HTTPException(404, "Allenamento non trovato")
    remove_workout(db, w)


@router.get("/stats/summary")
def get_summary(weeks: int = Query(default=12, ge=1, le=104), db: Session = Depends(get_db)):
    return stats.summary(db, weeks)
