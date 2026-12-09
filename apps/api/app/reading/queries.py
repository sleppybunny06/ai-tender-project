"""Lookups shared by the reading and checklist endpoints."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExtractedItem, Tender, TenderFile
from app.reading.pipeline import field_value_from_json
from app.reading.schemas import ItemFileOut, ItemOut
from app.tenders import service as tenders

KIND_ORDER = ("field", "required_document", "eligibility", "annexure")


async def tender_or_404(session: AsyncSession, company_id: uuid.UUID, tender_id: uuid.UUID) -> Tender:
    tender = await tenders.get_tender(session, company_id, tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    return tender


async def live_item_or_404(session: AsyncSession, tender: Tender, item_id: uuid.UUID) -> ExtractedItem:
    item = await session.scalar(
        select(ExtractedItem).where(
            ExtractedItem.id == item_id, ExtractedItem.tender_id == tender.id, ExtractedItem.company_id == tender.company_id,
            ExtractedItem.removed_at.is_(None), ExtractedItem.superseded_at.is_(None),
        )
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
    return item


def filled_map(tender: Tender) -> dict:
    return dict((tender.raw or {}).get("filled_from_documents") or {})


def item_out(item: ExtractedItem, tender: Tender, filenames: dict[uuid.UUID, str]) -> ItemOut:
    differs = False
    if item.kind == "field" and item.field_key:
        column = getattr(tender, item.field_key, None)
        differs = (
            column is not None
            and filled_map(tender).get(item.field_key) != str(item.id)
            and field_value_from_json(item.field_key, item.value) != column
        )
    file = None
    if item.tender_file_id and item.tender_file_id in filenames:
        file = ItemFileOut(tender_file_id=item.tender_file_id, filename=filenames[item.tender_file_id])
    return ItemOut(
        id=item.id, kind=item.kind, field_key=item.field_key, text=item.text, value=item.value, doc_type=item.doc_type,
        years_required=item.years_required, file=file, page=item.page, snippet=item.snippet, source=item.source,
        needs_review=item.needs_review, user_edited=item.user_edited, checklist_choice=item.checklist_choice,
        differs_from_portal=differs,
    )


async def filenames_for(session: AsyncSession, tender: Tender) -> dict[uuid.UUID, str]:
    """Every file ever attached to the tender: an item keeps its source even after the file is removed."""
    rows = await session.execute(select(TenderFile.id, TenderFile.filename).where(TenderFile.tender_id == tender.id))
    return {row.id: row.filename for row in rows}


async def live_items(session: AsyncSession, tender: Tender, *where) -> list[ExtractedItem]:
    order = case({kind: i for i, kind in enumerate(KIND_ORDER)}, value=ExtractedItem.kind, else_=len(KIND_ORDER))
    return list(
        await session.scalars(
            select(ExtractedItem)
            .where(
                ExtractedItem.tender_id == tender.id, ExtractedItem.company_id == tender.company_id,
                ExtractedItem.removed_at.is_(None), ExtractedItem.superseded_at.is_(None), *where,
            )
            .order_by(order, ExtractedItem.page.asc().nulls_last(), ExtractedItem.created_at, ExtractedItem.text)
        )
    )
