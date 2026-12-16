"""The read_tender job: convert each document to page text, OCR the pages that need it, apply the
rules, and fill the tender's empty fields.

Every step commits as it goes (after each file, after each OCR page), so a restart or a Render
sleep resumes where it stopped. Extraction and finishing commit together.
"""

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.ai.client import AiError, ai_enabled, ai_operation, model_for, note_reuse
from app.ai.evidence import locate
from app.ai.reading import AiReading, analysis_of, parse_field, read_with_ai, reading_key
from app.ai.vectors import queue_indexing
from app.config import Settings, get_settings
from app.files.store import FileStore
from app.jobs.queue import enqueue
from app.drafting.jobs import queue_preparing
from app.models import DocumentText, ExtractedItem, StoredFile, Tender, TenderAnalysis, TenderFile
from app.reading.annexures import Annexure, extract_annexures
from app.reading.convert import PageText, clean_text, convert, render_png
from app.reading.eligibility import Criterion, extract_eligibility
from app.reading.fields import SNIPPET_MAX, FieldHit, extract_fields
from app.reading.numbers import IST
from app.reading.ocr import OcrFailed, OcrUnavailable, read_page_image
from app.reading.requirements import Requirement, doc_type_for, extract_requirements, years_required
from app.reading.sections import normalise
from app.reading.texts import load_pages, save_pages, text_key
from app.tenders import service as tenders

JOB_KIND_READ = "read_tender"
OCR_MISSING = "Scanned pages can't be read on this server (OCR is not installed)."
FIELD_LABELS = {
    "value_inr": "Tender value", "emd_inr": "EMD", "tender_fee_inr": "Tender fee",
    "closing_at": "Bid closing", "opening_at": "Bid opening",
    "bid_validity_days": "Bid validity", "work_period_days": "Period of work",
}
MONEY_KEYS = frozenset({"value_inr", "emd_inr", "tender_fee_inr"})
DATE_KEYS = frozenset({"closing_at", "opening_at"})
# Files whose values replace the original documents' (a corrigendum extends the closing date).
_CORRIGENDUM = re.compile(r"corrigend|addend|amendment|revised|shuddhi|शुद्धि", re.IGNORECASE)
FieldValue = Decimal | datetime | int


def now() -> datetime:
    return datetime.now(UTC)


# --- Field values as stored in ExtractedItem.value -----------------------------------------------


def field_value_json(key: str, value: FieldValue) -> dict:
    """{"inr": "195100.00"} for money, {"at": iso} for dates, {"days": 90} for periods."""
    if key in MONEY_KEYS:
        return {"inr": str(Decimal(value).quantize(Decimal("0.01")))}
    if key in DATE_KEYS:
        return {"at": value.isoformat()}
    return {"days": int(value)}


def field_value_from_json(key: str, data: dict | None) -> FieldValue | None:
    if not data:
        return None
    try:
        if key in MONEY_KEYS:
            return Decimal(str(data["inr"]))
        if key in DATE_KEYS:
            parsed = datetime.fromisoformat(str(data["at"]))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)
        return int(data["days"])
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


def _indian_grouping(amount: Decimal) -> str:
    whole, _, fraction = f"{amount:.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(([head] if head else []) + groups + [tail])
    return text if fraction == "00" else f"{text}.{fraction}"


def field_text(key: str, value: FieldValue) -> str:
    if key in MONEY_KEYS:
        shown = f"₹ {_indian_grouping(Decimal(value))}"
    elif key in DATE_KEYS:
        shown = value.astimezone(IST).strftime("%d-%m-%Y %H:%M")
    else:
        shown = f"{value} days"
    return f"{FIELD_LABELS[key]}: {shown}"


# --- Requesting -----------------------------------------------------------------------------------


