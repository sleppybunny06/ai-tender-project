import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.models import Tender, WatchItem
from sources.base import WatchSpec

router = APIRouter(prefix="/watchlist", tags=["watchlist"])

NIC_PORTALS = ("cppp", "jharkhand")
RECHECK_STATUSES = ("shortlisted", "documents_received", "analysed")


class WatchItemIn(BaseModel):
    kind: Literal["keyword", "gem_category", "nic_org"]
    portal: str | None = None
    value: str = Field(max_length=300)

    @field_validator("value")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("value must not be empty")
        return v

    @model_validator(mode="after")
    def _portal_rules(self) -> "WatchItemIn":
        if self.kind == "nic_org":
            if self.portal not in NIC_PORTALS:
                raise ValueError(f"nic_org needs portal in {NIC_PORTALS}")
        else:
            self.portal = None
        return self


class WatchItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    portal: str | None
    value: str
    created_at: datetime


async def load_watchlist(session: AsyncSession, company_id: uuid.UUID) -> WatchSpec:
    rows = (await session.execute(select(WatchItem).where(WatchItem.company_id == company_id).order_by(WatchItem.created_at))).scalars()
    spec = WatchSpec()
    for item in rows:
        if item.kind == "keyword":
            spec.keywords.append(item.value)
        elif item.kind == "gem_category":
            spec.gem_categories.append(item.value)
        elif item.kind == "nic_org" and item.portal:
            spec.nic_orgs.setdefault(item.portal, []).append(item.value)
    # Open tenders the team is working on are re-read every crawl (corrigenda, date extensions).
    in_progress = await session.execute(
        select(Tender.portal, Tender.portal_ref)
        .where(
            Tender.company_id == company_id,
            Tender.status.in_(RECHECK_STATUSES),
            Tender.portal != "manual",
            or_(Tender.closing_at.is_(None), Tender.closing_at > datetime.now(UTC)),
        )
        .order_by(Tender.portal, Tender.portal_ref)
    )
    for portal, ref in in_progress.all():
        spec.recheck.setdefault(portal, []).append(ref)
    # Organisations seen before, so a keyword search keeps reading them (the portals' own list needs a captcha).
    top_org = func.trim(func.split_part(Tender.organisation_chain, "||", 1))
    orgs = await session.execute(
        select(Tender.portal, top_org)
        .where(Tender.company_id == company_id, Tender.portal.in_(NIC_PORTALS), Tender.organisation_chain.is_not(None))
        .group_by(Tender.portal, top_org)
        .order_by(Tender.portal, top_org)
    )
    for portal, org in orgs.all():
        if org:
            spec.nic_known_orgs.setdefault(portal, []).append(org)
    return spec


@router.get("", response_model=list[WatchItemOut])
async def list_items(user: CurrentUser, session: SessionDep) -> list[WatchItem]:
    rows = await session.execute(
        select(WatchItem).where(WatchItem.company_id == user.company_id).order_by(WatchItem.kind, WatchItem.value)
    )
    return list(rows.scalars())


@router.post("", response_model=WatchItemOut, status_code=status.HTTP_201_CREATED)
async def add_item(body: WatchItemIn, user: CurrentUser, session: SessionDep) -> WatchItem:
    item = WatchItem(company_id=user.company_id, kind=body.kind, portal=body.portal, value=body.value)
    try:
        async with session.begin_nested():
            session.add(item)
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "already on the watch list") from None
    await log_activity(
        session,
        company_id=user.company_id,
        user_id=user.id,
        action="watchlist.added",
        entity_type="watch_item",
        entity_id=item.id,
        details=body.model_dump(),
    )
    await session.commit()
    return item


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    item = await session.get(WatchItem, item_id)
    if item is None or item.company_id != user.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "watch item not found")
    details = {"kind": item.kind, "portal": item.portal, "value": item.value}
    await session.delete(item)
    await log_activity(
        session,
        company_id=user.company_id,
        user_id=user.id,
        action="watchlist.removed",
        entity_type="watch_item",
        entity_id=item_id,
        details=details,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
