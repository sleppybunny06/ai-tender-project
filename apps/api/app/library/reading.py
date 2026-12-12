"""Reading the company's own documents after upload, and filling the company profile from them.

A GST certificate gives the legal name, GSTIN, PAN and address; an incorporation certificate the CIN and year; a
Udyam certificate the Udyam number; a cancelled cheque the bank details; a CA certificate the turnover. Each document
is read once (text, OCR for scans), the rules and (when on) Claude find the details, and:

- the document's own empty fields are filled: its type when it was uploaded as "Other", its validity dates;
- the company profile's empty fields are filled, remembering which document each came from (`filled_from`);
- a value that differs from one already in the profile is never written: it is offered as a suggestion.
"""

import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.ai.client import AiError, ai_enabled, ai_operation
from app.company.schemas import CompanyProfileIn, TurnoverYear
from app.files.store import FileStore
from app.jobs.queue import enqueue
from app.library.ai_facts import read_facts_with_ai, read_lists_with_ai
from app.library.facts import PROFILE_KEYS, Fact, read_facts
from app.library.lists import LIST_DOC_TYPES, store_list_suggestions
from app.models import CompanyProfile, LibraryDocument, StoredFile
from app.reading.pipeline import text_of
from app.reading.texts import load_pages

log = logging.getLogger(__name__)
JOB_KIND_LIBRARY_READ = "library_read"
# Values with a fixed legal format: the rules check them (GSTIN's check character), so they win over Claude's.
FORMAT_KEYS = {"gstin", "pan", "cin", "udyam", "bank_ifsc", "year_of_incorporation", "valid_from", "valid_until"}


def _now() -> datetime:
    return datetime.now(UTC)


async def request_library_reading(session: AsyncSession, doc: LibraryDocument) -> None:
    """Queue a reading of the document. Flushes; the caller commits."""
    doc.read_status, doc.read_message = "queued", None
    await enqueue(session, JOB_KIND_LIBRARY_READ, {"library_document_id": str(doc.id)})


def merge_facts(rules: list[Fact], ai: list[Fact]) -> list[Fact]:
    """One fact per key: the rules' for fixed-format values, Claude's for names, addresses and amounts."""
    merged: dict[str, Fact] = {f.key: f for f in rules}
    for fact in ai:
        if fact.key not in merged or (fact.key not in FORMAT_KEYS and not fact.key.startswith("doc_type")):
            merged[fact.key] = fact
    return list(merged.values())


def clean_profile_value(key: str, value: str):
    """The value as the profile stores it, or None when it doesn't pass the profile's own checks."""
    try:
        if key == "year_of_incorporation":
            checked = CompanyProfileIn.model_validate({key: int(str(value).strip()[:4])})
        else:
            checked = CompanyProfileIn.model_validate({key: value})
    except (ValidationError, ValueError):
        return None
    return checked.model_dump(mode="json")[key]


def clean_turnover(year: str, amount: str) -> dict | None:
    try:
        return TurnoverYear(year=year, amount_inr=amount).model_dump(mode="json")
    except (ValidationError, InvalidOperation, ValueError):
        return None


async def _profile(session: AsyncSession, company_id: uuid.UUID) -> CompanyProfile:
    from app.company.routes import _get_or_create

    profile, _ = await _get_or_create(session, company_id)
    return profile


# Which documents speak with most authority about the company, best first. A value the app filled itself (and nobody
# edited since) gives way to the same field from a better document: the GST certificate's legal name over an EPF
# letter's, a company e-mail over a personal one.
AUTHORITY = (
    "GST certificate", "Incorporation certificate", "MSME/Udyam certificate", "PAN card",
    "Cancelled cheque or bank letter", "EPF registration", "ESI registration",
)
FREE_MAIL = ("gmail.", "yahoo.", "hotmail.", "outlook.", "rediffmail.", "ymail.", "live.", "icloud.")