async def request_reading(
    session: AsyncSession,
    tender: Tender,
    user_id: uuid.UUID | None,
    trigger: Literal["auto", "manual"],
    delay_seconds: float = 0,
) -> TenderAnalysis:
    """The tender's waiting analysis, or a new one with its job queued. Flushes; the caller commits.

    `delay_seconds` holds the job back a little, so files arriving one request at a time join the waiting
    analysis instead of starting another reading.
    """
    queued = await session.scalar(
        select(TenderAnalysis)
        .where(TenderAnalysis.tender_id == tender.id, TenderAnalysis.status == "queued")
        .order_by(TenderAnalysis.created_at.desc())
        .limit(1)
    )
    if queued is not None:
        return queued
    analysis = TenderAnalysis(company_id=tender.company_id, tender_id=tender.id, trigger=trigger, requested_by=user_id)
    session.add(analysis)
    await session.flush()
    run_after = now() + timedelta(seconds=delay_seconds) if delay_seconds else None
    await enqueue(session, JOB_KIND_READ, {"analysis_id": str(analysis.id)}, run_after=run_after)
    return analysis


# --- The job ---------------------------------------------------------------------------------------


async def run_reading(session: AsyncSession, store: FileStore, analysis_id: uuid.UUID) -> None:
    """Run (or resume) one analysis. Failures end as status "failed" with a message, never raised.

    Only Exception is caught: cancellation at shutdown propagates, the job stays locked, and the
    queue reclaims it after a restart, which resumes from what was committed.
    """
    analysis = await session.get(TenderAnalysis, analysis_id)
    if analysis is None or analysis.status not in ("queued", "running"):
        return
    try:
        await _run(session, store, analysis)
    except Exception as exc:
        await session.rollback()
        analysis = await session.get(TenderAnalysis, analysis_id, populate_existing=True)
        analysis.status, analysis.step, analysis.finished_at = "failed", None, now()
        analysis.message = f"Reading failed: {exc or type(exc).__name__}"
        await session.commit()


async def _run(session: AsyncSession, store: FileStore, analysis: TenderAnalysis) -> None:
    settings = get_settings()
    tender = await session.get(Tender, analysis.tender_id)
    analysis.status, analysis.step, analysis.message = "running", "convert", None
    analysis.started_at = analysis.started_at or now()
    await session.commit()

    files = list(
        (
            await session.execute(
                select(TenderFile, StoredFile)
                .join(StoredFile, StoredFile.id == TenderFile.stored_file_id)
                .where(
                    TenderFile.tender_id == tender.id,
                    TenderFile.company_id == tender.company_id,
                    TenderFile.kind == "tender_document",
                    TenderFile.removed_at.is_(None),
                )
                .order_by(TenderFile.created_at, TenderFile.filename)
            )
        ).all()
    )

    texts: dict[uuid.UUID, DocumentText] = {}
    for _, stored in files:
        existing = await session.scalar(
            select(DocumentText).where(DocumentText.company_id == stored.company_id, DocumentText.stored_file_id == stored.id)
        )
        texts[stored.id] = existing or await _convert(session, store, stored, settings)

    analysis.step = "ocr"
    await session.commit()
    if analysis.trigger == "manual":
        for _, stored in files:
            doc_text = texts[stored.id]
            if doc_text.status == "done" and doc_text.text_key:
                await _retry_failed_pages(session, store, doc_text)
    waiting = [(stored, texts[stored.id]) for _, stored in files if texts[stored.id].status == "ocr"]
    progress = [sum(t.ocr_pages_done for _, t in waiting), sum(t.ocr_pages_total for _, t in waiting)]
    for stored, doc_text in waiting:
        await _ocr(session, store, analysis, stored, doc_text, settings, progress)

    analysis.step = "extract"
    await session.commit()
    await _extract_and_finish(session, store, analysis, tender, files, texts)


async def _convert(session: AsyncSession, store: FileStore, stored: StoredFile, settings: Settings) -> DocumentText:
    data = await store.get(stored.storage_key)
    converted = await asyncio.to_thread(convert, data, stored.original_name)
    del data
    if converted.unsupported:
        doc_text = DocumentText(
            company_id=stored.company_id, stored_file_id=stored.id, status="unsupported", message=converted.unsupported
        )
    else:
        cap = settings.ocr_max_pages_per_file
        pending = [p for p in converted.pages if p.method == "pending"]
        for page in pending[cap:]:
            page.method = "skipped"
        key = text_key(stored.sha256)
        await save_pages(store, key, converted.pages)
        doc_text = DocumentText(
            company_id=stored.company_id, stored_file_id=stored.id, status="ocr" if pending else "done",
            page_count=len(converted.pages), ocr_pages_total=min(len(pending), cap), text_key=key,
            message=f"Only the first {cap} scanned pages are read." if len(pending) > cap else None,
        )
    session.add(doc_text)
    await session.commit()
    return doc_text


