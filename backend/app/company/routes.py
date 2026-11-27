"""The company profile: the details annexures are filled from."""

import uuid

from fastapi import APIRouter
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
