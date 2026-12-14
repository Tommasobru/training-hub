"""Endpoint REST dell'AI Coach (chat, schede, confronto provider, impostazioni)."""
import json
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.agent import coach, llm
from backend.database import get_db
from backend.models import ChatMessage, LLMComparison
from backend.schemas import AdaptApply, AdaptRequest, ChatIn, ChatMessageOut, PlanRequest, ProgramRequest
from backend.services import plan_notify
from backend.services.plans import apply_changes
from backend.services.settings import ACTIVE_PROVIDER, ATHLETE_PROFILE, get_setting, set_setting

router = APIRouter(prefix="/api/coach", tags=["coach"])


class QuickActionIn(BaseModel):
    action: str
    provider: str | None = None


class ParseIn(BaseModel):
    text: str
    force_sport: str | None = None


class ProviderChatIn(ChatIn):
    provider: str | None = None


class ProviderPlanIn(PlanRequest):
    provider: str | None = None


class ProviderProgramIn(ProgramRequest):
    provider: str | None = None


class ProviderAdaptIn(AdaptRequest):
    provider: str | None = None


class CompareIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    providers: list[str] = ["anthropic", "openai"]


class ComparePlanIn(PlanRequest):
    providers: list[str] = ["anthropic", "openai"]


class VoteIn(BaseModel):
    winner: str  # provider | "pari"


class SettingsIn(BaseModel):
    provider: str | None = None
    athlete_profile: str | None = Field(default=None, max_length=20000)


def _err(e: llm.LLMError) -> HTTPException:
    return HTTPException(status_code=503, detail=str(e))


def _check_provider(p: str | None) -> str | None:
    if p is not None and p not in llm.PROVIDERS:
        raise HTTPException(400, f"Provider sconosciuto: {p}")
    return p


def _check_providers(ps: list[str]) -> list[str]:
    ps = list(dict.fromkeys(ps))
    if len(ps) < 2:
        raise HTTPException(400, "Servono almeno due provider da confrontare")
    for p in ps:
        _check_provider(p)
    return ps


# ---------------- Impostazioni coach ----------------
@router.get("/settings")
def get_coach_settings():
    return {**llm.describe(), "athlete_profile": get_setting(ATHLETE_PROFILE, "")}


@router.put("/settings")
def put_coach_settings(data: SettingsIn):
    if data.provider is not None:
        if data.provider not in (*llm.PROVIDERS, "none"):
            raise HTTPException(400, f"Provider sconosciuto: {data.provider}")
        set_setting(ACTIVE_PROVIDER, data.provider)
    if data.athlete_profile is not None:
        set_setting(ATHLETE_PROFILE, data.athlete_profile.strip())
    return get_coach_settings()


# ---------------- Chat ----------------
@router.get("/history", response_model=list[ChatMessageOut])
def history(limit: int = 100, db: Session = Depends(get_db)):
    rows = list(db.scalars(select(ChatMessage).order_by(ChatMessage.id.desc()).limit(limit)))
    return list(reversed(rows))


@router.delete("/history", status_code=204)
def clear_history(db: Session = Depends(get_db)):
    db.execute(delete(ChatMessage))
    db.commit()


@router.post("/chat")
async def chat(data: ProviderChatIn):
    """Risposta del coach; può includere `plan_draft` (piano proposto) o `adaptation` (modifiche proposte)."""
    try:
        return await coach.chat_with_actions(data.message, channel="web", provider=_check_provider(data.provider))
    except llm.LLMError as e:
        raise _err(e)


@router.post("/quick")
async def quick(data: QuickActionIn):
    try:
        return {"answer": await coach.quick_action(data.action, provider=_check_provider(data.provider))}
    except llm.LLMError as e:
        raise _err(e)


@router.post("/generate-plan")
async def generate_plan(data: ProviderPlanIn):
    try:
        return await coach.generate_plan(data.request, data.start_date, data.days, provider=_check_provider(data.provider))
    except llm.LLMError as e:
        raise _err(e)


@router.post("/generate-program")
async def generate_program(data: ProviderProgramIn):
    """Piano di più settimane composto da schede settimanali (da confermare con POST /api/plans)."""
    try:
        return await coach.generate_program(data.request, data.start_date, data.weeks,
                                            provider=_check_provider(data.provider))
    except llm.LLMError as e:
        raise _err(e)


@router.post("/adapt")
async def adapt(data: ProviderAdaptIn):
    """Propone modifiche alle sessioni pianificate in base alle sensazioni dell'atleta. Non salva nulla."""
    try:
        return await coach.adapt_plan(data.request, data.session_id, data.days_ahead,
                                      provider=_check_provider(data.provider))
    except llm.LLMError as e:
        raise _err(e)


@router.post("/apply-adaptation")
def apply_adaptation(data: AdaptApply, background: BackgroundTasks, db: Session = Depends(get_db)):
    res = apply_changes(db, data.changes)
    applied = res["modified"] + res["deleted"] + res["added"]
    if applied:
        coach.record_note(f"✅ Modifiche applicate al calendario: {res['modified']} modificate, "
                          f"{res['added']} aggiunte, {res['deleted']} eliminate.")
        background.add_task(plan_notify.send_weeks_safe, "🔄 Piano aggiornato dal coach: ecco le settimane aggiornate.")
    return res


@router.post("/structure-sessions")
async def structure_sessions(plan_id: int | None = None, provider: str | None = None):
    """Rende «strutturate» (esercizi / fasi) le sessioni pianificate che hanno solo una descrizione testuale."""
    try:
        return await coach.structure_sessions(plan_id, provider=_check_provider(provider))
    except llm.LLMError as e:
        raise _err(e)


@router.post("/parse")
async def parse(data: ParseIn):
    try:
        return await coach.parse_message(data.text, force_sport=data.force_sport)
    except llm.LLMError as e:
        raise _err(e)


# ---------------- Confronto provider ----------------
@router.post("/compare")
async def compare(data: CompareIn):
    return await coach.compare_chat(data.message, _check_providers(data.providers))


@router.post("/compare-plan")
async def compare_plan(data: ComparePlanIn):
    return await coach.compare_plan(data.request, data.start_date, data.days, _check_providers(data.providers))


@router.post("/compare/{cid}/vote")
def vote(cid: int, data: VoteIn, db: Session = Depends(get_db)):
    row = db.get(LLMComparison, cid)
    if not row:
        raise HTTPException(404, "Confronto non trovato")
    if data.winner not in (*json.loads(row.answers_json).keys(), "pari"):
        raise HTTPException(400, "Vincitore non valido")
    row.winner = data.winner
    db.commit()
    return {"ok": True}


@router.get("/compare/stats")
def compare_stats(db: Session = Depends(get_db)):
    rows = db.execute(
        select(LLMComparison.winner, func.count()).where(LLMComparison.winner.is_not(None)).group_by(LLMComparison.winner)
    ).all()
    total = db.scalar(select(func.count()).select_from(LLMComparison))
    recent = db.scalars(select(LLMComparison).order_by(LLMComparison.id.desc()).limit(20)).all()
    return {
        "votes": {w: n for w, n in rows},
        "total": total,
        "recent": [
            {"id": r.id, "kind": r.kind, "question": r.question[:140], "winner": r.winner,
             "date": r.created_at.date().isoformat() if r.created_at else date.today().isoformat()}
            for r in recent
        ],
    }