async def _ocr(
    session: AsyncSession, store: FileStore, analysis: TenderAnalysis | None, stored: StoredFile, doc_text: DocumentText,
    settings: Settings, progress: list[int],
) -> None:
    pages = await load_pages(store, doc_text.text_key)
    is_pdf = PurePath(stored.original_name).suffix.lower() == ".pdf"
    data: bytes | None = None
    unavailable = False
    for page in pages:
        if page.method != "pending":
            continue
        if data is None:
            data = await store.get(stored.storage_key)
        # Marked failed before trying: if this page takes the server down (out of memory), the
        # resumed job moves on instead of crashing on it again.
        page.method = "failed"
        await save_pages(store, doc_text.text_key, pages)
        try:
            text = await _ocr_page(data, page.page, is_pdf, settings)
        except asyncio.CancelledError:  # a normal shutdown: try this page again after the restart
            page.method = "pending"
            await save_pages(store, doc_text.text_key, pages)
            raise
        except OcrUnavailable:
            unavailable = True
            for rest in pages:
                if rest.method == "pending":
                    rest.method = "failed"
            await save_pages(store, doc_text.text_key, pages)
            break
        except OcrFailed:
            pass  # stays "failed"; a manual "Read again" tries it again
        else:
            page.text, page.method = clean_text(text), "ocr"
            doc_text.ocr_pages_done += 1
        await save_pages(store, doc_text.text_key, pages)
        progress[0] += 1
        if analysis is not None:
            analysis.message = f"Reading scanned pages: {progress[0]} of {progress[1]}"
        await session.commit()
    doc_text.status = "done"
    doc_text.message = _ocr_message(pages, settings, unavailable)
    await session.commit()


async def text_of(session: AsyncSession, store: FileStore, stored: StoredFile) -> DocumentText:
    """A stored file's page text, converting it and reading its scanned pages first if that hasn't been done.
    Used for files outside a tender reading, such as the company's own documents."""
    settings = get_settings()
    doc_text = await session.scalar(
        select(DocumentText).where(DocumentText.company_id == stored.company_id, DocumentText.stored_file_id == stored.id)
    )
    if doc_text is None:
        doc_text = await _convert(session, store, stored, settings)
    if doc_text.status == "ocr":
        await _ocr(session, store, None, stored, doc_text, settings, [doc_text.ocr_pages_done, doc_text.ocr_pages_total])
    return doc_text


async def _ocr_page(data: bytes, page: int, is_pdf: bool, settings: Settings) -> str:
    try:
        png = await asyncio.to_thread(render_png, data, page, settings.ocr_dpi) if is_pdf else data
    except Exception:  # a damaged page can't be drawn; the rest of the file still can
        raise OcrFailed("the page can't be drawn") from None
    return await read_page_image(png, settings)


def _ocr_message(pages: list[PageText], settings: Settings, unavailable: bool) -> str | None:
    notes = []
    if any(p.method == "skipped" for p in pages):
        notes.append(f"Only the first {settings.ocr_max_pages_per_file} scanned pages are read.")
    failed = sum(p.method == "failed" for p in pages)
    if unavailable:
        notes.append(OCR_MISSING)
    elif failed:
        notes.append(f"{failed} scanned page{'' if failed == 1 else 's'} couldn't be read.")
    return " ".join(notes) or None


async def _retry_failed_pages(session: AsyncSession, store: FileStore, doc_text: DocumentText) -> None:
    """A manual "Read again" gives pages whose OCR failed another try."""
    pages = await load_pages(store, doc_text.text_key)
    failed = [p for p in pages if p.method == "failed"]
    if not failed:
        return
    for page in failed:
        page.method = "pending"
    await save_pages(store, doc_text.text_key, pages)
    doc_text.status = "ocr"
    doc_text.ocr_pages_total = doc_text.ocr_pages_done + len(failed)
    await session.commit()


