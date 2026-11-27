"""Reading a tender's documents: start it, see what was found, and correct it."""

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.models import DocumentText, ExtractedItem, Tender, TenderAnalysis, TenderFile
from app.reading.pipeline import field_value_from_json, now, request_reading
from app.reading.schemas import (
    AnalysisOut,
    FileReadingOut,
    ItemFileOut,
    ItemIn,
    ItemOut,
    ItemPatch,
    ReadingOut,
    normalised_field_value,
)
from app.tenders import service as tenders

router = APIRouter(tags=["reading"])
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


def _filled(tender: Tender) -> dict:
    return dict((tender.raw or {}).get("filled_from_documents") or {})


def item_out(item: ExtractedItem, tender: Tender, filenames: dict[uuid.UUID, str]) -> ItemOut:
    differs = False
    if item.kind == "field" and item.field_key:
        column = getattr(tender, item.field_key, None)
        differs = (
            column is not None
            and _filled(tender).get(item.field_key) != str(item.id)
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


@router.post("/tenders/{tender_id}/analysis", status_code=status.HTTP_202_ACCEPTED, response_model=AnalysisOut)
async def start_reading(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnalysisOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    documents = await session.scalar(
        select(func.count()).select_from(TenderFile).where(
            TenderFile.tender_id == tender.id, TenderFile.kind == "tender_document", TenderFile.removed_at.is_(None)
        )
    )
    if not documents:
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload the tender documents first.")
    analysis = await request_reading(session, tender, user.id, "manual")
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.reading_requested",
        entity_type="tender", entity_id=tender.id, details={"analysis_id": str(analysis.id)},
    )
    await session.commit()
    return AnalysisOut.model_validate(analysis)


@router.get("/tenders/{tender_id}/analysis", response_model=ReadingOut)
async def get_reading(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ReadingOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    analysis = await session.scalar(
        select(TenderAnalysis)
        .where(TenderAnalysis.tender_id == tender.id, TenderAnalysis.company_id == user.company_id)
        .order_by(TenderAnalysis.created_at.desc(), TenderAnalysis.id)
        .limit(1)
    )
    rows = await session.execute(
        select(TenderFile, DocumentText)
        .outerjoin(
            DocumentText,
            and_(DocumentText.stored_file_id == TenderFile.stored_file_id, DocumentText.company_id == TenderFile.company_id),
        )
        .where(
            TenderFile.tender_id == tender.id, TenderFile.company_id == user.company_id,
            TenderFile.kind == "tender_document", TenderFile.removed_at.is_(None),
        )
        .order_by(TenderFile.created_at, TenderFile.filename)
    )
    files = [
        FileReadingOut(
            tender_file_id=tf.id, filename=tf.filename, status=dt.status if dt else None,
            page_count=dt.page_count if dt else 0, ocr_pages_done=dt.ocr_pages_done if dt else 0,
            ocr_pages_total=dt.ocr_pages_total if dt else 0, message=dt.message if dt else None,
        )
        for tf, dt in rows.all()
    ]
    names = await filenames_for(session, tender)
    items = [item_out(i, tender, names) for i in await live_items(session, tender)]
    return ReadingOut(analysis=AnalysisOut.model_validate(analysis) if analysis else None, files=files, items=items)


@router.post("/tenders/{tender_id}/items", status_code=status.HTTP_201_CREATED, response_model=ItemOut)
async def add_item(tender_id: uuid.UUID, body: ItemIn, user: CurrentUser, session: SessionDep) -> ItemOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    if body.tender_file_id is not None:
        owner = await session.scalar(
            select(TenderFile.id).where(
                TenderFile.id == body.tender_file_id, TenderFile.tender_id == tender.id, TenderFile.removed_at.is_(None)
            )
        )
        if owner is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "tender_file_id is not a file of this tender")
    item = ExtractedItem(
        company_id=user.company_id, tender_id=tender.id, kind=body.kind, field_key=body.field_key, text=body.text,
        value=body.value, doc_type=body.doc_type, years_required=body.years_required, tender_file_id=body.tender_file_id,
        page=body.page, source="user",
    )
    session.add(item)
    await session.flush()
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.item_added",
        entity_type="tender", entity_id=tender.id, details={"item_id": str(item.id), "kind": item.kind},
    )
    await session.commit()
    await session.refresh(item)
    return item_out(item, tender, await filenames_for(session, tender))


@router.patch("/tenders/{tender_id}/items/{item_id}", response_model=ItemOut)
async def edit_item(tender_id: uuid.UUID, item_id: uuid.UUID, body: ItemPatch, user: CurrentUser, session: SessionDep) -> ItemOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    item = await live_item_or_404(session, tender, item_id)
    changes = body.model_dump(exclude_unset=True)
    if "value" in changes:
        if item.kind != "field" or not item.field_key:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "only a value item has a value")
        try:
            changes["value"] = normalised_field_value(item.field_key, changes["value"])
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    for name in ("text", "doc_type"):
        if name in changes and changes[name] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{name} can't be empty")
    for name, value in changes.items():
        setattr(item, name, value)
    item.user_edited, item.needs_review = True, False
    if "value" in changes and _filled(tender).get(item.field_key) == str(item.id):
        setattr(tender, item.field_key, field_value_from_json(item.field_key, item.value))
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.item_edited",
        entity_type="tender", entity_id=tender.id, details={"item_id": str(item.id), "fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(item)
    await session.refresh(tender)
    return item_out(item, tender, await filenames_for(session, tender))


@router.delete("/tenders/{tender_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_item(tender_id: uuid.UUID, item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    tender = await tender_or_404(session, user.company_id, tender_id)
    item = await live_item_or_404(session, tender, item_id)
    item.removed_at = now()  # the row stays: records are never deleted
    filled = _filled(tender)
    if item.kind == "field" and item.field_key and filled.get(item.field_key) == str(item.id):
        setattr(tender, item.field_key, None)
        filled.pop(item.field_key)
        tender.raw = {**(tender.raw or {}), "filled_from_documents": filled}
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.item_removed",
        entity_type="tender", entity_id=tender.id, details={"item_id": str(item.id), "kind": item.kind, "text": item.text[:200]},
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
