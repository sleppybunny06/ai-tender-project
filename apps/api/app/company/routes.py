"""The company profile: the details annexures are filled from."""

import uuid

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.auth.deps import CurrentUser, SessionDep
from app.company.schemas import CompanyProfileIn, CompanyProfileOut
from app.models import CompanyProfile

router = APIRouter(tags=["company"])


async def _get_or_create(session: AsyncSession, company_id: uuid.UUID) -> tuple[CompanyProfile, bool]:
    where = CompanyProfile.company_id == company_id
    profile = await session.scalar(select(CompanyProfile).where(where))
    if profile is not None:
        return profile, False
    await session.execute(
        pg_insert(CompanyProfile)
        .values(id=uuid.uuid4(), company_id=company_id, turnover=[], extras={})
        .on_conflict_do_nothing(index_elements=["company_id"])
    )
    return (await session.execute(select(CompanyProfile).where(where))).scalar_one(), True


@router.get("/company/profile", response_model=CompanyProfileOut)
async def get_profile(user: CurrentUser, session: SessionDep) -> CompanyProfile:
    profile, created = await _get_or_create(session, user.company_id)
    if created:
        await session.commit()
        await session.refresh(profile)
    return profile


@router.put("/company/profile", response_model=CompanyProfileOut)
async def put_profile(body: CompanyProfileIn, user: CurrentUser, session: SessionDep) -> CompanyProfile:
    profile, _ = await _get_or_create(session, user.company_id)
    new_values = body.model_dump(mode="json")  # turnover amounts become strings, exactly as stored
    for kept in ("directors", "experience"):  # lists left out of the request stay as they are
        if kept not in body.model_fields_set:
            new_values.pop(kept)
    changed = sorted(field for field, value in new_values.items() if getattr(profile, field) != value)
    for field in changed:
        setattr(profile, field, new_values[field])
    if changed:
        # Field names only: the profile holds PAN, bank account and similar values that must not
        # be copied into the activity log.
        await log_activity(
            session, company_id=user.company_id, user_id=user.id, action="company.profile_updated",
            entity_type="company_profile", entity_id=profile.id, details={"fields": changed},
        )
    await session.commit()
    await session.refresh(profile)
    return profile


@router.get("/company/profile/suggestions")
async def get_suggestions(user: CurrentUser, session: SessionDep) -> list[dict]:
    """Details found in the company's documents that the profile lacks or holds differently."""
    from app.library.reading import profile_suggestions

    return await profile_suggestions(session, user.company_id)


class AcceptSuggestion(BaseModel):
    field: str
    library_document_id: uuid.UUID


@router.post("/company/profile/suggestions/accept", response_model=CompanyProfileOut)
async def accept_suggestion(body: AcceptSuggestion, user: CurrentUser, session: SessionDep) -> CompanyProfile:
    """Use a document's value for one profile field (replacing what the profile holds)."""
    from datetime import UTC, datetime

    from app.library.reading import profile_suggestions

    match = next(
        (s for s in await profile_suggestions(session, user.company_id)
         if s["field"] == body.field and s["library_document_id"] == str(body.library_document_id)),
        None,
    )
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such suggestion")
    profile, _ = await _get_or_create(session, user.company_id)
    if body.field.startswith("turnover:"):
        year = body.field.split(":", 1)[1]
        rows = [r for r in (profile.turnover or []) if r.get("year") != year]
        rows.append({"year": year, "amount_inr": match["value"]})
        profile.turnover = sorted(rows, key=lambda r: r["year"], reverse=True)[:10]
    else:
        setattr(profile, body.field, match["value"])
    profile.filled_from = {
        **(profile.filled_from or {}),
        body.field: {"library_document_id": match["library_document_id"], "title": match["title"], "doc_type": match["doc_type"],
                     "page": match["page"], "quote": match["quote"], "via": match["via"], "at": datetime.now(UTC).isoformat()},
    }
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="company.profile_updated",
        entity_type="company_profile", entity_id=profile.id, details={"fields": [body.field], "from_document": True},
    )
    await session.commit()
    await session.refresh(profile)
    return profile


# --- directors and past works found in Library documents -------------------------------------


async def _list_suggestion_or_404(session: AsyncSession, company_id: uuid.UUID, suggestion_id: uuid.UUID):
    from app.models import ProfileListSuggestion

    row = await session.get(ProfileListSuggestion, suggestion_id)
    if row is None or row.company_id != company_id or row.status != "pending":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such suggestion")
    return row


@router.get("/company/list-suggestions")
async def list_suggestions(user: CurrentUser, session: SessionDep) -> list[dict]:
    """Directors and past works read from the company's documents, waiting for a person to accept or dismiss them."""
    from app.models import ProfileListSuggestion

    rows = (
        await session.scalars(
            select(ProfileListSuggestion)
            .where(ProfileListSuggestion.company_id == user.company_id, ProfileListSuggestion.status == "pending")
            .order_by(ProfileListSuggestion.kind, ProfileListSuggestion.created_at)
        )
    ).all()
    return [{"id": str(r.id), "kind": r.kind, "data": r.data, "sources": r.sources} for r in rows]


@router.post("/company/list-suggestions/{suggestion_id}/accept", response_model=CompanyProfileOut)
async def accept_list_suggestion(suggestion_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> CompanyProfile:
    from app.company.schemas import MAX_DIRECTORS, MAX_EXPERIENCE
    from app.library.lists import profile_entry

    row = await _list_suggestion_or_404(session, user.company_id, suggestion_id)
    profile, _ = await _get_or_create(session, user.company_id)
    entry = profile_entry(row)
    if row.kind == "director":
        if len(profile.directors or []) >= MAX_DIRECTORS:
            raise HTTPException(status.HTTP_409_CONFLICT, f"at most {MAX_DIRECTORS} directors")
        profile.directors = [*(profile.directors or []), entry]
    else:
        if len(profile.experience or []) >= MAX_EXPERIENCE:
            raise HTTPException(status.HTTP_409_CONFLICT, f"at most {MAX_EXPERIENCE} past works")
        profile.experience = [*(profile.experience or []), entry]
    row.status = "accepted"
    await log_activity(
        session, company_id=user.company_id, user_id=user.id, action="company.list_suggestion_accepted",
        entity_type="company_profile", entity_id=profile.id, details={"kind": row.kind},
    )
    await session.commit()
    await session.refresh(profile)
    return profile


@router.post("/company/list-suggestions/{suggestion_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_list_suggestion(suggestion_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> None:
    row = await _list_suggestion_or_404(session, user.company_id, suggestion_id)
    row.status = "dismissed"
    await session.commit()
