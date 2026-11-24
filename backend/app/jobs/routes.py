import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, SessionDep, require_header_token
from app.jobs.crawl import CRAWL_SOURCES, JOB_KIND_CRAWL
from app.jobs.queue import enqueue
from app.models import Company, CrawlRun, Job

router = APIRouter(tags=["jobs"])
cron_auth = Depends(require_header_token("X-Cron-Token", "cron_token"))


class CrawlRequest(BaseModel):
    sources: list[Literal["gem", "cppp", "jharkhand"]] = Field(default_factory=lambda: list(CRAWL_SOURCES), min_length=1)


class Enqueued(BaseModel):
    job_ids: list[uuid.UUID]
    skipped: list[str] = Field(default_factory=list)  # sources already queued or running


class CrawlRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    source: str
    mode: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    found: int
    created: int
    updated: int
    error: str | None
    warnings: list[str]


async def _enqueue_crawls(session, company_id: uuid.UUID, body: CrawlRequest | None) -> Enqueued:
    sources = list(dict.fromkeys((body or CrawlRequest()).sources))
    pending = await session.execute(
        select(Job.payload).where(Job.kind == JOB_KIND_CRAWL, Job.status.in_(("queued", "running")))
    )
    busy = {p.get("source") for (p,) in pending.all() if p.get("company_id") == str(company_id)}
    jobs = [
        await enqueue(session, JOB_KIND_CRAWL, {"source": s, "company_id": str(company_id)}) for s in sources if s not in busy
    ]
    await session.commit()
    return Enqueued(job_ids=[j.id for j in jobs], skipped=[s for s in sources if s in busy])


@router.post("/jobs/crawl", response_model=Enqueued, status_code=status.HTTP_202_ACCEPTED, dependencies=[cron_auth])
async def cron_crawl(session: SessionDep, body: CrawlRequest | None = None) -> Enqueued:
    company = (await session.execute(select(Company).order_by(Company.created_at))).scalars().first()
    if company is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "no company configured")
    return await _enqueue_crawls(session, company.id, body)


@router.post("/crawl-runs", response_model=Enqueued, status_code=status.HTTP_202_ACCEPTED)
async def run_now(user: CurrentUser, session: SessionDep, body: CrawlRequest | None = None) -> Enqueued:
    return await _enqueue_crawls(session, user.company_id, body)


@router.get("/crawl-runs", response_model=list[CrawlRunOut])
async def list_runs(user: CurrentUser, session: SessionDep, limit: int = Query(50, ge=1, le=200)) -> list[CrawlRun]:
    rows = await session.execute(
        select(CrawlRun).where(CrawlRun.company_id == user.company_id).order_by(CrawlRun.started_at.desc()).limit(limit)
    )
    return list(rows.scalars())
