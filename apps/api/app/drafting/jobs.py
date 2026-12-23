"""Drafting a tender's bid documents by itself once its documents have been read."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.queue import enqueue
from app.models import Tender

JOB_KIND_PREPARE = "bid_prepare"


async def queue_preparing(session: AsyncSession, tender: Tender) -> None:
    await enqueue(session, JOB_KIND_PREPARE, {"tender_id": str(tender.id)})


async def run_preparing(session: AsyncSession, store, tender_id: uuid.UUID) -> int:
    from app.drafting.routes import prepare_bid_documents

    tender = await session.get(Tender, tender_id)
    if tender is None:
        return 0
    created = await prepare_bid_documents(session, store, tender, None, fill_with_ai=True)
    await session.commit()
    return created
