"""The company's reusable documents: GST certificate, PAN, turnover certificates and so on."""

import posixpath
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.config import get_settings
from app.files.routes import StoreDep
from app.files.service import UploadRejected, clean_filename, extension, ingest_upload
from app.files.store import FileStoreError
from app.library.reading import request_library_reading
from app.library.schemas import LibraryDocumentOut, LibraryPatch, clean_doc_type
from app.models import LibraryDocument, StoredFile
from app.tenders.schemas import IST

router = APIRouter(tags=["library"])

STARTER_DOC_TYPES = [
    "GST certificate",
    "PAN card",
    "Incorporation certificate",
    "MSME/Udyam certificate",
    "ISO certificate",
    "Audited balance sheet",
    "CA turnover certificate",
    "Experience certificate",
    "Work order",
    "Power of attorney",
    "EPF registration",
    "ESI registration",
    "Labour licence",
    "No-blacklisting declaration",
    "Letterhead",
    "Signature",
    "Company seal",
    "Company profile",
    "Director details",
    "Other",
]
EXPIRES_SOON_DAYS = 30
YEAR_MAX = 20


def _today() -> date:
    return datetime.now(IST).date()


def _out(doc: LibraryDocument, stored: StoredFile) -> LibraryDocumentOut:
    today = _today()
    expired = doc.valid_until is not None and doc.valid_until < today
    soon = not expired and doc.valid_until is not None and doc.valid_until <= today + timedelta(days=EXPIRES_SOON_DAYS)
    return LibraryDocumentOut(
        id=doc.id, doc_type=doc.doc_type, title=doc.title, filename=doc.filename, stored_file_id=stored.id,
        size=stored.size, valid_from=doc.valid_from, valid_until=doc.valid_until, year=doc.year, notes=doc.notes,
        expired=expired, expires_soon=soon, created_at=doc.created_at,
        read_status=doc.read_status, read_message=doc.read_message, facts=list((doc.facts or {}).get("items", [])),
    )


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def _form_date(value: str | None, field: str) -> date | None:
    if value is None or not value.strip():
        return None  # browsers send empty date inputs as ""
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _unprocessable(f"{field}: use the format YYYY-MM-DD") from None


def _check_dates(valid_from: date | None, valid_until: date | None) -> None:
    if valid_from and valid_until and valid_until < valid_from:
        raise _unprocessable("valid until cannot be before valid from")


