"""What Claude is shown about a tender and about the company: plain dicts, JSON-ready.

Bank account numbers and PAN are left out: no AI feature needs them.
"""

import re
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.files.store import FileStore
from app.models import CompanyProfile, DocumentText, LibraryDocument, StoredFile, Tender, TenderFile, WatchItem
from app.reading.checklist import build_checklist
from app.reading.convert import PageText
from app.reading.queries import live_items
from app.reading.texts import load_pages

TENDER_FIELDS = (
    "title", "reference_no", "portal", "authority", "organisation_chain", "ministry", "department", "location",
    "category", "contract_type", "value_inr", "emd_inr", "emd_exempt", "tender_fee_inr", "published_at",
    "closing_at", "opening_at", "bid_validity_days", "work_period_days", "status", "portal_url",
)
PROFILE_FIELDS = (
    "legal_name", "registered_address", "gstin", "cin", "udyam", "year_of_incorporation", "turnover", "extras",
)


def _plain(value):
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def tender_row(tender: Tender) -> dict:
    row = {"id": str(tender.id), **{f: _plain(getattr(tender, f)) for f in TENDER_FIELDS}}
    return {k: v for k, v in row.items() if v not in (None, "", [])}


async def tender_brief(session: AsyncSession, tender: Tender) -> dict:
    """The tender's details, what its documents say, and its document checklist."""
    items = await live_items(session, tender)
    by_kind: dict[str, list[dict]] = {}
    for item in items:
        if item.kind != "field":
            by_kind.setdefault(item.kind, []).append({"text": item.text, "page": item.page})
    checklist = await build_checklist(session, tender)
    brief = {
        **tender_row(tender),
        "eligibility": by_kind.get("eligibility", []),
        "required_documents": [
            {"text": e.item.text, "status": e.status, "library_document": e.document.title if e.document else None}
            for e in checklist.entries
        ],
        "annexures": by_kind.get("annexure", []),
        "ai_summary": (tender.ai or {}).get("reading", {}).get("summary"),
        "risks": (tender.ai or {}).get("reading", {}).get("risks", []),
    }
    return {k: v for k, v in brief.items() if v not in (None, [], "")}


async def company_brief(session: AsyncSession, company_id: uuid.UUID) -> dict:
    """The company profile (no bank details or PAN), its document library, and its watch list."""
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == company_id))
    docs = await session.scalars(
        select(LibraryDocument).where(LibraryDocument.company_id == company_id, LibraryDocument.removed_at.is_(None))
    )
    watch = await session.scalars(select(WatchItem).where(WatchItem.company_id == company_id))
    today = date.today()
    return {
        "profile": {f: _plain(getattr(profile, f)) for f in PROFILE_FIELDS if getattr(profile, f)} if profile else {},
        "document_library": [
            {
                "type": d.doc_type, "title": d.title, "year": d.year,
                "valid_until": _plain(d.valid_until),
                "expired": bool(d.valid_until and d.valid_until < today),
            }
            for d in docs
        ],
        "watch_list": [{"kind": w.kind, "portal": w.portal, "value": w.value} for w in watch],
    }


async def tender_pages(session: AsyncSession, store: FileStore, tender: Tender) -> list[tuple[TenderFile, list[PageText]]]:
    """Each of the tender's files with its read page text (files not read yet are left out)."""
    rows = await session.execute(
        select(TenderFile, DocumentText)
        .join(StoredFile, StoredFile.id == TenderFile.stored_file_id)
        .join(DocumentText, DocumentText.stored_file_id == StoredFile.id)
        .where(TenderFile.tender_id == tender.id, TenderFile.removed_at.is_(None), DocumentText.text_key.is_not(None))
        .order_by(TenderFile.created_at)
    )
    out = []
    for tender_file, doc_text in rows.all():
        pages = await load_pages(store, doc_text.text_key)
        out.append((tender_file, [p for p in pages if p.method in ("text", "ocr") and p.text.strip()]))
    return out


_WORD = re.compile(r"[\wऀ-ॿ]{3,}")


def search_pages(files: list[tuple[TenderFile, list[PageText]]], query: str, limit: int = 5) -> list[dict]:
    """The pages that best match the query's words, with an excerpt around the first match."""
    words = {w.lower() for w in _WORD.findall(query)}
    if not words:
        return []
    scored = []
    for tender_file, pages in files:
        for page in pages:
            lower = page.text.lower()
            score = sum(lower.count(w) for w in words) + 5 * sum(w in lower for w in words)
            if score:
                scored.append((score, tender_file, page, lower))
    scored.sort(key=lambda s: -s[0])
    results = []
    for _, tender_file, page, lower in scored[:limit]:
        first = min((lower.find(w) for w in words if w in lower), default=0)
        start = max(0, first - 600)
        results.append({
            "file": tender_file.filename, "file_id": str(tender_file.id), "page": page.page,
            "excerpt": page.text[start:start + 1800],
        })
    return results