def _rank(doc_type: str | None, key: str, value) -> tuple[int, int]:
    authority = AUTHORITY.index(doc_type) if doc_type in AUTHORITY else len(AUTHORITY)
    personal = 1 if key == "email" and any(m in str(value).lower().split("@")[-1] for m in FREE_MAIL) else 0
    return personal, authority


def _source(doc: LibraryDocument, fact: Fact, value=None) -> dict:
    return {
        "library_document_id": str(doc.id), "title": doc.title, "doc_type": doc.doc_type,
        "page": fact.page, "quote": fact.quote, "via": fact.source, "at": _now().isoformat(),
        "value": value if value is not None else fact.value,
    }


def _replaceable(profile: CompanyProfile, filled_from: dict, key: str, doc: LibraryDocument, value) -> bool:
    """An empty field, or one this app filled from a weaker document that nobody has edited since."""
    current = getattr(profile, key)
    if current in (None, ""):
        return True
    earlier = filled_from.get(key)
    if not earlier or earlier.get("value") != current or current == value:
        return False  # typed by a person, or already this value
    return _rank(doc.doc_type, key, value) < _rank(earlier.get("doc_type"), key, current)


async def apply_to_profile(session: AsyncSession, doc: LibraryDocument, facts: list[Fact]) -> list[str]:
    """Fill the profile's empty fields from the facts. Returns the fields filled (names only: values are private)."""
    profile = await _profile(session, doc.company_id)
    filled_from = dict(profile.filled_from or {})
    filled: list[str] = []
    for fact in facts:
        if fact.key in PROFILE_KEYS:
            value = clean_profile_value(fact.key, fact.value)
            if value in (None, "") or not _replaceable(profile, filled_from, fact.key, doc, value):
                continue
            setattr(profile, fact.key, value)
            filled_from[fact.key] = _source(doc, fact, value)
            filled.append(fact.key)
    turnover = list(profile.turnover or [])
    have = {row.get("year") for row in turnover}
    for fact in facts:
        if fact.key.startswith("turnover:"):
            row = clean_turnover(fact.key.split(":", 1)[1], fact.value)
            if row and row["year"] not in have and len(turnover) < 10:
                turnover.append(row)
                have.add(row["year"])
                filled_from[f"turnover:{row['year']}"] = _source(doc, fact, row["amount_inr"])
                filled.append(f"turnover {row['year']}")
    if len(turnover) != len(profile.turnover or []):
        profile.turnover = sorted(turnover, key=lambda r: r["year"], reverse=True)
    profile.filled_from = filled_from
    return filled


def _fill_document(doc: LibraryDocument, facts: list[Fact]) -> list[str]:
    by_key = {f.key: f for f in facts}
    changed = []
    if doc.doc_type == "Other" and (guess := by_key.get("doc_type")) and guess.value != "Other":
        doc.doc_type = guess.value
        changed.append("type")
    for key in ("valid_from", "valid_until"):
        if getattr(doc, key) is None and (fact := by_key.get(key)):
            try:
                setattr(doc, key, date.fromisoformat(fact.value))
                changed.append(key.replace("_", " "))
            except ValueError:
                pass
    if doc.valid_from and doc.valid_until and doc.valid_until < doc.valid_from:
        doc.valid_from = None
    return changed


