"""One crawl of one portal: watch list in, tenders upserted, a CrawlRun recorded either way."""

import uuid
from datetime import UTC, datetime
from typing import Literal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import CrawlRun, Tender
from app.tenders.schemas import validate_records
from app.tenders.service import upsert_tenders
from app.watchlist.routes import load_watchlist
from sources.base import SourceError, TenderSource
from sources.gem import GemFetcher
from sources.nic import NicFetcher

JOB_KIND_CRAWL = "crawl"
CRAWL_SOURCES = ("gem", "cppp", "jharkhand")
Source = Literal["gem", "cppp", "jharkhand"]


def make_fetcher(source: str, client: httpx.AsyncClient, delay: float) -> TenderSource:
    if source == "gem":
        settings = get_settings()
        return GemFetcher(client, delay=delay, max_pages=settings.gem_max_pages, require_title_match=settings.gem_require_title_match)
    return NicFetcher(source, client, delay=delay)


async def _known(session: AsyncSession, company_id: uuid.UUID, source: str) -> dict[str, datetime | None]:
    rows = await session.execute(
        select(Tender.portal_ref, Tender.closing_at).where(Tender.company_id == company_id, Tender.portal == source)
    )
    return {ref: closing for ref, closing in rows.all()}


async def run_crawl(session: AsyncSession, company_id: uuid.UUID, source: Source) -> CrawlRun:
    settings = get_settings()
    run = CrawlRun(company_id=company_id, source=source, mode="hosted", status="running", warnings=[])
    session.add(run)
    await session.commit()

    if getattr(settings, f"crawl_mode_{source}") == "runner":
        run.status = "skipped"
        run.error = "handled by local runner"
        run.finished_at = datetime.now(UTC)
        await session.commit()
        return run

    try:
        watch = await load_watchlist(session, company_id)
        known = await _known(session, company_id, source)
        # Don't hold a transaction (and a pooler connection) open during a minutes-long portal fetch.
        await session.commit()
        async with httpx.AsyncClient(
            timeout=30, headers={"User-Agent": settings.crawl_user_agent}, follow_redirects=True
        ) as client:
            result = await make_fetcher(source, client, settings.crawl_delay_seconds).fetch(watch, known)
        records, skipped = validate_records(result.records, portal=source)
        upsert = await upsert_tenders(session, company_id, records)
    except SourceError as exc:
        await session.rollback()
        run.status, run.error = "failed", str(exc)
    except Exception as exc:  # a bug, not the portal: record it so it shows on the status screen
        await session.rollback()
        run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"
    else:
        run.status = "succeeded"
        run.found = len(records)
        run.created, run.updated = upsert.created, upsert.updated
        run.warnings = result.warnings + skipped
    run.finished_at = datetime.now(UTC)
    session.add(run)
    await session.commit()
    return run