@dataclass
class _Found:
    fields: list[tuple[TenderFile, FieldHit]]
    requirements: list[tuple[TenderFile, Requirement]]
    criteria: list[tuple[TenderFile, Criterion]]
    annexures: list[tuple[TenderFile, Annexure]]
    source: str = "rule"  # "ai" when Claude read the documents
    rule_fields: set[str] = field(default_factory=set)  # field keys the rules filled in an AI reading
    review: set[int] = field(default_factory=set)  # id() of AI hits whose quote isn't on the cited page


def _is_corrigendum(filename: str) -> bool:
    return bool(_CORRIGENDUM.search(filename))


def _apply_rules(per_file: list[tuple[TenderFile, list[PageText]]]) -> _Found:
    """Rules over every file (oldest first): lists are de-duplicated, and for each value the first
    hit wins, reading corrigenda first (newest first) so a revised EMD or date replaces the old."""
    found = _Found([], [], [], [])
    by_value_priority = [f for f in reversed(per_file) if _is_corrigendum(f[0].filename)]
    by_value_priority += [f for f in per_file if not _is_corrigendum(f[0].filename)]
    for tender_file, pages in by_value_priority:
        for hit in extract_fields(pages):
            if all(hit.key != existing.key for _, existing in found.fields):
                found.fields.append((tender_file, hit))
    seen: dict[str, set[str]] = {"required_document": set(), "eligibility": set(), "annexure": set()}

    def first(kind: str, text: str) -> bool:
        key = normalise(text)
        if key in seen[kind]:
            return False
        seen[kind].add(key)
        return True

    for tender_file, pages in per_file:
        found.requirements += [(tender_file, r) for r in extract_requirements(pages) if first("required_document", r.text)]
        found.criteria += [(tender_file, c) for c in extract_eligibility(pages) if first("eligibility", c.text)]
        found.annexures += [(tender_file, a) for a in extract_annexures(pages) if first("annexure", a.title)]
    return found


def _from_ai(reading: AiReading, per_file: list[tuple[TenderFile, list[PageText]]], rules: _Found) -> _Found:
    """Claude's reading in the rules' shapes. Items citing a document that doesn't exist are dropped;
    items whose quote isn't on the cited page are kept for review. Fields Claude didn't find come
    from the rules."""
    found = _Found([], [], [], [], source="ai")
    seen: set[tuple[str, str]] = set()

    def cited(kind: str, text: str, document: int, page: int, quote: str):
        if not 0 <= document < len(per_file) or not text.strip():
            return None
        key = (kind, normalise(text))
        if key in seen:
            return None
        seen.add(key)
        tender_file, pages = per_file[document]
        status, located = locate(quote, pages, page)
        return tender_file, status == "verified", quote.strip()[:SNIPPET_MAX], located if located is not None else page

    for f in reading.fields:
        value = parse_field(f.key, f.value)
        hit = cited("field", f.key, f.document, f.page, f.quote) if value is not None else None
        if hit:
            tender_file, verified, snippet, page = hit
            field_hit = FieldHit(f.key, value, page, snippet)
            found.fields.append((tender_file, field_hit))
            if not verified:
                found.review.add(id(field_hit))
    for tender_file, rule_hit in rules.fields:
        if all(rule_hit.key != existing.key for _, existing in found.fields):
            found.fields.append((tender_file, rule_hit))
            found.rule_fields.add(rule_hit.key)
    for r in reading.required_documents:
        if hit := cited("required_document", r.text, r.document, r.page, r.quote):
            tender_file, verified, snippet, page = hit
            text = r.text.strip()
            found.requirements.append(
                (tender_file, Requirement(text, doc_type_for(text), years_required(text), page, snippet, from_list=verified))
            )
    for c in reading.eligibility:
        if hit := cited("eligibility", c.text, c.document, c.page, c.quote):
            tender_file, verified, snippet, page = hit
            criterion = Criterion(c.text.strip(), page, snippet)
            found.criteria.append((tender_file, criterion))
            if not verified:
                found.review.add(id(criterion))
    for a in reading.annexures:
        if hit := cited("annexure", a.text, a.document, a.page, a.quote):
            tender_file, verified, snippet, page = hit
            annexure = Annexure(a.text.strip(), page, snippet)
            found.annexures.append((tender_file, annexure))
            if not verified:
                found.review.add(id(annexure))
    return found


