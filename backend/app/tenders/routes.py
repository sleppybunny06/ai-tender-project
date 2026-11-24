import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep, require_header_token
from app.models import Company, CrawlRun, Tender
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
    wrong = [r.portal_ref for r in body.records if r.portal != body.source]
    if wrong:
        raise HTTPException(422, f"records not from {body.source}: {wrong[:5]}")
    company_id = await _company_id(session)
    result = await service.upsert_tenders(session, company_id, body.records)
    session.add(
        CrawlRun(
            company_id=company_id,
            source=body.source,
            mode="runner",
            finished_at=datetime.now(UTC),
            status="failed" if body.error else "succeeded",
            error=body.error,
            found=len(body.records),
            created=result.created,
            updated=result.updated,
            warnings=body.warnings,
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
