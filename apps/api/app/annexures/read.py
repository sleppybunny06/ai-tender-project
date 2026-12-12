"""Step 1, read: the annexure's page text (scanned pages read by OCR), its page range, and splitting an upload that
holds several annexures into one annexure each."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.annexures import steps
from app.annexures.jobs import STEP_RUNNERS, request_processing
from app.files.store import FileStore
from app.models import Annexure, ExtractedItem, StoredFile, TenderFile
from app.reading.annexures import extract_annexures
from app.reading.convert import PageText
from app.reading.pipeline import text_of
from app.reading.texts import load_pages

FORM_MAX_PAGES = 3  # a tender form runs at most this many pages unless the next form starts sooner


def form_pages(pages: list[PageText], page: int, next_form_page: int | None, max_pages: int = FORM_MAX_PAGES) -> list[PageText]:
    """A form's pages: from its first page to the page before the next form, at most `max_pages`."""
    last = page + max_pages - 1
    if next_form_page is not None and next_form_page > page:
        last = min(last, next_form_page - 1)
    return [p for p in pages if page <= p.page <= last]


async def _file_pages(session: AsyncSession, store: FileStore, stored_file_id) -> list[PageText] | None:
    stored = await session.get(StoredFile, stored_file_id)
    if stored is None:
        return None
    doc_text = await text_of(session, store, stored)
    if doc_text.status == "unsupported" or not doc_text.text_key:
        return None
    return await load_pages(store, doc_text.text_key)


async def annexure_pages(session: AsyncSession, store: FileStore, a: Annexure) -> list[PageText] | None:
    """The annexure's pages (None when the file can't be read). Sets the page range of a tender form the
    first time, from the next form the tender reading found in the same file."""
    if a.tender_file_id is not None:
        tf = await session.get(TenderFile, a.tender_file_id)
        if tf is None:
            return None
        pages = await _file_pages(session, store, tf.stored_file_id)
    elif a.stored_file_id is not None:
        pages = await _file_pages(session, store, a.stored_file_id)
    else:
        return None
    if pages is None:
        return None
    if a.page_from is not None and a.page_to is None and a.tender_file_id is not None:
        later = await session.scalars(
            select(ExtractedItem.page).where(
                ExtractedItem.tender_file_id == a.tender_file_id, ExtractedItem.kind == "annexure",
                ExtractedItem.removed_at.is_(None), ExtractedItem.page > a.page_from,
            )
        )
        chosen = form_pages(pages, a.page_from, min((p for p in later if p), default=None))
        a.page_to = max((p.page for p in chosen), default=a.page_from)
    if a.page_from is not None:
        last = a.page_to if a.page_to is not None else a.page_from + FORM_MAX_PAGES - 1
        pages = [p for p in pages if a.page_from <= p.page <= last]
    return pages


async def _split(session: AsyncSession, a: Annexure, pages: list[PageText]) -> int:
    """An uploaded file with several annexures becomes one annexure each; returns how many (0: not split)."""
    if a.source != "upload" or a.parent_id is not None or a.page_from is not None:
        return 0
    found = extract_annexures(pages)
    if len(found) < 2:
        return 0
    last_page = max(p.page for p in pages)
    for index, form in enumerate(found):
        next_page = found[index + 1].page if index + 1 < len(found) else last_page + 1
        child = Annexure(
            company_id=a.company_id, tender_id=a.tender_id, source="upload", stored_file_id=a.stored_file_id,
            parent_id=a.id, page_from=form.page, page_to=max(form.page, next_page - 1), title=form.title[:500],
            created_by=a.created_by,
        )
        session.add(child)
        await session.flush()
        await request_processing(session, child)
    return len(found)


async def run_read(session: AsyncSession, store: FileStore, a: Annexure) -> str | None:
    pages = await annexure_pages(session, store, a)
    if pages is None:
        steps.needs_attention(a, "read", "This file type can't be read. Upload a PDF, Word file or image.")
        return None
    if not any(p.text.strip() for p in pages):
        steps.needs_attention(a, "read", "No text could be read from this file.")
        return None
    if count := await _split(session, a, pages):
        message = f"Split into {count} annexures."
        steps.finish(a, "read", message)
        for name in steps.STEPS[1:]:
            steps.finish(a, name, "Each annexure is prepared on its own.")
        return message
    n = len(pages)
    return f"Read {n} page{'s' if n != 1 else ''}."


STEP_RUNNERS["read"] = run_read
