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


TOP_LINE = 2  # a heading within the first lines of a page starts that page
CUT_KEY = "_cut"  # in Annexure.steps: {"start": heading line, "end": next form's heading line} for forms sharing a page


def _first_line(snippet: str | None) -> str:
    return next((line.strip() for line in (snippet or "").split("\n") if line.strip()), "")


def _same(line: str, heading: str) -> bool:
    a, b = " ".join(line.split()).lower(), " ".join(heading.split()).lower()
    return bool(b) and (a == b or a.startswith(b))


def _position(pages: list[PageText], heading: str, page: int | None) -> tuple[int, int] | None:
    """(page, line index) of a form's heading line, looked for on its page first."""
    ordered = sorted(pages, key=lambda p: (p.page != page, p.page))
    for p in ordered:
        for index, line in enumerate(p.text.split("\n")):
            if _same(line, heading):
                return p.page, index
    return None


def cut_pages(pages: list[PageText], start: str | None, end: str | None) -> list[PageText]:
    """Drop what comes before the form's own heading on its first page and from the next form's heading on."""
    out: list[PageText] = []
    started = not start
    for p in pages:
        lines = p.text.split("\n")
        if not started:
            at = next((i for i, line in enumerate(lines) if _same(line, start)), None)
            if at is None:
                at = 0
            lines, started = lines[at:], True
        stop = next((i for i, line in enumerate(lines) if i > 0 and end and _same(line, end)), None)
        if stop is not None:
            out.append(PageText(page=p.page, text="\n".join(lines[:stop]), method=p.method))
            break
        out.append(PageText(page=p.page, text="\n".join(lines), method=p.method))
    return out


async def _tender_form_range(session: AsyncSession, a: Annexure, pages: list[PageText]) -> None:
    """The first time: a tender form's last page and, when the next form starts on a page it shares, where to cut."""
    own = await session.get(ExtractedItem, a.extracted_item_id) if a.extracted_item_id else None
    own_heading = _first_line(own.snippet) if own else ""
    own_pos = _position(pages, own_heading, a.page_from) if own_heading else None
    own_pos = own_pos if own_pos and own_pos[0] == a.page_from else (a.page_from, -1)
    others = await session.scalars(
        select(ExtractedItem).where(
            ExtractedItem.tender_file_id == a.tender_file_id, ExtractedItem.kind == "annexure",
            ExtractedItem.removed_at.is_(None), ExtractedItem.page >= a.page_from,
            *([ExtractedItem.id != own.id] if own else []),
        )
    )
    following = []
    for item in others:
        heading = _first_line(item.snippet)
        pos = _position(pages, heading, item.page) if heading else None
        pos = pos if pos and pos[0] == item.page else ((item.page, 0) if item.page else None)
        if pos and pos > own_pos:
            following.append((pos, heading))
    nxt = min(following, default=None)
    if nxt is None:
        chosen = form_pages(pages, a.page_from, None)
    elif nxt[0][0] == a.page_from or nxt[0][1] > TOP_LINE:
        chosen = form_pages(pages, a.page_from, nxt[0][0] + 1)  # the next form starts part-way down its page: keep it, cut it
        a.steps = {**(a.steps or {}), CUT_KEY: {"start": own_heading or None, "end": nxt[1] or None}}
    else:
        chosen = form_pages(pages, a.page_from, nxt[0][0])
    if own_heading and CUT_KEY not in (a.steps or {}):
        a.steps = {**(a.steps or {}), CUT_KEY: {"start": own_heading, "end": None}}
    a.page_to = max((p.page for p in chosen), default=a.page_from)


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
        await _tender_form_range(session, a, pages)
    if a.page_from is not None:
        last = a.page_to if a.page_to is not None else a.page_from + FORM_MAX_PAGES - 1
        pages = [p for p in pages if a.page_from <= p.page <= last]
    if cut := (a.steps or {}).get(CUT_KEY):
        pages = cut_pages(pages, cut.get("start"), cut.get("end"))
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
        nxt = found[index + 1] if index + 1 < len(found) else None
        page_to, end = last_page, None
        if nxt is not None:
            at = _position(pages, _first_line(nxt.snippet), nxt.page)
            if nxt.page > form.page and (at is None or at[0] != nxt.page or at[1] <= TOP_LINE):
                page_to = nxt.page - 1  # the next form starts its own page
            else:
                page_to, end = nxt.page, _first_line(nxt.snippet)  # it starts part-way down: cut at its heading
        child = Annexure(
            company_id=a.company_id, tender_id=a.tender_id, source="upload", stored_file_id=a.stored_file_id,
            parent_id=a.id, page_from=form.page, page_to=page_to, title=form.title[:500],
            created_by=a.created_by, steps={CUT_KEY: {"start": _first_line(form.snippet), "end": end}},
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
