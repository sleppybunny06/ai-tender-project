"""Tender attachments, signed download links and the storage meter."""

import re
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.files.attach import attach_uploads, file_rows
from app.files.schemas import (
    ExpectedDocument,
    SignedUrlOut,
    StorageUsageOut,
    TenderFileKind,
    TenderFileOut,
    TenderFilesOut,
    UploadOut,
)
from app.files.service import storage_usage
from app.files.store import FileStore, FileStoreError, get_file_store
from app.models import LibraryDocument, StoredFile, Tender, TenderFile
from app.tenders import service as tenders

router = APIRouter(tags=["files"])
StoreDep = Annotated[FileStore, Depends(get_file_store)]
URL_EXPIRES_IN = 300


def normalise_name(name: str) -> str:
    return " ".join(name.lower().split())


# A browser saving a second file of the same name adds " (1)" (Chrome, Edge) or "(1)" (Firefox)
# before the extension. Every NIC tender lists Tendernotice_1.pdf, so this is the common case.
_BROWSER_COPY = re.compile(r"\s*\(\d{1,3}\)(\.[^.]*)?$")


def _without_browser_copy(name: str) -> str:
    return _BROWSER_COPY.sub(lambda m: m.group(1) or "", name)


def _find_match(files: list[TenderFileOut], expected_name: str) -> TenderFileOut | None:
    """An exact (case/space-insensitive) match wins; otherwise a browser-renamed copy."""
    wanted = normalise_name(expected_name)
    exact = next((f for f in files if normalise_name(f.filename) == wanted), None)
    return exact or next((f for f in files if _without_browser_copy(normalise_name(f.filename)) == wanted), None)


async def _tender_or_404(session: AsyncSession, company_id: uuid.UUID, tender_id: uuid.UUID) -> Tender:
    tender = await tenders.get_tender(session, company_id, tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    return tender


@router.post("/tenders/{tender_id}/files", response_model=UploadOut)
async def upload_files(
    tender_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    store: StoreDep,
    files: Annotated[list[UploadFile], File()],
    kind: Annotated[TenderFileKind, Form()] = "tender_document",
) -> UploadOut:
    tender = await _tender_or_404(session, user.company_id, tender_id)
    return await attach_uploads(session, store, user, tender, files, kind)


@router.get("/tenders/{tender_id}/files", response_model=TenderFilesOut)
async def list_files(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> TenderFilesOut:
    tender = await _tender_or_404(session, user.company_id, tender_id)
    files = await file_rows(session, user.company_id, TenderFile.tender_id == tender.id)
    documents = [f for f in files if f.kind == "tender_document"]

    expected: list[ExpectedDocument] = []
    matched: set[uuid.UUID] = set()
    for name in tender.expected_documents or []:
        hit = _find_match(documents, name)
        if hit is not None:
            matched.add(hit.id)
        expected.append(ExpectedDocument(name=name, received=hit is not None, file_id=hit.id if hit else None))
    unexpected = [f.id for f in documents if f.id not in matched] if tender.expected_documents else []
    return TenderFilesOut(files=files, expected=expected, unexpected=unexpected)


@router.delete("/tenders/{tender_id}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_file(tender_id: uuid.UUID, file_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    tender = await _tender_or_404(session, user.company_id, tender_id)
    row = await session.scalar(
        select(TenderFile).where(
            TenderFile.id == file_id, TenderFile.tender_id == tender.id,
            TenderFile.company_id == user.company_id, TenderFile.removed_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    row.removed_at = datetime.now(UTC)  # the blob and the row stay: records are never deleted
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.file_removed",
        entity_type="tender", entity_id=tender.id, details={"filename": row.filename, "file_id": str(row.id)},
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/files/{stored_file_id}/url", response_model=SignedUrlOut)
async def file_url(stored_file_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> SignedUrlOut:
    stored = await session.get(StoredFile, stored_file_id)
    not_found = HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    if stored is None or stored.company_id != user.company_id:
        raise not_found
    filename = await session.scalar(
        select(TenderFile.filename)
        .where(TenderFile.stored_file_id == stored.id, TenderFile.removed_at.is_(None))
        .order_by(TenderFile.created_at.desc())
        .limit(1)
    ) or await session.scalar(
        select(LibraryDocument.filename)
        .where(LibraryDocument.stored_file_id == stored.id, LibraryDocument.removed_at.is_(None))
        .order_by(LibraryDocument.created_at.desc())
        .limit(1)
    )
    if filename is None:
        raise not_found
    try:
        url = await store.signed_url(stored.storage_key, filename, URL_EXPIRES_IN)
    except FileStoreError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "file storage is unavailable, try again shortly") from None
    return SignedUrlOut(url=url, expires_in=URL_EXPIRES_IN)


@router.get("/storage/usage", response_model=StorageUsageOut)
async def get_storage_usage(user: CurrentUser, session: SessionDep) -> StorageUsageOut:
    return StorageUsageOut(**asdict(await storage_usage(session, user.company_id)))
