"""Endpoint REST: diario Telegram (sincronizza, rivedi, correggi e salva gli allenamenti della giornata)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.schemas import WorkoutCreate
from backend.services import telegram_diary as diary

router = APIRouter(prefix="/api/diary", tags=["diary"])


class ConfirmIn(BaseModel):
    workouts: list[WorkoutCreate]
    hash: str | None = None  # impronta dei messaggi visti: se nel frattempo sono cambiati → 409


@router.get("")
def get_diary(db: Session = Depends(get_db)):
    return {"status": diary.status(), "days": diary.pending_days(db)}


@router.post("/sync")
async def sync_diary(db: Session = Depends(get_db)):
    res = await diary.sync()
    db.expire_all()
    return {"result": res, "status": diary.status(), "days": diary.pending_days(db)}


@router.post("/days/{day}/rebuild")
async def rebuild_day(day: date, db: Session = Depends(get_db)):
    await diary.build_drafts({day})
    db.expire_all()
    return {"days": diary.pending_days(db)}


@router.post("/days/{day}/confirm")
def confirm_day(day: date, body: ConfirmIn, db: Session = Depends(get_db)):
    try:
        res = diary.confirm_day(db, day, body.workouts, body.hash)
    except diary.DiaryConflict as e:
        raise HTTPException(409, str(e)) from e
    return {**res, "days": diary.pending_days(db)}


@router.post("/days/{day}/discard")
def discard_day(day: date, db: Session = Depends(get_db)):
    n = diary.discard_day(db, day)
    return {"discarded": n, "days": diary.pending_days(db)}


@router.post("/messages/{message_id}/skip")
def skip_message(message_id: int, skipped: bool = True, db: Session = Depends(get_db)):
    try:
        diary.set_skipped(db, message_id, skipped)
    except diary.DiaryConflict as e:
        raise HTTPException(409, str(e)) from e
    return {"days": diary.pending_days(db)}


@router.get("/workout/{workout_id}")
def workout_messages(workout_id: int, db: Session = Depends(get_db)):
    return diary.messages_for_workout(db, workout_id)