async def _read_with_ai(
    session: AsyncSession, analysis: TenderAnalysis, per_file: list[tuple[TenderFile, list[PageText]]], rules: _Found
) -> tuple[_Found, dict | None, str | None]:
    """(found, the tender's AI reading summary, a note for the analysis message).

    The previous reading is reused when the documents, prompt and model are unchanged (no Claude call)."""
    if not ai_enabled() or not any(pages for _, pages in per_file):
        return rules, None, None
    tender = await session.get(Tender, analysis.tender_id)
    named = [(f.filename, pages) for f, pages in per_file]
    key = reading_key(named)
    cached = (tender.ai or {}).get("reading_cache") or {}
    reused = False
    try:
        async with ai_operation(session, "tender_reading", company_id=analysis.company_id, tender_id=analysis.tender_id,
                                user_id=analysis.requested_by):
            if cached.get("key") == key:
                try:
                    reading, cut, reused = AiReading.model_validate(cached["result"]), bool(cached.get("cut")), True
                    note_reuse(cached.get("model"))
                except (ValueError, KeyError):
                    reused = False
            if not reused:
                analysis.message = "Reading the documents with AI"
                await session.commit()
                reading, cut = await read_with_ai(named)
    except AiError as exc:
        return rules, None, f"AI reading failed ({exc}); the rules' reading is shown."
    model = cached.get("model") if reused else model_for("tender_reading")
    tender.ai = {**(tender.ai or {}), "reading_cache": {
        "key": key, "result": reading.model_dump(mode="json"), "cut": cut, "model": model,
    }}
    await session.flush()  # the caller reloads the tender row for update
    summary = {
        "summary": reading.summary, "risks": [r.text for r in reading.risks], "model": model,
        "at": now().isoformat(), "cut": cut, "reused": reused, "analysis": analysis_of(reading, per_file),
    }
    note = "The documents were too long: AI read the pages most likely to matter." if cut else None
    if reused:
        note = " ".join(x for x in (note, "Documents unchanged: the earlier AI reading was reused.") if x)
    return _from_ai(reading, per_file, rules), summary, note


