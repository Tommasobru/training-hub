"""Endpoint REST: obiettivi gara, piani e sessioni pianificate."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from backend.database import get_db
from backend.models import GOAL_TYPES, Goal, PlannedWorkout, TrainingPlan
from backend.schemas import (
    GoalIn,
    GoalOut,
    PlannedWorkoutIn,
    PlannedWorkoutOut,
    TrainingPlanIn,
    TrainingPlanOut,
)
from backend.services import plan_notify
from backend.services.plans import save_plan
from backend.services.workouts import link_unplanned

router = APIRouter(prefix="/api", tags=["plans"])


# ---------- Obiettivi ----------
@router.get("/goal-types")
def goal_types():
    return [{"key": k, "label": v[0]} for k, v in GOAL_TYPES.items()]


@router.get("/goals", response_model=list[GoalOut])
def list_goals(db: Session = Depends(get_db)):
    return list(db.scalars(select(Goal).order_by(Goal.race_date)))


def _single_active(db: Session, keep_id: int) -> None:
    db.execute(update(Goal).where(Goal.id != keep_id).values(active=False))


@router.post("/goals", response_model=GoalOut, status_code=201)
def create_goal(data: GoalIn, db: Session = Depends(get_db)):
    g = Goal(**data.model_dump())
    db.add(g)
    db.flush()
    if g.active:
        _single_active(db, g.id)
    db.commit()
    return g


@router.put("/goals/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: int, data: GoalIn, db: Session = Depends(get_db)):
    g = db.get(Goal, goal_id)
    if not g:
        raise HTTPException(404, "Obiettivo non trovato")
    for k, v in data.model_dump().items():
        setattr(g, k, v)
    if g.active:
        _single_active(db, g.id)
    db.commit()
    return g


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db)):
    g = db.get(Goal, goal_id)
    if g:
        db.delete(g)
        db.commit()


# ---------- Sessioni pianificate (calendario) ----------
@router.get("/planned", response_model=list[PlannedWorkoutOut])
def list_planned(
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
):
    q = select(PlannedWorkout).order_by(PlannedWorkout.date, PlannedWorkout.id)
    if date_from:
        q = q.where(PlannedWorkout.date >= date_from)
    if date_to:
        q = q.where(PlannedWorkout.date <= date_to)
    return list(db.scalars(q))


@router.post("/planned", response_model=PlannedWorkoutOut, status_code=201)
def create_planned(data: PlannedWorkoutIn, db: Session = Depends(get_db)):
    p = PlannedWorkout(**data.model_dump())
    db.add(p)
    db.flush()
    link_unplanned(db, p.date, p.date)
    db.commit()
    db.refresh(p)
    return p


@router.put("/planned/{pid}", response_model=PlannedWorkoutOut)
def update_planned(pid: int, data: PlannedWorkoutIn, db: Session = Depends(get_db)):
    p = db.get(PlannedWorkout, pid)
    if not p:
        raise HTTPException(404, "Sessione non trovata")
    moved = (p.date, p.sport) != (data.date, data.sport)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    if not p.completed or moved:
        # «Riapri» (o spostamento): l'allenamento svolto torna un riquadro a parte
        p.workout_id = None
    if moved:
        db.flush()
        link_unplanned(db, p.date, p.date)
    db.commit()
    db.refresh(p)
    return p


@router.delete("/planned/{pid}", status_code=204)
def delete_planned(pid: int, db: Session = Depends(get_db)):
    p = db.get(PlannedWorkout, pid)
    if p:
        db.delete(p)
        db.commit()


# ---------- Piani ----------
@router.get("/plans", response_model=list[TrainingPlanOut])
def list_plans(db: Session = Depends(get_db)):
    q = select(TrainingPlan).options(selectinload(TrainingPlan.sessions)).order_by(TrainingPlan.created_at.desc())
    return list(db.scalars(q))


@router.post("/plans", response_model=TrainingPlanOut, status_code=201)
def create_plan(data: TrainingPlanIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    plan = save_plan(db, data)
    # Settimana corrente e successiva nella chat del bot: consultabili anche ad app spenta
    background.add_task(plan_notify.send_weeks_safe, f"📋 Nuovo piano salvato: «{plan.title}».")
    return plan


@router.post("/plans/send-telegram")
async def send_plan_telegram():
    """Rimanda su Telegram la settimana corrente e la successiva."""
    if not plan_notify.ready():
        raise HTTPException(400, "Bot Telegram non attivo: controlla TELEGRAM_TOKEN e TELEGRAM_CHAT_ID nel .env")
    await plan_notify.send_weeks()
    return {"sent": True}


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan_id: int, db: Session = Depends(get_db)):
    p = db.get(TrainingPlan, plan_id)
    if p:
        db.delete(p)
        db.commit()
