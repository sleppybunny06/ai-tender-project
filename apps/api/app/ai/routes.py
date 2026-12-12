import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.activity import log_activity
from app.ai.assist import assess_tender, rank_new_tenders
from app.ai.chat import ChatIn, chat_events
from app.ai.client import AI_OFF, OPERATIONS, AiError, ai_enabled, month_spend
from app.ai.vectors import VECTORS_OFF, queue_indexing, vectors_enabled
from app.auth.deps import AdminUser, CurrentUser, SessionDep
from app.config import get_settings
from app.files.store import FileStore, get_file_store
from app.models import AiUsage, TenderAnalysis, Tender
from app.reading.queries import tender_or_404

router = APIRouter(prefix="/ai", tags=["ai"])


class AiStatusOut(BaseModel):
    enabled: bool
    model: str | None
    ocr_engine: str
    document_search: bool  # chunk vectors in Cloudflare Vectorize


def _require_ai() -> None:
    if not ai_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, AI_OFF)


@router.get("/status", response_model=AiStatusOut)
async def ai_status(user: CurrentUser) -> AiStatusOut:
    s = get_settings()
    return AiStatusOut(
        enabled=ai_enabled(), model=s.ai_model if ai_enabled() else None, ocr_engine=s.ocr_engine,
        document_search=vectors_enabled(),
    )


@router.post("/chat")
async def chat(
    body: ChatIn, user: CurrentUser, session: SessionDep, store: Annotated[FileStore, Depends(get_file_store)]
) -> StreamingResponse:
    _require_ai()

    async def events():
        async for event in chat_events(session, store, user, body):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/tenders/{tender_id}/assessment")
async def get_assessment(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    tender = await tender_or_404(session, user.company_id, tender_id)
    return {"assessment": (tender.ai or {}).get("assessment"), "reading": (tender.ai or {}).get("reading")}


@router.post("/tenders/{tender_id}/assessment")
async def run_assessment(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep, force: bool = False) -> dict:
    """Assess the tender. The stored assessment is returned without a new AI call while its inputs (criteria,
    company records, checks) are unchanged, unless `force`."""
    _require_ai()
    tender = await tender_or_404(session, user.company_id, tender_id)
    try:
        result = await assess_tender(session, tender, force=force, user_id=user.id)
    except AiError as exc:
        await session.commit()  # keep the usage record of the failed call
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.assessed", entity_type="tender",
        entity_id=tender.id, details={"verdict": result["verdict"], "fit_score": result["fit_score"], "reused": bool(result.get("reused"))},
    )
    await session.commit()
    return {"assessment": result, "reading": (tender.ai or {}).get("reading")}


@router.get("/usage")
async def usage(user: AdminUser, session: SessionDep, days: int = 30) -> dict:
    """The company's Claude usage over the last `days`: calls, tokens, duration and estimated cost by operation and
    model (counts only; no prompt or answer text is stored)."""
    from datetime import UTC, datetime, timedelta

    days = max(1, min(days, 366))
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await session.execute(
        select(
            AiUsage.operation, AiUsage.model, AiUsage.status, func.count(), func.sum(AiUsage.input_tokens),
            func.sum(AiUsage.output_tokens), func.sum(AiUsage.cache_read_tokens), func.sum(AiUsage.cache_write_tokens),
            func.sum(AiUsage.duration_ms), func.sum(AiUsage.cost_usd),
        )
        .where(AiUsage.company_id == user.company_id, AiUsage.created_at >= since)
        .group_by(AiUsage.operation, AiUsage.model, AiUsage.status)
        .order_by(AiUsage.operation)
    )
    out = [
        {"operation": op, "label": OPERATIONS.get(op, op), "model": model, "status": st, "calls": n,
         "input_tokens": int(i or 0), "output_tokens": int(o or 0), "cache_read_tokens": int(cr or 0),
         "cache_write_tokens": int(cw or 0), "duration_ms": int(ms or 0), "estimated_cost_usd": str(cost or 0)}
        for op, model, st, n, i, o, cr, cw, ms, cost in rows.all()
    ]
    s = get_settings()
    return {
        "days": days, "rows": out,
        "total_estimated_cost_usd": str(round(sum((float(r["estimated_cost_usd"]) for r in out), 0.0), 6)),
        "month_to_date_usd": str(await month_spend(session, user.company_id)),
        "monthly_budget_usd": s.ai_monthly_budget_usd or None,
        "note": "Costs are estimates from token counts at list prices.",
    }


@router.post("/rank")
async def rank(user: CurrentUser, session: SessionDep) -> dict:
    """Score new tenders that have no relevance yet, now."""
    _require_ai()
    try:
        scored = await rank_new_tenders(session, user.company_id)
    except AiError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return {"scored": scored}


@router.post("/index")
async def index_all(user: AdminUser, session: SessionDep) -> dict:
    """Queue document-search indexing for open tenders whose documents were read but aren't indexed
    (for tenders read before search was set up)."""
    if not vectors_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, VECTORS_OFF)
    from datetime import UTC, datetime

    read = select(TenderAnalysis.tender_id).where(TenderAnalysis.status == "done")
    tenders = await session.scalars(
        select(Tender).where(
            Tender.company_id == user.company_id, Tender.id.in_(read), Tender.status != "dropped",
            or_(Tender.closing_at.is_(None), Tender.closing_at > datetime.now(UTC)), ~Tender.ai.has_key("index"),
        ).order_by(Tender.closing_at.asc().nulls_last())
    )
    queued = 0
    for tender in tenders:
        await queue_indexing(session, tender)
        queued += 1
    await session.commit()
    return {"queued": queued}
