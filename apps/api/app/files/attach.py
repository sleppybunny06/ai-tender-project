"""Attaching uploaded files to a tender: shared by the web upload and the Chrome extension."""

import uuid

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.config import get_settings
from app.files.schemas import RejectedFile, TenderFileKind, TenderFileOut, UploadOut
from app.files.service import UploadRejected, clean_filename, ingest_upload
from app.files.store import FileStore, FileStoreError
from app.models import StoredFile, Tender, TenderFile, User
from app.reading.pipeline import request_reading
from app.tenders import service as tenders

STATUSES_BEFORE_DOCUMENTS = ("new", "shortlisted")
AUTO_READ_DELAY_SECONDS = 20


async def file_rows(session: AsyncSession, company_id: uuid.UUID, *where) -> list[TenderFileOut]:
    rows = await session.execute(
        select(TenderFile, StoredFile, User.name)
        .join(StoredFile, StoredFile.id == TenderFile.stored_file_id)
        .outerjoin(User, User.id == TenderFile.uploaded_by)
        .where(TenderFile.company_id == company_id, TenderFile.removed_at.is_(None), *where)
        .order_by(TenderFile.created_at, TenderFile.filename)
    )
    return [
        TenderFileOut(
            id=tf.id, stored_file_id=sf.id, filename=tf.filename, kind=tf.kind, size=sf.size,
            content_type=sf.content_type, uploaded_by_name=name, created_at=tf.created_at,
        )
        for tf, sf, name in rows.all()
    ]


async def attach_uploads(
    session: AsyncSession,
    store: FileStore,
    user: User | None,
    tender: Tender,
    uploads: list[UploadFile],
    kind: TenderFileKind,
    via: str | None = None,
) -> UploadOut:
    """Store each upload (checks, ZIP unpacking, dedupe) and attach it to the tender once.

    Commits when anything was attached. `via` (e.g. "extension") is recorded in the activity log. `user` is
    None for the local runner, which fetches documents on nobody's behalf.
    """
    company_id = tender.company_id
    user_id = user.id if user is not None else None
    cap = get_settings().max_upload_bytes
    attached_ids: list[uuid.UUID] = []
    renamed: list[dict[str, str]] = []
    rejected: list[RejectedFile] = []
    skipped: list[str] = []

    for upload in uploads:
        raw_name = upload.filename or "file"
        data = await upload.read(cap + 1)  # one byte over the cap is enough to know it is too big
        try:
            result = await ingest_upload(session, store, company_id, raw_name, data, upload.content_type)
        except UploadRejected as exc:
            rejected.append(RejectedFile(filename=clean_filename(raw_name), status=exc.status, message=exc.message))
            continue
        except FileStoreError:
            rejected.append(
                RejectedFile(filename=clean_filename(raw_name), status=502, message="file storage is unavailable, try again shortly")
            )
            continue
        skipped.extend(result.skipped)
        for ingested in result.files:
            existing = await session.scalar(
                select(TenderFile).where(
                    TenderFile.tender_id == tender.id,
                    TenderFile.stored_file_id == ingested.stored.id,
                    TenderFile.removed_at.is_(None),
                )
            )
            if existing is None:
                existing = TenderFile(
                    company_id=company_id, tender_id=tender.id, stored_file_id=ingested.stored.id,
                    filename=ingested.filename, kind=kind, uploaded_by=user_id,
                )
                session.add(existing)
                await session.flush()
            elif existing.filename != ingested.filename or existing.kind != kind:
                # Same bytes uploaded again under another name or kind (e.g. renamed to match the
                # portal's list): the one attachment takes what the user just asked for.
                renamed.append({"from": existing.filename, "to": ingested.filename, "kind": kind})
                existing.filename = ingested.filename
                existing.kind = kind
                await session.flush()
            if existing.id not in attached_ids:
                attached_ids.append(existing.id)

    if attached_ids:
        filenames = [
            f for (f,) in (await session.execute(select(TenderFile.filename).where(TenderFile.id.in_(attached_ids)))).all()
        ]
        details: dict = {"filenames": filenames, "kind": kind}
        if renamed:
            details["renamed"] = renamed
        if via is not None:
            details["via"] = via
        await log_activity(
            session, company_id=company_id, user_id=user_id, action="tender.files_uploaded",
            entity_type="tender", entity_id=tender.id, details=details,
        )
        if kind == "tender_document":
            tender.documents_changed = False
            if tender.status in STATUSES_BEFORE_DOCUMENTS:
                previous = await tenders.change_status(session, tender, "documents_received")
                await log_activity(
                    session, company_id=company_id, user_id=user_id, action="tender.status_changed",
                    entity_type="tender", entity_id=tender.id, details={"from": previous, "to": "documents_received"},
                )
        await session.commit()
        await session.refresh(tender)  # updated_at is server-set; reload it rather than leave it expired
        if kind == "tender_document":
            # Read as soon as a tender document arrives, without waiting for the rest of the portal's list.
            # The short delay lets a batch (one request per file) join the same waiting reading; a document
            # added after a reading has run starts a fresh one that includes it.
            await request_reading(session, tender, user_id, "auto", delay_seconds=AUTO_READ_DELAY_SECONDS)
            await session.commit()

    by_id = {f.id: f for f in await file_rows(session, company_id, TenderFile.id.in_(attached_ids))} if attached_ids else {}
    return UploadOut(attached=[by_id[i] for i in attached_ids], rejected=rejected, skipped=skipped)
