import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import or_, select

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep, require_header_token
from app.files.attach import attach_uploads
from app.files.schemas import UploadOut
from app.files.store import FileStore, get_file_store
from app.models import Company, CrawlRun, Tender, TenderFile
from app.tenders import service
from app.tenders.schemas import (
    CrawlSource,
    IngestIn,
    ManualTenderIn,
    StatusChange,
    TenderFilters,
    TenderOut,
    TenderPage,
    UpsertResult,
    validate_records,
)
from app.watchlist.routes import load_watchlist

router = APIRouter(tags=["tenders"])
runner_auth = Depends(require_header_token("X-Runner-Token", "runner_token"))


@router.get("/tenders", response_model=TenderPage)
async def list_tenders(user: CurrentUser, session: SessionDep, filters: Annotated[TenderFilters, Query()]) -> TenderPage:
    return await service.list_tenders(session, user.company_id, filters)


@router.get("/tenders/{tender_id}", response_model=TenderOut)
async def get_tender(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    tender = await service.get_tender(session, user.company_id, tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    return tender


@router.post("/tenders", response_model=TenderOut, status_code=status.HTTP_201_CREATED)
async def create_tender(body: ManualTenderIn, user: CurrentUser, session: SessionDep):
    tender = await service.create_manual_tender(session, user.company_id, body)
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="tender.created", entity_type="tender", entity_id=tender.id
    )
    await session.commit()
    await session.refresh(tender)
    return tender


@router.patch("/tenders/{tender_id}/status", response_model=TenderOut)
async def change_status(tender_id: uuid.UUID, body: StatusChange, user: CurrentUser, session: SessionDep):
    tender = await service.get_tender(session, user.company_id, tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    previous = await service.change_status(session, tender, body.status)
    await log_activity(
        session,
        company_id=user.company_id,
        user_id=user.id,
        action="tender.status_changed",
        entity_type="tender",
        entity_id=tender.id,
        details={"from": previous, "to": body.status},
    )
    await session.commit()
    await session.refresh(tender)
    return tender


async def _company_id(session) -> uuid.UUID:
    company = (await session.execute(select(Company).order_by(Company.created_at))).scalars().first()
    if company is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "no company configured")
    return company.id


@router.post("/ingest/tenders", response_model=UpsertResult, dependencies=[runner_auth])
async def ingest(body: IngestIn, session: SessionDep) -> UpsertResult:
    records, skipped = validate_records(body.records, portal=body.source)
    company_id = await _company_id(session)
    result = await service.upsert_tenders(session, company_id, records)
    session.add(
        CrawlRun(
            company_id=company_id,
            source=body.source,
            mode="runner",
            finished_at=datetime.now(UTC),
            status="failed" if body.error else "succeeded",
            error=body.error,
            found=len(records),
            created=result.created,
            updated=result.updated,
            warnings=body.warnings + skipped,
        )
    )
    await session.commit()
    return result


@router.get("/ingest/known-refs", dependencies=[runner_auth])
async def known_refs(portal: CrawlSource, session: SessionDep) -> dict[str, datetime | None]:
    company_id = await _company_id(session)
    rows = await session.execute(
        select(Tender.portal_ref, Tender.closing_at).where(Tender.company_id == company_id, Tender.portal == portal)
    )
    return {ref: closing for ref, closing in rows.all()}


@router.get("/ingest/watchlist", dependencies=[runner_auth])
async def ingest_watchlist(session: SessionDep) -> dict:
    return asdict(await load_watchlist(session, await _company_id(session)))


# --- Documents the local runner fetches -------------------------------------------------------------
# GeM serves each bid's document as a plain download, but refuses connections from outside India, so the
# runner on the office PC fetches it. Only shortlisted tenders: a crawl finds hundreds of bids, and every
# attached document takes storage and starts a reading. CPPP and Jharkhand put documents behind a captcha,
# which the app never gets past, so those stay with the person and the Chrome extension.
WANTED_DOCUMENTS_LIMIT = 50


@router.get("/ingest/wanted-documents", dependencies=[runner_auth])
async def wanted_documents(session: SessionDep) -> list[dict]:
    company_id = await _company_id(session)
    has_document = (
        select(TenderFile.id)
        .where(
            TenderFile.tender_id == Tender.id,
            TenderFile.kind == "tender_document",
            TenderFile.removed_at.is_(None),
        )
        .exists()
    )
    rows = await session.execute(
        select(Tender.id, Tender.portal_ref, Tender.portal_url)
        .where(
            Tender.company_id == company_id,
            Tender.portal == "gem",
            Tender.status == "shortlisted",
            Tender.portal_url.is_not(None),
            or_(Tender.closing_at.is_(None), Tender.closing_at > datetime.now(UTC)),
            ~has_document,
        )
        .order_by(Tender.closing_at.asc().nulls_last(), Tender.created_at)
        .limit(WANTED_DOCUMENTS_LIMIT)
    )
    return [{"tender_id": str(i), "portal_ref": ref, "url": url} for i, ref, url in rows.all()]


@router.post("/ingest/tenders/{tender_id}/documents", response_model=UploadOut, dependencies=[runner_auth])
async def runner_documents(
    tender_id: uuid.UUID,
    session: SessionDep,
    store: Annotated[FileStore, Depends(get_file_store)],
    files: Annotated[list[UploadFile], File()],
) -> UploadOut:
    tender = await service.get_tender(session, await _company_id(session), tender_id)
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tender not found")
    return await attach_uploads(session, store, None, tender, files, "tender_document", via="runner")
