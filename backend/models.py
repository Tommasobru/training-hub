"""Modelli SQLAlchemy.

Una sola tabella `workouts` per tutte e quattro le discipline (campi specifici
nullable), più `exercises` per gli esercizi di palestra. Le metriche derivate
(passo, velocità, carico) sono calcolate come proprietà, non salvate.
"""
from __future__ import annotations

import json
from datetime import UTC, date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base

SPORTS = ("run", "swim", "bike", "gym")
SPORT_LABELS = {"run": "Corsa", "swim": "Nuoto", "bike": "Bici", "gym": "Palestra"}
RUN_TYPES = ("Lento", "Ripetute", "Lungo", "Gara", "Altro")
BIKE_TYPES = ("Strada", "Rulli", "MTB", "Gara")
POOL_LENGTHS = ("25m", "50m", "Acque libere")
SWIM_STYLES = ("Stile libero", "Rana", "Dorso", "Farfalla", "Misti")
GYM_FOCUS = ("Forza gambe", "Core", "Upper body", "Full body", "Mobilità", "Condizionamento")
GOAL_TYPES = {
    # tipo: (etichetta, nuoto km, bici km, corsa km)
    "10k": ("10 km", 0, 0, 10.0),
    "half_marathon": ("Mezza maratona", 0, 0, 21.0975),
    "marathon": ("Maratona", 0, 0, 42.195),
    "tri_sprint": ("Triathlon Sprint", 0.75, 20, 5),
    "tri_olympic": ("Triathlon Olimpico", 1.5, 40, 10),
    "tri_70_3": ("Ironman 70.3", 1.9, 90, 21.1),
    "tri_ironman": ("Ironman", 3.8, 180, 42.2),
}


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Workout(Base):
    __tablename__ = "workouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    sport: Mapped[str] = mapped_column(String(10), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    title: Mapped[str | None] = mapped_column(String(120))
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    distance_km: Mapped[float | None] = mapped_column(Float)  # nuoto: salvato in km, mostrato in metri
    avg_hr: Mapped[int | None] = mapped_column(Integer)
    max_hr: Mapped[int | None] = mapped_column(Integer)
    elevation_m: Mapped[float | None] = mapped_column(Float)
    avg_power_w: Mapped[int | None] = mapped_column(Integer)
    workout_type: Mapped[str | None] = mapped_column(String(30))  # corsa/bici
    swim_style: Mapped[str | None] = mapped_column(String(30))
    pool_length: Mapped[str | None] = mapped_column(String(20))
    gym_focus: Mapped[str | None] = mapped_column(String(40))
    rpe: Mapped[int | None] = mapped_column(Integer)  # fatica percepita 1-10
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="web")  # web | telegram | strava | fit
    external_id: Mapped[str | None] = mapped_column(String(60), unique=True, index=True)  # es. "strava:123"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    exercises: Mapped[list[Exercise]] = relationship(
        back_populates="workout", cascade="all, delete-orphan", order_by="Exercise.position"
    )

    # --- metriche derivate ---
    @property
    def pace_min_km(self) -> float | None:
        if self.sport == "run" and self.duration_sec and self.distance_km:
            return self.duration_sec / 60 / self.distance_km
        return None

    @property
    def pace_100m_sec(self) -> float | None:
        if self.sport == "swim" and self.duration_sec and self.distance_km:
            return self.duration_sec / (self.distance_km * 10)
        return None

    @property
    def speed_kmh(self) -> float | None:
        if self.duration_sec and self.distance_km and self.sport in ("bike", "run"):
            return self.distance_km / (self.duration_sec / 3600)
        return None

    @property
    def tonnage_kg(self) -> float | None:
        if self.sport != "gym" or not self.exercises:
            return None
        return sum((e.sets or 0) * (e.reps or 0) * (e.weight_kg or 0) for e in self.exercises)

    @property
    def training_load(self) -> float:
        """Session-RPE (Foster): minuti × RPE. RPE mancante → 5."""
        minutes = (self.duration_sec or 0) / 60
        return round(minutes * (self.rpe or 5), 1)


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey("workouts.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(80))
    sets: Mapped[int | None] = mapped_column(Integer)
    reps: Mapped[int | None] = mapped_column(Integer)
    weight_kg: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(String(200))

    workout: Mapped[Workout] = relationship(back_populates="exercises")


class Goal(Base):
    """Obiettivo gara (Maratona / Triathlon...). Uno solo può essere attivo."""

    __tablename__ = "goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    race_date: Mapped[date] = mapped_column(Date)
    target_time: Mapped[str | None] = mapped_column(String(20))  # es. "3:45:00"
    notes: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TrainingPlan(Base):
    """Piano/scheda (generata dall'AI coach o creata a mano)."""

    __tablename__ = "training_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    goal: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(20), default="ai")  # ai | user
    weeks_json: Mapped[str | None] = mapped_column(Text)  # struttura settimanale dei piani di più settimane
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    sessions: Mapped[list[PlannedWorkout]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlannedWorkout.date"
    )

    @property
    def weeks(self) -> list[dict]:
        return json.loads(self.weeks_json) if self.weeks_json else []


class PlannedWorkout(Base):
    """Sessione pianificata nel calendario."""

    __tablename__ = "planned_workouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("training_plans.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    sport: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    target_duration_min: Mapped[int | None] = mapped_column(Integer)
    target_distance_km: Mapped[float | None] = mapped_column(Float)
    intensity: Mapped[str | None] = mapped_column(String(30))  # facile | medio | intenso | recupero
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    workout_id: Mapped[int | None] = mapped_column(ForeignKey("workouts.id", ondelete="SET NULL"))
    # struttura della seduta: {"exercises": [...]} per la palestra, {"blocks": [...]} per corsa/bici/nuoto
    details_json: Mapped[str | None] = mapped_column(Text)

    plan: Mapped[TrainingPlan | None] = relationship(back_populates="sessions")

    def _details(self) -> dict:
        return json.loads(self.details_json) if self.details_json else {}

    def _set_detail(self, key: str, value: list | None) -> None:
        d = self._details()
        if value:
            d[key] = value
        else:
            d.pop(key, None)
        self.details_json = json.dumps(d, ensure_ascii=False) if d else None

    @property
    def exercises(self) -> list[dict]:
        """Esercizi pianificati (palestra): name, sets, reps, load, rest, notes."""
        return self._details().get("exercises", [])

    @exercises.setter
    def exercises(self, value: list | None) -> None:
        self._set_detail("exercises", value)

    @property
    def blocks(self) -> list[dict]:
        """Fasi della seduta (corsa/bici/nuoto): phase, description, duration_min, distance_km, target."""
        return self._details().get("blocks", [])

    @blocks.setter
    def blocks(self, value: list | None) -> None:
        self._set_detail("blocks", value)


class ChatMessage(Base):
    """Storico conversazioni con il coach (web e Telegram condividono la memoria)."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(20), default="web")
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(20))  # chi ha risposto (anthropic/openai/ollama)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class DiaryMessage(Base):
    """Messaggio scritto al bot Telegram e letto dalla chat (diario degli allenamenti).

    status: pending (da elaborare) | saved (diventato allenamento) | discarded (scartato dall'utente).
    """

    __tablename__ = "diary_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)  # id del messaggio nella chat (lato utente)
    sent_at: Mapped[datetime] = mapped_column(DateTime)  # ora locale (fuso dell'atleta)
    day: Mapped[date] = mapped_column(Date, index=True)
    text: Mapped[str] = mapped_column(Text)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    workout_ids: Mapped[str | None] = mapped_column(String(200))  # "12,13": allenamenti creati da questo giorno
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DiaryDraft(Base):
    """Proposta dell'agente per un giorno del diario (da confermare o correggere nell'app)."""

    __tablename__ = "diary_drafts"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    messages_hash: Mapped[str] = mapped_column(String(64))  # se i messaggi cambiano, la proposta va rifatta
    draft_json: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    """Impostazioni modificabili dall'app (provider AI attivo, profilo atleta...)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)


class StravaAccount(Base):
    """Token OAuth Strava (un solo account)."""

    __tablename__ = "strava_account"

    id: Mapped[int] = mapped_column(primary_key=True)
    athlete_id: Mapped[int] = mapped_column(Integer)
    athlete_name: Mapped[str | None] = mapped_column(String(120))
    access_token: Mapped[str] = mapped_column(String(200))
    refresh_token: Mapped[str] = mapped_column(String(200))
    expires_at: Mapped[int] = mapped_column(Integer)  # epoch secondi
    scope: Mapped[str | None] = mapped_column(String(200))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_activity_epoch: Mapped[int | None] = mapped_column(Integer)  # start_date dell'ultima attività vista
    last_error: Mapped[str | None] = mapped_column(Text)
    connected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LLMComparison(Base):
    """Confronto tra provider AI: stessa domanda, due risposte, voto dell'utente."""

    __tablename__ = "llm_comparisons"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="chat")  # chat | plan
    question: Mapped[str] = mapped_column(Text)
    answers_json: Mapped[str] = mapped_column(Text)  # {"anthropic": {...}, "openai": {...}}
    winner: Mapped[str | None] = mapped_column(String(20))  # provider | "pari"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
