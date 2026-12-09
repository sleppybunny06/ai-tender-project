"""Bid/no-bid assessment of one tender, and relevance ranking of new tenders. Results are kept on
Tender.ai so they are paid for once and shown to everyone."""

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import ai_enabled, structured
from app.ai.context import company_brief, tender_brief, tender_row
from app.config import get_settings
from app.jobs.queue import enqueue
from app.models import Job, Tender

JOB_KIND_RANK = "ai_rank"
RANK_BATCH = 40

ASSESS_SYSTEM = """You advise an Indian bid team on whether to bid for a government tender. You get \
the tender (details, eligibility criteria, required documents with whether the company's document \
library has each, annexures, risks) and the company (profile with turnover by year, document library \
with expiry, watch list showing what it sells).

Judge each eligibility criterion against the company's evidence. A criterion is met only when the \
profile or library shows it; unknown is not met, say what would prove it. Remember MSE/startup \
exemptions from turnover, experience and EMD when the company has Udyam registration.

verdict: "bid" when every hard criterion is met or easily fixable before closing, "no_bid" when a hard \
criterion can't be met, "review" when it hinges on facts not in the data. fit_score 0-100. Keep each \
line short and concrete, with numbers and document names."""

RANK_SYSTEM = """You sort new government tenders for an Indian company by how likely it is to bid. \
You get the company (profile, document library, watch list: the keywords and organisations it \
follows describe what it sells) and a list of tenders. Score each 0-100: 80+ squarely its line of \
business, 50-79 related or partly in scope, below 50 not its business. reason: one short line. \
Return every tender id given, once."""


class Gap(BaseModel):
    criterion: str
    issue: str
    fix: str


class Assessment(BaseModel):
    verdict: Literal["bid", "no_bid", "review"]
    fit_score: int = Field(ge=0, le=100)
    summary: str
    strengths: list[str]
    gaps: list[Gap]
    missing_documents: list[str]
    questions_for_authority: list[str]
    next_steps: list[str]


class Relevance(BaseModel):
    tender_id: str
    score: int = Field(ge=0, le=100)
    reason: str


class Ranking(BaseModel):
    tenders: list[Relevance]


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


async def assess_tender(session: AsyncSession, tender: Tender) -> dict:
    """Assess the tender, store the result on it (the caller commits), and return it."""
    data = {"tender": await tender_brief(session, tender), "company": await company_brief(session, tender.company_id)}
    content = f"<data>\n{json.dumps(data, ensure_ascii=False, default=str)}\n</data>\nAssess this tender for the company."
    result = await structured(ASSESS_SYSTEM, content, Assessment)
    stored = {**result.model_dump(), "model": get_settings().ai_model, "at": _stamp()}
    tender.ai = {**(tender.ai or {}), "assessment": stored}
    return stored


async def rank_new_tenders(session: AsyncSession, company_id: uuid.UUID, limit: int = 120) -> int:
    """Score the company's new tenders that have no relevance yet. Returns how many were scored."""
    pending = list(
        await session.scalars(
            select(Tender)
            .where(Tender.company_id == company_id, Tender.status == "new", ~Tender.ai.has_key("relevance"))
            .order_by(Tender.created_at.desc())
            .limit(limit)
        )
    )
    if not pending:
        return 0
    company = await company_brief(session, company_id)
    await session.commit()  # no transaction held open across the API calls
    scored = 0
    for start in range(0, len(pending), RANK_BATCH):
        batch = {str(t.id): t for t in pending[start:start + RANK_BATCH]}
        rows = [
            {k: v for k, v in tender_row(t).items() if k in ("id", "title", "authority", "department", "category", "location", "value_inr")}
            for t in batch.values()
        ]
        content = (
            f"<company>\n{json.dumps(company, ensure_ascii=False, default=str)}\n</company>\n"
            f"<tenders>\n{json.dumps(rows, ensure_ascii=False, default=str)}\n</tenders>"
        )
        ranking = await structured(RANK_SYSTEM, content, Ranking, effort="low")
        for r in ranking.tenders:
            tender = batch.get(r.tender_id)
            if tender is not None:
                tender.ai = {**(tender.ai or {}), "relevance": {"score": r.score, "reason": r.reason, "at": _stamp()}}
                scored += 1
        await session.commit()
    return scored


async def queue_ranking(session: AsyncSession, company_id: uuid.UUID) -> None:
    """Queue a ranking job unless AI is off or one is already waiting. Flushes; the caller commits."""
    if not ai_enabled():
        return
    waiting = await session.scalar(
        select(Job.id).where(Job.kind == JOB_KIND_RANK, Job.status == "queued", Job.payload["company_id"].astext == str(company_id))
    )
    if waiting is None:
        await enqueue(session, JOB_KIND_RANK, {"company_id": str(company_id)})