async def _extract_and_finish(
    session: AsyncSession, store: FileStore, analysis: TenderAnalysis, tender: Tender,
    files: list[tuple[TenderFile, StoredFile]], texts: dict[uuid.UUID, DocumentText],
) -> None:
    per_file: list[tuple[TenderFile, list[PageText]]] = []
    ocr_pages = 0
    for tender_file, stored in files:
        doc_text = texts[stored.id]
        if not doc_text.text_key:
            continue
        pages = await load_pages(store, doc_text.text_key)
        ocr_pages += sum(p.method == "ocr" for p in pages)
        per_file.append((tender_file, [p for p in pages if p.method in ("text", "ocr")]))
    found = await asyncio.to_thread(_apply_rules, per_file)
    found, ai_summary, ai_note = await _read_with_ai(session, analysis, per_file, found)
    # The tender may have changed while the scans were read (status, a value typed in): work from
    # the row as it is now, locked until this commits.
    tender = await session.get(Tender, tender.id, populate_existing=True, with_for_update=True)

    stamp = now()
    current = list(
        await session.scalars(
            select(ExtractedItem).where(ExtractedItem.tender_id == tender.id, ExtractedItem.superseded_at.is_(None))
        )
    )
    superseded = [i for i in current if i.source in ("rule", "ai") and not i.user_edited and i.removed_at is None]
    for item in superseded:
        item.superseded_at = stamp
    # The team's work wins: their edited or added items, and items they removed, are not added again.
    owned = [i for i in current if i.removed_at is not None or i.source == "user" or i.user_edited]
    blocked_texts = {(i.kind, normalise(t)) for i in owned if i.kind != "field" for t in (i.text, i.origin_text) if t}
    blocked_fields = {i.field_key for i in owned if i.kind == "field" and i.field_key}
    choices = {
        normalise(i.origin_text or i.text): (i.checklist_choice, i.chosen_library_document_id)
        for i in superseded
        if i.kind == "required_document" and (i.checklist_choice != "auto" or i.chosen_library_document_id)
    }

    def item(tender_file: TenderFile, kind: str, text: str, page: int, snippet: str, *, source: str | None = None,
             hit: object = None, **extra) -> ExtractedItem:
        if hit is not None and id(hit) in found.review:
            extra["needs_review"] = True
        return ExtractedItem(
            company_id=tender.company_id, tender_id=tender.id, analysis_id=analysis.id, kind=kind, text=text,
            origin_text=text, tender_file_id=tender_file.id, page=page, snippet=snippet,
            source=source or found.source, **extra,
        )

    new_fields: dict[str, tuple[ExtractedItem, FieldHit]] = {}
    new_items: list[ExtractedItem] = []
    for tender_file, hit in found.fields:
        if hit.key not in blocked_fields:
            text = field_text(hit.key, hit.value)
            created = item(
                tender_file, "field", text, hit.page, hit.snippet, field_key=hit.key, value=field_value_json(hit.key, hit.value),
                source="rule" if hit.key in found.rule_fields else None, hit=hit,
            )
            new_fields[hit.key] = (created, hit)
            new_items.append(created)
    for tender_file, req in found.requirements:
        if ("required_document", normalise(req.text)) in blocked_texts:
            continue
        choice, chosen = choices.get(normalise(req.text), ("auto", None))
        new_items.append(
            item(
                tender_file, "required_document", req.text, req.page, req.snippet, doc_type=req.doc_type,
                years_required=req.years_required, needs_review=not req.from_list, checklist_choice=choice,
                chosen_library_document_id=chosen,
            )
        )
    for tender_file, criterion in found.criteria:
        if ("eligibility", normalise(criterion.text)) not in blocked_texts:
            new_items.append(item(tender_file, "eligibility", criterion.text, criterion.page, criterion.snippet, hit=criterion))
    for tender_file, annexure in found.annexures:
        if ("annexure", normalise(annexure.title)) not in blocked_texts:
            new_items.append(item(tender_file, "annexure", annexure.title, annexure.page, annexure.snippet, hit=annexure))
    session.add_all(new_items)
    await session.flush()

    # Fill empty tender fields. A value this job filled earlier is refreshed, unless the team has
    # changed it since; a value from the portal or the team is never overwritten.
    filled = dict((tender.raw or {}).get("filled_from_documents") or {})
    superseded_by_id = {str(i.id): i for i in superseded}
    for key, (created, hit) in new_fields.items():
        value = getattr(tender, key)
        previous = superseded_by_id.get(filled.get(key, ""))
        if value is None or (previous is not None and field_value_from_json(key, previous.value) == value):
            setattr(tender, key, hit.value)
            filled[key] = str(created.id)
        elif previous is not None:
            filled.pop(key, None)
    tender.raw = {**(tender.raw or {}), "filled_from_documents": filled}
    if ai_summary is not None:
        tender.ai = {**(tender.ai or {}), "reading": ai_summary}

    counts = {
        "values": len(found.fields), "required_documents": len(found.requirements),
        "eligibility": len(found.criteria), "annexures": len(found.annexures),
    }
    analysis.status, analysis.step, analysis.finished_at = "done", None, now()
    analysis.message = (
        f"Read {len(per_file)} files ({ocr_pages} pages by OCR). Found {counts['values']} values, "
        f"{counts['required_documents']} required documents, {counts['eligibility']} eligibility criteria, "
        f"{counts['annexures']} annexures."
        + (" Read with AI." if found.source == "ai" else "")
        + (f" {ai_note}" if ai_note else "")
    )
    if tender.status == "documents_received":
        previous_status = await tenders.change_status(session, tender, "analysed")
        await log_activity(
            session, company_id=tender.company_id, user_id=analysis.requested_by, action="tender.status_changed",
            entity_type="tender", entity_id=tender.id, details={"from": previous_status, "to": "analysed"},
        )
    await log_activity(
        session, company_id=tender.company_id, user_id=analysis.requested_by, action="tender.documents_read",
        entity_type="tender", entity_id=tender.id, details={"analysis_id": str(analysis.id), **counts},
    )
    await queue_indexing(session, tender)  # chunk vectors for the assistant's search
    await queue_preparing(session, tender)  # draft the bid documents the tender calls for
    await session.commit()
