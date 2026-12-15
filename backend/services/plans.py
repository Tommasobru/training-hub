"""Salvataggio piani di allenamento e applicazione degli adattamenti (usati da API, coach e bot)."""
import json

from sqlalchemy.orm import Session

from backend.models import PlannedWorkout, TrainingPlan
from backend.schemas import AdaptChange, TrainingPlanIn
from backend.services.workouts import link_unplanned

SESSION_FIELDS = ("date", "sport", "title", "description", "target_duration_min", "target_distance_km", "intensity")


def save_plan(db: Session, data: TrainingPlanIn) -> TrainingPlan:
    dates = [s.date for s in data.sessions] + [d for w in data.weeks for d in (w.start_date, w.end_date)]
    plan = TrainingPlan(
        title=data.title,
        goal=data.goal,
        summary=data.summary,
        created_by=data.created_by,
        start_date=min(dates) if dates else None,
        end_date=max(dates) if dates else None,
        weeks_json=json.dumps([w.model_dump(mode="json") for w in data.weeks], ensure_ascii=False) if data.weeks else None,
    )
    plan.sessions = [PlannedWorkout(**s.model_dump()) for s in data.sessions]
    db.add(plan)
    db.flush()
    link_unplanned(db, plan.start_date, plan.end_date)  # allenamenti già fatti nei giorni del piano
    db.commit()
    db.refresh(plan)
    return plan


def apply_changes(db: Session, changes: list[AdaptChange]) -> dict:
    """Applica le modifiche proposte dal coach. Ritorna i conteggi; le modifiche non applicabili vengono saltate."""
    res = {"modified": 0, "deleted": 0, "added": 0, "skipped": 0}
    for c in changes:
        p = db.get(PlannedWorkout, c.planned_id) if c.planned_id else None
        if c.action == "delete" and p and not p.completed:
            db.delete(p)
            res["deleted"] += 1
        elif c.action == "modify" and p and not p.completed:
            for f in SESSION_FIELDS:
                v = getattr(c, f)
                if v is None and f in ("date", "sport", "title"):
                    continue  # campi obbligatori: se mancano si tengono quelli esistenti
                setattr(p, f, v)
            if c.exercises or c.blocks:  # struttura assente nella modifica → si tiene quella esistente
                p.exercises = [e.model_dump() for e in c.exercises]
                p.blocks = [b.model_dump() for b in c.blocks]
            res["modified"] += 1
        elif c.action == "add" and c.date and c.sport and c.title:
            db.add(PlannedWorkout(**{f: getattr(c, f) for f in SESSION_FIELDS},
                                  exercises=[e.model_dump() for e in c.exercises],
                                  blocks=[b.model_dump() for b in c.blocks]))
            res["added"] += 1
        else:
            res["skipped"] += 1
    db.flush()
    link_unplanned(db)
    db.commit()
    return res
