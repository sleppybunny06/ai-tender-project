"""The tender a user is collecting portal documents for, used by the Chrome extension.

"Get documents" in the web app makes a tender active for 30 minutes. The extension then sends each
finished portal download to it.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.active_tender.schemas import ActiveTenderIn, ActiveTenderOut
from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.config import get_settings
from app.files.attach import attach_uploads
from app.files.schemas import UploadOut
from app.files.store import FileStore, get_file_store
from app.models import Tender, User
from app.tenders import service as tenders

router = APIRouter(tags=["active tender"])
StoreDep = Annotated[FileStore, Depends(get_file_store)]
COLLECTABLE_STATUSES = ("shortlisted", "documents_received", "analysed")
SHORTLIST_FIRST = "Shortlist this tender before collecting its documents"
NO_ACTIVE = "No tender is collecting documents. Click Get documents in the app first."
CHANGED = "The tender collecting documents has changed. Nothing was saved."


def new_expiry() -> datetime:
    return datetime.now(UTC) + timedelta(minutes=get_settings().active_tender_minutes)


async def current_active_tender(session: AsyncSession, user: User) -> Tender | None:
    """The user's active tender, or None when unset, expired, or not in the user's company."""
    if user.active_tender_id is None or user.active_tender_expires_at is None:
        return None
    if user.active_tender_expires_at <= datetime.now(UTC):
        return None
    return await tenders.get_tender(session, user.company_id, user.active_tender_id)


def to_out(tender: Tender, user: User) -> ActiveTenderOut:
    return ActiveTenderOut(
        tender_id=tender.id,
        title=tender.title,
        portal=tender.portal,
        portal_ref=tender.portal_ref,
        reference_no=tender.reference_no,
        portal_url=tender.portal_url,
        expected_documents=tender.expected_documents or [],
        expires_at=user.active_tender_expires_at,
    )


@router.put("/active-tender", response_model=ActiveTenderOut)
async def set_active_tender(body: ActiveTenderIn, user: CurrentUser, session: SessionDep) -> ActiveTenderOut:
    tender = await tenders.get_tender(session, user.company_id, body.tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    if tender.status not in COLLECTABLE_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, SHORTLIST_FIRST)
    user.active_tender_id = tender.id
    user.active_tender_expires_at = new_expiry()
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.collect_started",
        entity_type="tender", entity_id=tender.id,
    )
    await session.commit()
    return to_out(tender, user)


@router.get("/active-tender", response_model=ActiveTenderOut | None)
async def get_active_tender(user: CurrentUser, session: SessionDep) -> ActiveTenderOut | None:
    tender = await current_active_tender(session, user)
    return to_out(tender, user) if tender is not None else None


@router.delete("/active-tender", status_code=status.HTTP_204_NO_CONTENT)
async def clear_active_tender(user: CurrentUser, session: SessionDep) -> Response:
    previous: uuid.UUID | None = user.active_tender_id
    user.active_tender_id = None
    user.active_tender_expires_at = None
    if previous is not None:
        await log_activity(
            session, company_id=user.company_id, user_id=user.id, action="tender.collect_stopped",
            entity_type="tender", entity_id=previous,
        )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/active-tender/files", response_model=UploadOut)
async def upload_to_active_tender(
    user: CurrentUser,
    session: SessionDep,
    store: StoreDep,
    file: Annotated[UploadFile, File()],
    tender_id: Annotated[uuid.UUID, Form()],
) -> UploadOut:
    """One finished portal download from the extension. `tender_id` is the tender the extension
    saw as active; if that changed meanwhile, nothing is stored rather than filed under the wrong tender."""
    tender = await current_active_tender(session, user)
    if tender is None:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_ACTIVE)
    if tender.id != tender_id:
        raise HTTPException(status.HTTP_409_CONFLICT, CHANGED)
    result = await attach_uploads(session, store, user, tender, [file], "tender_document", via="extension")
    if result.attached:
        user.active_tender_expires_at = new_expiry()  # a long captcha session should not time out halfway
        await session.commit()
    return result