async def run_library_reading(session: AsyncSession, store: FileStore, doc_id: uuid.UUID) -> None:
    """Read one library document. Failures end as read_status "failed" with a message, never raised."""
    doc = await session.get(LibraryDocument, doc_id)
    if doc is None or doc.removed_at is not None:
        return
    doc.read_status, doc.read_message = "reading", None
    await session.commit()
    try:
        stored = await session.get(StoredFile, doc.stored_file_id)
        doc_text = await text_of(session, store, stored)
        if doc_text.status == "unsupported" or not doc_text.text_key:
            doc.read_status, doc.read_message = "unsupported", doc_text.message or "This file type can't be read."
            await session.commit()
            return
        pages = await load_pages(store, doc_text.text_key)
        facts = read_facts(pages)
        notes = []
        used_ai = False
        if ai_enabled() and any(p.text.strip() for p in pages):
            try:
                async with ai_operation(session, "library_reading", company_id=doc.company_id, user_id=doc.uploaded_by):
                    ai_facts = await read_facts_with_ai(pages)
                facts = merge_facts(facts, ai_facts)
                used_ai = True
            except AiError as exc:
                notes.append(f"AI reading was skipped ({exc}); details were found by the rules alone.")
        doc_changed = _fill_document(doc, facts)
        filled = await apply_to_profile(session, doc, facts)
        found_lists: list[str] = []
        if used_ai and doc.doc_type in LIST_DOC_TYPES:
            try:
                async with ai_operation(session, "library_lists", company_id=doc.company_id, user_id=doc.uploaded_by):
                    directors, works = await read_lists_with_ai(pages, doc.doc_type)
                await store_list_suggestions(session, doc, directors, works)
                if works:
                    found_lists.append(f"{len(works)} past work{'s' if len(works) != 1 else ''}")
                if directors:
                    found_lists.append(f"{len(directors)} director{'s' if len(directors) != 1 else ''}")
            except AiError as exc:
                notes.append(f"Directors and past works were not read ({exc}).")
        doc.facts = {"items": [f.as_json() for f in facts], "read_at": _now().isoformat(), "ai": used_ai}
        if not any(p.text.strip() for p in pages):
            notes.append("No text could be read from this file.")
        summary = []
        if filled:
            summary.append(f"Filled {len(filled)} profile detail{'s' if len(filled) != 1 else ''}.")
        if doc_changed:
            summary.append("Set this document's " + ", ".join(doc_changed) + ".")
        if found_lists:
            summary.append("Found " + " and ".join(found_lists) + " (see the Company page).")
        doc.read_status = "done"
        doc.read_message = " ".join(summary + notes) or "No new company details found."
        await log_activity(
            session, company_id=doc.company_id, user_id=None, action="library.read",
            entity_type="library_document", entity_id=doc.id,
            details={"profile_fields_filled": filled, "document_fields_set": doc_changed, "ai": used_ai},
        )
        await session.commit()
    except Exception as exc:  # recorded on the document, shown in the library
        log.exception("reading library document %s failed", doc_id)
        await session.rollback()
        doc = await session.get(LibraryDocument, doc_id, populate_existing=True)
        doc.read_status, doc.read_message = "failed", f"Reading failed: {exc or type(exc).__name__}"
        await session.commit()


async def profile_suggestions(session: AsyncSession, company_id: uuid.UUID) -> list[dict]:
    """Details in the company's documents that the profile lacks or holds differently. The user decides."""
    profile = await _profile(session, company_id)
    docs = (
        await session.scalars(
            select(LibraryDocument)
            .where(LibraryDocument.company_id == company_id, LibraryDocument.removed_at.is_(None), LibraryDocument.read_status == "done")
            .order_by(LibraryDocument.created_at.desc())
        )
    ).all()
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    turnover = {row.get("year"): row.get("amount_inr") for row in profile.turnover or []}
    for doc in docs:
        for item in (doc.facts or {}).get("items", []):
            key = item.get("key", "")
            if key in PROFILE_KEYS:
                value = clean_profile_value(key, item.get("value", ""))
                current = getattr(profile, key)
            elif key.startswith("turnover:"):
                row = clean_turnover(key.split(":", 1)[1], item.get("value", ""))
                value = row["amount_inr"] if row else None
                current = turnover.get(key.split(":", 1)[1])
                if current is not None and value is not None and Decimal(str(current)) == Decimal(str(value)):
                    continue
            else:
                continue
            if value in (None, "") or str(value) == str(current) or (key, str(value)) in seen:
                continue
            seen.add((key, str(value)))
            out.append({
                "field": key, "value": value, "current": current, "library_document_id": str(doc.id),
                "title": doc.title, "doc_type": doc.doc_type, "page": item.get("page"), "quote": item.get("quote"),
                "via": item.get("source", "rule"),
            })
    return out
