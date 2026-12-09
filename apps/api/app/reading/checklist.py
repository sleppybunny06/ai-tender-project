"""The document checklist: each required document matched to the company library.

Matching never opens a file: by document type first, then (for type "Other") by the words a
requirement shares with library document titles. A title match is offered as a suggestion.
"""

import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExtractedItem, LibraryDocument, Tender
from app.reading.queries import filenames_for, item_out, live_items
from app.reading.schemas import ChecklistCounts, ChecklistDocumentOut, ChecklistEntryOut, ChecklistOut
from app.tenders.schemas import IST

STOP_WORDS = frozenset(
    "the and for with copy certificate document documents of from any valid scanned".split()
)
_WORD = re.compile(r"[a-z]{3,}")
TITLE_MATCH_MIN = 0.5


def _significant(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in STOP_WORDS}


def title_match(requirement_text: str, docs: list[LibraryDocument]) -> LibraryDocument | None:
    """The library document whose title shares the most of its significant words with the requirement."""
    wanted = _significant(requirement_text)
    best: tuple[float, datetime, LibraryDocument] | None = None
    for doc in docs:
        words = _significant(doc.title)
        shared = len(words & wanted)
        if not words or not shared:
            continue
        score = shared / len(words)
        if score >= TITLE_MATCH_MIN and (best is None or (score, doc.created_at) > (best[0], best[1])):
            best = (score, doc.created_at, doc)
    return best[2] if best else None


def _today() -> date:
    return datetime.now(IST).date()


def _best_of_type(docs: list[LibraryDocument], today: date) -> LibraryDocument:
    """A valid one before an expired one; the latest expiry (none = no expiry) first; then the newest."""
    return max(
        docs,
        key=lambda d: (
            d.valid_until is None or d.valid_until >= today,
            d.valid_until or date.max,
            d.created_at,
        ),
    )


def _document_out(doc: LibraryDocument) -> ChecklistDocumentOut:
    return ChecklistDocumentOut(
        id=doc.id, title=doc.title, doc_type=doc.doc_type, valid_until=doc.valid_until, stored_file_id=doc.stored_file_id
    )


async def build_checklist(session: AsyncSession, tender: Tender) -> ChecklistOut:
    items = await live_items(session, tender, ExtractedItem.kind == "required_document")
    library = list(await session.scalars(select(LibraryDocument).where(LibraryDocument.company_id == tender.company_id)))
    live_docs = [d for d in library if d.removed_at is None]
    by_id = {d.id: d for d in library}
    by_type: dict[str, list[LibraryDocument]] = {}
    for doc in live_docs:
        by_type.setdefault(doc.doc_type, []).append(doc)
    names = await filenames_for(session, tender)
    today = _today()

    entries = []
    for item in items:
        status, document, match, warnings = "missing", None, None, []
        if item.checklist_choice in ("not_applicable", "will_arrange"):
            status = item.checklist_choice
        elif item.checklist_choice == "file":
            chosen = by_id.get(item.chosen_library_document_id)
            if chosen is not None and chosen.removed_at is None:
                status, document, match = "present", chosen, "user"
            else:
                warnings.append({"code": "chosen_removed"})
        else:
            same_type = by_type.get(item.doc_type or "Other", [])
            if same_type and (item.doc_type or "Other") != "Other":
                status, document, match = "present", _best_of_type(same_type, today), "type"
            elif (item.doc_type or "Other") == "Other" and (titled := title_match(item.text, live_docs)) is not None:
                status, document, match = "present", titled, "title"
        if status in ("present", "missing"):
            if document is not None and document.valid_until is not None and document.valid_until < today:
                warnings.append({"code": "expired", "date": document.valid_until.isoformat()})
            if item.years_required:
                years = {d.year.strip() for d in by_type.get(item.doc_type or "", []) if d.year and d.year.strip()}
                if item.years_required > len(years):
                    warnings.append({"code": "years", "required": item.years_required, "available": len(years)})
        entries.append(
            ChecklistEntryOut(
                item=item_out(item, tender, names), status=status,
                document=_document_out(document) if document else None, match=match, warnings=warnings,
            )
        )
    counts = {key: sum(e.status == key for e in entries) for key in ("present", "missing", "not_applicable", "will_arrange")}
    return ChecklistOut(entries=entries, counts=ChecklistCounts(**counts))