async def _get_doc(session: AsyncSession, company_id: uuid.UUID, doc_id: uuid.UUID) -> tuple[LibraryDocument, StoredFile]:
    row = (
        await session.execute(
            select(LibraryDocument, StoredFile)
            .join(StoredFile, StoredFile.id == LibraryDocument.stored_file_id)
            .where(LibraryDocument.id == doc_id, LibraryDocument.company_id == company_id, LibraryDocument.removed_at.is_(None))
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    return row[0], row[1]


@router.get("/library/types", response_model=list[str])
async def library_types(user: CurrentUser, session: SessionDep) -> list[str]:
    used = (
        await session.execute(
            select(LibraryDocument.doc_type)
            .where(LibraryDocument.company_id == user.company_id, LibraryDocument.removed_at.is_(None))
            .distinct()
        )
    ).scalars().all()
    custom = sorted({t for t in used if t not in STARTER_DOC_TYPES}, key=str.lower)
    return STARTER_DOC_TYPES + custom


@router.get("/library", response_model=list[LibraryDocumentOut])
async def list_library(user: CurrentUser, session: SessionDep, doc_type: Annotated[str | None, Query()] = None) -> list[LibraryDocumentOut]:
    query = (
        select(LibraryDocument, StoredFile)
        .join(StoredFile, StoredFile.id == LibraryDocument.stored_file_id)
        .where(LibraryDocument.company_id == user.company_id, LibraryDocument.removed_at.is_(None))
        .order_by(LibraryDocument.created_at.desc(), LibraryDocument.id)
    )
    if doc_type:
        query = query.where(LibraryDocument.doc_type == doc_type.strip())
    return [_out(doc, stored) for doc, stored in (await session.execute(query)).all()]


@router.post("/library", response_model=LibraryDocumentOut, status_code=status.HTTP_201_CREATED)
async def add_library_document(
    user: CurrentUser,
    session: SessionDep,
    store: StoreDep,
    file: Annotated[UploadFile, File()],
    doc_type: Annotated[str, Form()],
    title: Annotated[str | None, Form()] = None,
    valid_from: Annotated[str | None, Form()] = None,
    valid_until: Annotated[str | None, Form()] = None,
    year: Annotated[str | None, Form()] = None,
    notes: Annotated[str | None, Form()] = None,
) -> LibraryDocumentOut:
    try:
        # "auto": stored as "Other" until reading the document recognises its type.
        doc_type = "Other" if doc_type.strip().lower() == "auto" else clean_doc_type(doc_type)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from None
    start, end = _form_date(valid_from, "valid from"), _form_date(valid_until, "valid until")
    _check_dates(start, end)
    year = (year or "").strip() or None
    if year and len(year) > YEAR_MAX:
        raise _unprocessable(f"year must be at most {YEAR_MAX} characters")

    raw_name = file.filename or "file"
    if extension(clean_filename(raw_name)) == ".zip":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "upload library documents one at a time, not as a ZIP")
    data = await file.read(get_settings().max_upload_bytes + 1)
    try:
        result = await ingest_upload(session, store, user.company_id, raw_name, data, file.content_type)
    except UploadRejected as exc:
        raise HTTPException(exc.status, exc.message) from None
    except FileStoreError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "file storage is unavailable, try again shortly") from None

    (ingested,) = result.files
    doc = LibraryDocument(
        company_id=user.company_id, doc_type=doc_type,
        title=(title or "").strip() or posixpath.splitext(ingested.filename)[0] or ingested.filename,
        stored_file_id=ingested.stored.id, filename=ingested.filename, valid_from=start, valid_until=end,
        year=year, notes=(notes or "").strip() or None, uploaded_by=user.id,
    )
    session.add(doc)
    await session.flush()
    await request_library_reading(session, doc)  # fills the profile from the document in the background
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="library.added",
        entity_type="library_document", entity_id=doc.id, details={"doc_type": doc_type, "filename": doc.filename},
    )
    await session.commit()
    await session.refresh(doc)
    return _out(doc, ingested.stored)


@router.patch("/library/{doc_id}", response_model=LibraryDocumentOut)
async def update_library_document(doc_id: uuid.UUID, body: LibraryPatch, user: CurrentUser, session: SessionDep) -> LibraryDocumentOut:
    doc, stored = await _get_doc(session, user.company_id, doc_id)
    changes = body.model_dump(exclude_unset=True)
    if "notes" in changes:
        changes["notes"] = (changes["notes"] or "").strip() or None
    if "year" in changes:
        changes["year"] = (changes["year"] or "").strip() or None
    _check_dates(changes.get("valid_from", doc.valid_from), changes.get("valid_until", doc.valid_until))
    for field, value in changes.items():
        setattr(doc, field, value)
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="library.updated",
        entity_type="library_document", entity_id=doc.id, details={"fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(doc)
    return _out(doc, stored)


@router.delete("/library/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_library_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    doc, _ = await _get_doc(session, user.company_id, doc_id)
    doc.removed_at = datetime.now(UTC)  # soft: the record and the blob are kept
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="library.removed",
        entity_type="library_document", entity_id=doc.id, details={"doc_type": doc.doc_type, "filename": doc.filename},
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/library/{doc_id}/read", response_model=LibraryDocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def read_library_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> LibraryDocumentOut:
    """Read the document again (after AI is switched on, or when the first reading failed)."""
    doc, stored = await _get_doc(session, user.company_id, doc_id)
    if doc.read_status not in ("queued", "reading"):
        await request_library_reading(session, doc)
        await session.commit()
        await session.refresh(doc)
    return _out(doc, stored)
