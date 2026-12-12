"""Directors and past works found in Library documents, offered for the company profile's lists.

Suggestions are stored (not recomputed) so a dismissed one stays dismissed and a work order and its completion
certificate merge into one entry with both sources. Nothing reaches the profile until a person accepts it.
"""

import re
import uuid
from datetime import date

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.company.schemas import Director, ExperienceEntry
from app.models import CompanyProfile, LibraryDocument, ProfileListSuggestion

# The documents worth reading for directors or past works.
LIST_DOC_TYPES = {"Director details", "Company profile", "Incorporation certificate", "Work order", "Experience certificate"}
DIRECTOR_FIELDS = ("name", "designation", "din", "pan", "address", "share_percent")
EXPERIENCE_FIELDS = (
    "client", "work", "order_no", "order_date", "completion_date", "order_value_inr", "completed_value_inr", "status",
)


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def experience_merge_key(entry: dict) -> str:
    """The order number when there is one (spaces ignored), else client, work and value."""
    order_no = re.sub(r"\s+", "", str(entry.get("order_no") or "")).lower()
    if order_no:
        return f"order:{order_no}"[:300]
    return "|".join(_norm(entry.get(k)) for k in ("client", "work", "order_value_inr"))[:300]


def director_merge_key(director: dict) -> str:
    din = re.sub(r"\D", "", str(director.get("din") or ""))
    return f"din:{din}" if din else f"name:{_norm(director.get('name'))}"[:300]


def _clean(kind: str, raw: dict) -> dict | None:
    """The entry as the profile would store it, or None if it isn't valid (no name, no client, ...)."""
    fields = DIRECTOR_FIELDS if kind == "director" else EXPERIENCE_FIELDS
    data = {k: raw.get(k) for k in fields if raw.get(k) not in (None, "")}
    for key in ("order_date", "completion_date"):
        if isinstance(data.get(key), str):
            try:
                data[key] = date.fromisoformat(data[key].strip()).isoformat()
            except ValueError:
                data.pop(key)
    try:
        model = Director.model_validate(data) if kind == "director" else ExperienceEntry.model_validate(data)
    except ValidationError:
        return None
    out = model.model_dump(mode="json", exclude={"id", "sources"} if kind == "experience" else set())
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _key(kind: str, data: dict) -> str:
    return director_merge_key(data) if kind == "director" else experience_merge_key(data)


async def store_list_suggestions(session: AsyncSession, doc: LibraryDocument, directors: list[dict], experience: list[dict]) -> int:
    """Store what one document says; returns how many suggestions are new or gained details."""
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == doc.company_id))
    in_profile = {
        "director": {director_merge_key(d) for d in (profile.directors if profile else [])},
        "experience": {experience_merge_key(e) for e in (profile.experience if profile else [])},
    }
    changed = 0
    for kind, entries in (("director", directors), ("experience", experience)):
        for raw in entries:
            data = _clean(kind, raw)
            if data is None:
                continue
            key = _key(kind, data)
            if key in in_profile[kind]:
                continue
            source = {"library_document_id": str(doc.id), "page": raw.get("page"), "quote": (raw.get("quote") or "")[:200]}
            row = await session.scalar(
                select(ProfileListSuggestion).where(
                    ProfileListSuggestion.company_id == doc.company_id,
                    ProfileListSuggestion.kind == kind,
                    ProfileListSuggestion.merge_key == key,
                )
            )
            if row is None:
                session.add(ProfileListSuggestion(company_id=doc.company_id, kind=kind, merge_key=key, data=data, sources=[source]))
                changed += 1
                continue
            if row.status != "pending":
                continue  # accepted or dismissed: decided already
            merged = {**data, **row.data}  # what was already there wins; new fields fill gaps
            known = {(s.get("library_document_id"), s.get("page")) for s in row.sources}
            sources = row.sources + ([source] if (source["library_document_id"], source["page"]) not in known else [])
            if merged != row.data or sources != row.sources:
                row.data, row.sources = merged, sources
                changed += 1
    await session.flush()
    return changed


def profile_entry(row: ProfileListSuggestion) -> dict:
    """The accepted suggestion as a profile list entry."""
    if row.kind == "director":
        return Director.model_validate(row.data).model_dump(mode="json")
    sources = [
        {"library_document_id": s["library_document_id"], "page": s.get("page")}
        for s in row.sources if s.get("library_document_id")
    ]
    return ExperienceEntry.model_validate({**row.data, "id": uuid.uuid4().hex, "sources": sources}).model_dump(mode="json")
