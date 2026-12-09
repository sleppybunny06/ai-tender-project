import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tender
from app.tenders.schemas import (
    CONTENT_FIELDS,
    ManualTenderIn,
    TenderFilters,
    TenderIn,
    TenderOut,
    TenderPage,
    TenderStatus,
    UpsertResult,
)

# Statuses where a newly published corrigendum matters to the team.
_WATCHED_STATUSES = {"shortlisted", "documents_received", "analysed"}


def _merge(tender: Tender, record: TenderIn) -> None:
    """Apply incoming values onto an existing tender. None never blanks out a stored value."""
    for name in CONTENT_FIELDS:
        value = getattr(record, name)
        if value is not None:
            setattr(tender, name, value)
    if record.raw:
        tender.raw = {**(tender.raw or {}), **record.raw}
    if record.expected_documents:
        known = list(tender.expected_documents or [])
        new_names = [d for d in record.expected_documents if d not in known]
        if new_names:
            tender.expected_documents = known + new_names
            if tender.status in _WATCHED_STATUSES:
                tender.documents_changed = True


async def upsert_tenders(session: AsyncSession, company_id: uuid.UUID, records: list[TenderIn]) -> UpsertResult:
    created = updated = 0
    # De-duplicate within the batch: the last record for a key wins.
    by_key: dict[tuple[str, str], TenderIn] = {(r.portal, r.portal_ref): r for r in records}
    for (portal, ref), record in by_key.items():
        tender = await session.scalar(
            select(Tender).where(Tender.company_id == company_id, Tender.portal == portal, Tender.portal_ref == ref)
        )
        if tender is None:
            tender = Tender(company_id=company_id, portal=portal, portal_ref=ref, title=record.title)
            tender.expected_documents = []
            tender.raw = {}
            session.add(tender)
            created += 1
        else:
            updated += 1
        _merge(tender, record)
    await session.flush()
    if created:
        from app.ai.assist import queue_ranking  # app.ai reads tenders' reading, which imports this module

        await queue_ranking(session, company_id)
    return UpsertResult(created=created, updated=updated)


def _order(sort: str) -> tuple:
    by_closing = (Tender.closing_at.asc().nulls_last(), Tender.created_at.desc())
    if sort == "relevance":
        return (Tender.ai["relevance"]["score"].as_integer().desc().nulls_last(), *by_closing)
    return by_closing


async def list_tenders(session: AsyncSession, company_id: uuid.UUID, f: TenderFilters) -> TenderPage:
    conditions = [Tender.company_id == company_id]
    if f.portal:
        conditions.append(Tender.portal == f.portal)
    if f.status:
        conditions.append(Tender.status == f.status)
    if f.q:
        like = f"%{f.q.strip()}%"
        conditions.append(or_(Tender.title.ilike(like), Tender.reference_no.ilike(like), Tender.authority.ilike(like)))
    if f.authority:
        conditions.append(Tender.authority.ilike(f"%{f.authority.strip()}%"))
    if f.closing_from:
        conditions.append(Tender.closing_at >= f.closing_from)
    if f.closing_to:
        conditions.append(Tender.closing_at <= f.closing_to)
    if f.value_min is not None:
        conditions.append(Tender.value_inr >= f.value_min)
    if f.value_max is not None:
        conditions.append(Tender.value_inr <= f.value_max)

    total = await session.scalar(select(func.count()).select_from(Tender).where(*conditions)) or 0
    rows = await session.execute(
        select(Tender)
        .where(*conditions)
        .order_by(*_order(f.sort))
        .offset((f.page - 1) * f.page_size)
        .limit(f.page_size)
    )
    items = [TenderOut.model_validate(t) for t in rows.scalars()]
    return TenderPage(items=items, total=total, page=f.page, page_size=f.page_size)


async def get_tender(session: AsyncSession, company_id: uuid.UUID, tender_id: uuid.UUID) -> Tender | None:
    tender = await session.get(Tender, tender_id)
    if tender is None or tender.company_id != company_id:
        return None
    return tender


async def create_manual_tender(session: AsyncSession, company_id: uuid.UUID, body: ManualTenderIn) -> Tender:
    tender = Tender(
        company_id=company_id,
        portal="manual",
        portal_ref=f"manual-{uuid.uuid4().hex[:12]}",
        expected_documents=[],
        raw={},
        **body.model_dump(),
    )
    session.add(tender)
    await session.flush()
    return tender


async def change_status(session: AsyncSession, tender: Tender, status: TenderStatus) -> str:
    previous = tender.status
    tender.status = status
    await session.flush()
    return previous
