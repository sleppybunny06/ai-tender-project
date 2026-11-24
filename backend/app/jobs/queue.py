"""A small Postgres-backed job queue. Jobs survive restarts; stale running jobs are reclaimed."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Job


def _now() -> datetime:
    return datetime.now(UTC)


async def enqueue(session: AsyncSession, kind: str, payload: dict, run_after: datetime | None = None) -> Job:
    job = Job(kind=kind, payload=payload, status="queued", attempts=0, run_after=run_after or _now())
    session.add(job)
    await session.flush()
    return job


async def claim_next(session: AsyncSession) -> Job | None:
    now = _now()
    stale = now - timedelta(minutes=get_settings().job_stale_minutes)
    job = await session.scalar(
        select(Job)
        .where(
            or_(
                and_(Job.status == "queued", Job.run_after <= now),
                and_(Job.status == "running", Job.locked_at < stale),
            )
        )
        .order_by(Job.run_after)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    job.status = "running"
    job.locked_at = now
    job.attempts += 1
    await session.flush()
    return job


async def finish(session: AsyncSession, job: Job) -> None:
    job.status = "done"
    job.locked_at = None
    job.error = None
    await session.flush()


async def fail(session: AsyncSession, job: Job, error: str) -> None:
    job.error = error[:2000]
    job.locked_at = None
    if job.attempts >= get_settings().job_max_attempts:
        job.status = "failed"
    else:
        job.status = "queued"
        job.run_after = _now() + timedelta(minutes=2**job.attempts)
    await session.flush()
