"""In-process job runner. Free hosting has no separate worker, so jobs run inside the web process."""

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.assist import JOB_KIND_RANK, rank_new_tenders
from app.ai.vectors import JOB_KIND_INDEX, index_tender
from app.config import get_settings
from app.jobs.crawl import JOB_KIND_CRAWL, run_crawl
from app.files.store import get_file_store
from app.drafting.jobs import JOB_KIND_PREPARE, run_preparing
from app.jobs.queue import claim_next, fail, finish
from app.library.reading import JOB_KIND_LIBRARY_READ, run_library_reading
from app.reading.pipeline import JOB_KIND_READ, run_reading
from app.annexures.jobs import JOB_KIND_ANNEXURE, run_annexure

log = logging.getLogger(__name__)
KEEP_AWAKE_SECONDS = 300


async def _crawl_handler(session: AsyncSession, payload: dict) -> None:
    await run_crawl(session, uuid.UUID(payload["company_id"]), payload["source"])


async def _read_handler(session: AsyncSession, payload: dict) -> None:
    await run_reading(session, get_file_store(), uuid.UUID(payload["analysis_id"]))


async def _library_read_handler(session: AsyncSession, payload: dict) -> None:
    await run_library_reading(session, get_file_store(), uuid.UUID(payload["library_document_id"]))


async def _prepare_handler(session: AsyncSession, payload: dict) -> None:
    await run_preparing(session, get_file_store(), uuid.UUID(payload["tender_id"]))


async def _rank_handler(session: AsyncSession, payload: dict) -> None:
    await rank_new_tenders(session, uuid.UUID(payload["company_id"]))


async def _index_handler(session: AsyncSession, payload: dict) -> None:
    from app.models import Tender

    tender = await session.get(Tender, uuid.UUID(payload["tender_id"]))
    if tender is not None:
        await index_tender(session, get_file_store(), tender)


async def _annexure_handler(session: AsyncSession, payload: dict) -> None:
    await run_annexure(session, get_file_store(), uuid.UUID(payload["annexure_id"]))


HANDLERS: dict[str, Callable[[AsyncSession, dict], Awaitable[None]]] = {
    JOB_KIND_CRAWL: _crawl_handler,
    JOB_KIND_READ: _read_handler,
    JOB_KIND_RANK: _rank_handler,
    JOB_KIND_INDEX: _index_handler,
    JOB_KIND_LIBRARY_READ: _library_read_handler,
    JOB_KIND_PREPARE: _prepare_handler,
    JOB_KIND_ANNEXURE: _annexure_handler,
}


ANNEXURE_CHECK_SECONDS = 600  # the annexure checker looks for stuck steps this often while the runner is idle


class JobRunner:
    def __init__(self, sessionmaker):
        self.sessionmaker = sessionmaker
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()
        self._last_annexure_check: float | None = None

    async def check_annexures_if_due(self, now: float | None = None) -> dict | None:
        """Every ANNEXURE_CHECK_SECONDS: check unfinished annexures and restart a stuck one once (the same work as
        POST /jobs/annexure-checks, so no outside scheduler or token is needed). None when not due yet."""
        now = time.monotonic() if now is None else now
        if self._last_annexure_check is not None and now - self._last_annexure_check < ANNEXURE_CHECK_SECONDS:
            return None
        self._last_annexure_check = now
        from app.annexures.checker import check_unfinished
        from app.annexures.jobs import load_step_modules

        load_step_modules()
        async with self.sessionmaker() as session:
            return await check_unfinished(session)

    async def _keep_awake(self) -> None:
        """Free hosts sleep after idle minutes; ping our own health URL while a job runs."""
        url = get_settings().public_base_url
        if not url:
            return
        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                await asyncio.sleep(KEEP_AWAKE_SECONDS)
                with contextlib.suppress(httpx.HTTPError):
                    await client.get(f"{url.rstrip('/')}/health")

    async def run_once(self) -> bool:
        """Claim and run one job. Returns False when there was nothing to do."""
        async with self.sessionmaker() as session:
            job = await claim_next(session)
            if job is None:
                await session.commit()
                return False
            await session.commit()
            job_id = job.id
            handler = HANDLERS.get(job.kind)
            pinger = asyncio.create_task(self._keep_awake())
            try:
                if handler is None:
                    raise ValueError(f"unknown job kind {job.kind!r}")
                await handler(session, dict(job.payload))
            except Exception as exc:
                log.exception("job %s failed", job_id)
                await session.rollback()
                job = await session.merge(job)
                await fail(session, job, f"{type(exc).__name__}: {exc}")
            else:
                job = await session.merge(job)
                await finish(session, job)
            finally:
                pinger.cancel()
            await session.commit()
            return True

    async def _loop(self) -> None:
        poll = get_settings().job_poll_seconds
        while not self._stopping.is_set():
            try:
                worked = await self.run_once()
            except Exception:
                log.exception("job runner iteration failed")
                worked = False
            if not worked:
                try:
                    await self.check_annexures_if_due()
                except Exception:
                    log.exception("annexure check failed")
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._stopping.wait(), timeout=poll)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stopping.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
