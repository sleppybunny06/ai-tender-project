"""Annexures: upload one (alone or for a tender), start one from an annexure the tender reading found, list,
see, remove and re-run from a step."""

import posixpath
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.annexures import steps
from app.annexures.checker import check_unfinished, current_checks
from app.annexures.jobs import load_step_modules, request_processing
from app.annexures.schemas import AnnexureOut, RerunIn
from app.auth.deps import CurrentUser, SessionDep, require_header_token
from app.config import get_settings
from app.files.routes import StoreDep
from app.files.service import UploadRejected, clean_filename, extension, ingest_upload
from app.files.store import FileStoreError
from app.models import Annexure, ExtractedItem
from app.reading.queries import tender_or_404

router = APIRouter(tags=["annexures"])


def annexure_out(a: Annexure) -> AnnexureOut:
    return AnnexureOut(
        id=a.id, title=a.title, source=a.source, tender_id=a.tender_id, extracted_item_id=a.extracted_item_id,
        tender_file_id=a.tender_file_id, stored_file_id=a.stored_file_id, parent_id=a.parent_id,
        page_from=a.page_from, page_to=a.page_to, steps=steps.as_list(a), items=a.items or [],
        orphaned_edits=a.orphaned_edits or [], checks=current_checks(a), reading_mode=a.reading_mode,
        signatory=a.signatory or {"kind": "profile"}, bid_document_id=a.bid_document_id,
        created_at=a.created_at, updated_at=a.updated_at,
    )


async def annexure_or_404(session: AsyncSession, company_id: uuid.UUID, annexure_id: uuid.UUID) -> Annexure:
    a = await session.get(Annexure, annexure_id)
    if a is None or a.company_id != company_id or a.removed_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "annexure not found")
    return a


@router.get("/annexures", response_model=list[AnnexureOut])
async def list_annexures(user: CurrentUser, session: SessionDep, tender_id: Annotated[uuid.UUID | None, Query()] = None) -> list[AnnexureOut]:
    query = select(Annexure).where(Annexure.company_id == user.company_id, Annexure.removed_at.is_(None))
    if tender_id is not None:
        query = query.where(Annexure.tender_id == tender_id)
    rows = (await session.scalars(query.order_by(Annexure.created_at.desc()))).all()
    return [annexure_out(a) for a in rows]


@router.post("/annexures", response_model=AnnexureOut, status_code=status.HTTP_201_CREATED)
async def upload_annexure(
    user: CurrentUser,
    session: SessionDep,
    store: StoreDep,
    file: Annotated[UploadFile, File()],
    tender_id: Annotated[uuid.UUID | None, Form()] = None,
) -> AnnexureOut:
    if tender_id is not None:
        await tender_or_404(session, user.company_id, tender_id)
    raw_name = file.filename or "annexure"
    if extension(clean_filename(raw_name)) == ".zip":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "upload annexures one at a time, not as a ZIP")
    data = await file.read(get_settings().max_upload_bytes + 1)
    try:
        result = await ingest_upload(session, store, user.company_id, raw_name, data, file.content_type)
    except UploadRejected as exc:
        raise HTTPException(exc.status, exc.message) from None
    except FileStoreError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "file storage is unavailable, try again shortly") from None
    (ingested,) = result.files
    a = Annexure(
        company_id=user.company_id, tender_id=tender_id, source="upload", stored_file_id=ingested.stored.id,
        title=posixpath.splitext(ingested.filename)[0] or ingested.filename, created_by=user.id,
    )
    session.add(a)
    await session.flush()
    await request_processing(session, a)
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="annexure.uploaded",
                       entity_type="annexure", entity_id=a.id, details={"filename": ingested.filename})
    await session.commit()
    await session.refresh(a)
    return annexure_out(a)


async def annexure_for_item(session: AsyncSession, item: ExtractedItem, user_id: uuid.UUID | None) -> tuple[Annexure, bool]:
    """The annexure for a form the tender reading found, created and queued if there is none yet."""
    existing = await session.scalar(
        select(Annexure).where(Annexure.extracted_item_id == item.id, Annexure.removed_at.is_(None))
    )
    if existing is not None:
        return existing, False
    a = Annexure(
        company_id=item.company_id, tender_id=item.tender_id, source="tender_reading", extracted_item_id=item.id,
        tender_file_id=item.tender_file_id, page_from=item.page, title=item.text.strip()[:500] or "Annexure",
        created_by=user_id,
    )
    session.add(a)
    await session.flush()
    await request_processing(session, a)
    return a, True


@router.post("/tenders/{tender_id}/annexures/from-item/{item_id}", response_model=AnnexureOut, status_code=status.HTTP_201_CREATED)
async def annexure_from_item(tender_id: uuid.UUID, item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnnexureOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    item = await session.get(ExtractedItem, item_id)
    if item is None or item.tender_id != tender.id or item.kind != "annexure" or item.removed_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "annexure not found in this tender")
    a, created = await annexure_for_item(session, item, user.id)
    if created:
        await log_activity(session, company_id=user.company_id, user_id=user.id, action="annexure.started",
                           entity_type="annexure", entity_id=a.id, details={"tender_id": str(tender.id)})
    await session.commit()
    await session.refresh(a)
    return annexure_out(a)


@router.get("/annexures/{annexure_id}", response_model=AnnexureOut)
async def get_annexure(annexure_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnnexureOut:
    return annexure_out(await annexure_or_404(session, user.company_id, annexure_id))


@router.delete("/annexures/{annexure_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_annexure(annexure_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    a = await annexure_or_404(session, user.company_id, annexure_id)
    a.removed_at = datetime.now(UTC)
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="annexure.removed",
                       entity_type="annexure", entity_id=a.id, details={})
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/annexures/{annexure_id}/rerun", response_model=AnnexureOut, status_code=status.HTTP_202_ACCEPTED)
async def rerun_annexure(annexure_id: uuid.UUID, body: RerunIn, user: CurrentUser, session: SessionDep) -> AnnexureOut:
    a = await annexure_or_404(session, user.company_id, annexure_id)
    await request_processing(session, a, body.from_step)
    await session.commit()
    await session.refresh(a)
    return annexure_out(a)


@router.post("/jobs/annexure-checks", dependencies=[Depends(require_header_token("X-Cron-Token", "cron_token"))])
async def cron_annexure_checks(session: SessionDep) -> dict:
    """The checker on a timer: finds annexures whose step is stuck or never started and restarts each once."""
    load_step_modules()
    return await check_unfinished(session)
