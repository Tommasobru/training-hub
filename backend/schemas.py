"""Schemi Pydantic per la validazione delle API."""
from __future__ import annotations

import datetime as _dt
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

Sport = Literal["run", "swim", "bike", "gym"]


class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sets: int | None = Field(default=None, ge=0, le=100)
    reps: int | None = Field(default=None, ge=0, le=1000)
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    notes: str | None = None


class ExerciseOut(ExerciseIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    position: int


class WorkoutBase(BaseModel):
    sport: Sport
    date: date
    title: str | None = None
    duration_sec: int | None = Field(default=None, ge=0, le=86400 * 2)
    distance_km: float | None = Field(default=None, ge=0, le=1000)
    avg_hr: int | None = Field(default=None, ge=30, le=250)
    max_hr: int | None = Field(default=None, ge=30, le=250)
    elevation_m: float | None = Field(default=None, ge=0, le=20000)
    avg_power_w: int | None = Field(default=None, ge=0, le=2500)
    workout_type: str | None = None
    swim_style: str | None = None
    pool_length: str | None = None
    gym_focus: str | None = None
    rpe: int | None = Field(default=None, ge=1, le=10)
    notes: str | None = None


class WorkoutCreate(WorkoutBase):
    exercises: list[ExerciseIn] = []
    source: str = "web"


class WorkoutUpdate(WorkoutBase):
    exercises: list[ExerciseIn] = []


class WorkoutOut(WorkoutBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source: str
    external_id: str | None = None
    created_at: datetime
    exercises: list[ExerciseOut] = []
    pace_min_km: float | None = None
    pace_100m_sec: float | None = None
    speed_kmh: float | None = None
    tonnage_kg: float | None = None
    training_load: float = 0


class GoalIn(BaseModel):
    goal_type: str
    name: str
    race_date: date
    target_time: str | None = None
    notes: str | None = None
    active: bool = True


class GoalOut(GoalIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


def _clip(n: int):
    """I testi troppo lunghi (spesso generati dall'AI) vengono accorciati invece di far fallire la validazione."""
    return BeforeValidator(lambda v: v[: n - 1].rstrip() + "…" if isinstance(v, str) and len(v) > n else v)


class PlannedExercise(BaseModel):
    """Esercizio di una seduta di palestra pianificata (testi liberi: «8-10», «45 s», «RPE 7», «90–120 s»)."""
    name: Annotated[str, _clip(120)] = Field(min_length=1)
    sets: int | None = Field(default=None, ge=0, le=50)
    reps: Annotated[str | None, _clip(40)] = None
    load: Annotated[str | None, _clip(100)] = None
    rest: Annotated[str | None, _clip(40)] = None
    notes: Annotated[str | None, _clip(300)] = None


class PlanBlock(BaseModel):
    """Fase di una seduta di corsa/bici/nuoto (riscaldamento, parte centrale, defaticamento…)."""
    phase: Annotated[str, _clip(60)]
    description: Annotated[str, _clip(800)]
    duration_min: int | None = Field(default=None, ge=0, le=600)
    distance_km: float | None = Field(default=None, ge=0, le=500)
    target: Annotated[str | None, _clip(100)] = None  # passo, zona, FC, watt


class PlannedWorkoutIn(BaseModel):
    date: date
    sport: Sport
    title: str
    description: str | None = None
    target_duration_min: int | None = None
    target_distance_km: float | None = None
    intensity: str | None = None
    completed: bool = False
    workout_id: int | None = None
    exercises: list[PlannedExercise] = []
    blocks: list[PlanBlock] = []


class PlannedWorkoutOut(PlannedWorkoutIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    plan_id: int | None = None


class PlanWeek(BaseModel):
    """Una settimana (scheda) di un piano di più settimane."""
    week: int
    start_date: date
    end_date: date
    phase: str | None = None
    focus: str | None = None
    target_hours: float | None = None
    notes: str | None = None


class TrainingPlanIn(BaseModel):
    title: str
    goal: str | None = None
    summary: str | None = None
    created_by: str = "ai"
    weeks: list[PlanWeek] = []
    sessions: list[PlannedWorkoutIn] = []


class TrainingPlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    goal: str | None
    summary: str | None
    start_date: date | None
    end_date: date | None
    created_by: str
    created_at: datetime
    weeks: list[PlanWeek] = []
    sessions: list[PlannedWorkoutOut] = []


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    channel: str
    role: str
    content: str
    provider: str | None = None
    created_at: datetime


class PlanRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    start_date: date | None = None
    days: int = Field(default=7, ge=1, le=28)


class ProgramRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    start_date: date | None = None
    weeks: int = Field(default=4, ge=1, le=16)


class AdaptRequest(BaseModel):
    request: str = Field(min_length=2, max_length=4000)
    session_id: int | None = None  # sessione da cui partire (pulsante "Adatta" nel calendario)
    days_ahead: int = Field(default=7, ge=1, le=14)


class AdaptChange(BaseModel):
    action: Literal["modify", "delete", "add"]
    planned_id: int | None = None
    date: _dt.date | None = None
    sport: Sport | None = None
    title: str | None = None
    description: str | None = None
    target_duration_min: int | None = None
    target_distance_km: float | None = None
    intensity: str | None = None
    exercises: list[PlannedExercise] = []
    blocks: list[PlanBlock] = []
    reason: str | None = None


class AdaptApply(BaseModel):
    summary: str | None = None
    changes: list[AdaptChange]
