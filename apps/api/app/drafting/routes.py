"""Bid documents: the letters, declarations and forms a bid needs, drafted from the company profile and the tender.

For a tender the app offers the templates its annexures and required documents call for (plus those almost every
tender needs) and the tender's own forms (annexures found when its documents were read). "Prepare all" drafts them
all at once; each draft can be edited, marked final and downloaded as PDF (letterhead, signature and seal included
when the library has them) or Word. The bid pack is one ZIP of every draft as PDF and every document the checklist
matched from the library, ready to upload to the portal.
"""

import hashlib
import io
import json
import logging
import posixpath
import re
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import log_activity
from app.ai.bid_response import BidResponseIn, draft_bid_response
from app.ai.client import AI_OFF, AiError, ai_enabled, ai_operation, note_reuse
from app.ai.company_knowledge import company_knowledge
from app.auth.deps import CurrentUser, SessionDep
from app.company.routes import _get_or_create
from app.annexures.read import form_pages
from app.drafting.ai_blanks import live_fills
from app.drafting.ai_draft import analyse_form, fill_form_with_ai
from app.drafting.fill import BLANK, build_context, fill_form_text, fill_template, suggest_templates
from app.drafting.render import Images, parse, safe_filename, to_docx, to_pdf
from app.drafting.templates import BY_KEY, TEMPLATES
from app.files.routes import StoreDep
from app.files.store import FileStore, FileStoreError
from app.models import BidDocument, CompanyProfile, DocumentText, ExtractedItem, LibraryDocument, StoredFile, Tender, TenderFile
from app.reading.checklist import build_checklist
from app.reading.queries import live_items, tender_or_404
from app.reading.texts import load_pages

log = logging.getLogger(__name__)
router = APIRouter(tags=["drafting"])

IMAGE_TYPES = {"letterhead": "Letterhead", "signature": "Signature", "seal": "Company seal"}
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg")
FORM_MAX_PAGES = 3
FORM_MAX_CHARS = 12_000


class TemplateOut(BaseModel):
    key: str
    title: str
    category: str
    description: str


class BidDocumentOut(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID | None
    template_key: str | None
    source: str
    title: str
    body: str
    missing: list[str]
    blanks: int
    status: str
    extracted_item_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    ai_fills: list[dict] = []  # blanks Claude filled, each with its source: for a person to check


class SuggestionOut(BaseModel):
    template_key: str
    title: str
    category: str
    reason: str
    drafted: bool


class FormOut(BaseModel):
    extracted_item_id: uuid.UUID
    title: str
    page: int | None
    filename: str | None
    drafted: bool
    annexure_id: uuid.UUID | None = None  # the annexure this form is filled through


class BidDocumentsOut(BaseModel):
    drafts: list[BidDocumentOut]
    suggestions: list[SuggestionOut]
    forms: list[FormOut]
    images: dict[str, bool]
    ai: bool


class CreateIn(BaseModel):
    template_key: str | None = None
    extracted_item_id: uuid.UUID | None = None


class PatchIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=200_000)
    status: Literal["draft", "final"] | None = None


def _out(doc: BidDocument) -> BidDocumentOut:
    return BidDocumentOut(
        id=doc.id, tender_id=doc.tender_id, template_key=doc.template_key, source=doc.source, title=doc.title, body=doc.body,
        missing=list(doc.missing or []), blanks=doc.body.count(BLANK), status=doc.status, extracted_item_id=doc.extracted_item_id,
        created_at=doc.created_at, updated_at=doc.updated_at,
        ai_fills=live_fills(doc.body, doc.ai_fills) if doc.status != "final" else [],
    )


async def fill_blanks_with_ai(session: AsyncSession, store: FileStore, doc: BidDocument, user_id: uuid.UUID | None) -> int:
    """Let Claude complete the document's blanks from the tender's documents and the company's records; keeps only
    what it can trace (app/drafting/ai_blanks.py). Returns how many it filled. AiError when Claude can't answer."""
    from app.ai.context import tender_pages
    from app.drafting.ai_blanks import fill_blanks

    if BLANK not in doc.body:
        return 0
    tender = await session.get(Tender, doc.tender_id) if doc.tender_id else None
    profile = await _profile(session, doc.company_id)
    ctx = build_context(profile, tender)
    knowledge = await company_knowledge(session, doc.company_id, closing_at=tender.closing_at if tender else None)
    files = [(f.filename, pages) for f, pages in await tender_pages(session, store, tender)] if tender else []
    async with ai_operation(session, "blank_fill", company_id=doc.company_id, tender_id=doc.tender_id, user_id=user_id):
        body, fills = await fill_blanks(doc.body, files, ctx, knowledge)
    if fills:
        doc.body = body
        doc.ai_fills = [*live_fills(body, doc.ai_fills), *fills]
        if BLANK not in body:
            doc.missing = []
    return len(fills)


async def _profile(session: AsyncSession, company_id: uuid.UUID) -> CompanyProfile:
    profile, _ = await _get_or_create(session, company_id)
    return profile


async def _drafts(session: AsyncSession, company_id: uuid.UUID, tender_id: uuid.UUID | None) -> list[BidDocument]:
    where = BidDocument.tender_id == tender_id if tender_id else BidDocument.tender_id.is_(None)
    return list(
        await session.scalars(
            select(BidDocument)
            .where(BidDocument.company_id == company_id, BidDocument.removed_at.is_(None), where)
            .order_by(BidDocument.created_at, BidDocument.title)
        )
    )


async def _draft_or_404(session: AsyncSession, company_id: uuid.UUID, doc_id: uuid.UUID) -> BidDocument:
    doc = await session.get(BidDocument, doc_id)
    if doc is None or doc.company_id != company_id or doc.removed_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "bid document not found")
    return doc


def director_signature_ids(profile: CompanyProfile | None) -> set[str]:
    """Library signatures that belong to a director (the rest are the profile signatory's)."""
    return {str(d["signature_document_id"]) for d in (profile.directors if profile else None) or []
            if isinstance(d, dict) and d.get("signature_document_id")}


async def library_images(
    session: AsyncSession, store: FileStore, company_id: uuid.UUID, load: bool = True, signer: dict | None = None,
) -> tuple[Images, dict[str, bool]]:
    """The newest Letterhead and Company seal images in the library, and the signature of whoever signs: `signer`, a
    director (their own Library signature, or none), else the profile signatory (the newest Signature image that is
    not a director's)."""
    images, present = Images(), {}
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == company_id))
    theirs = director_signature_ids(profile)
    for attr, doc_type in IMAGE_TYPES.items():
        row = (
            await session.execute(
                select(LibraryDocument, StoredFile)
                .join(StoredFile, StoredFile.id == LibraryDocument.stored_file_id)
                .where(LibraryDocument.company_id == company_id, LibraryDocument.removed_at.is_(None), LibraryDocument.doc_type == doc_type)
                .order_by(LibraryDocument.created_at.desc())
            )
        ).all()
        candidates = [(d, s) for d, s in row if d.filename.lower().endswith(IMAGE_EXTENSIONS)]
        if attr == "signature":
            if signer is not None:
                wanted = str(signer.get("signature_document_id") or "")
                candidates = [(d, s) for d, s in candidates if wanted and str(d.id) == wanted]
            else:
                candidates = [(d, s) for d, s in candidates if str(d.id) not in theirs]
        chosen = next(iter(candidates), None)
        present[attr] = chosen is not None
        if chosen and load:
            try:
                setattr(images, attr, await store.get(chosen[1].storage_key))
            except FileStoreError:
                present[attr] = False
    return images, present


async def _tender_texts(session: AsyncSession, tender: Tender) -> tuple[list[ExtractedItem], list[str]]:
    items = await live_items(session, tender, ExtractedItem.kind.in_(("annexure", "required_document", "eligibility")))
    return [i for i in items if i.kind == "annexure"], [i.text for i in items] + list(tender.expected_documents or [])


def _covered_by_forms(template_key: str, forms: list[ExtractedItem]) -> bool:
    """A template the tender provides its own form for is left to that form."""
    words = BY_KEY[template_key].keywords
    return any(any(k in (f.text or "").lower() for k in words) for f in forms)


async def _form_text(session: AsyncSession, store: FileStore, item: ExtractedItem, forms: list[ExtractedItem]) -> tuple[str, str | None]:
    """The form's text: its page and the next ones, up to the next form or FORM_MAX_PAGES pages."""
    if not item.tender_file_id or not item.page:
        return item.snippet or item.text, None
    row = (
        await session.execute(
            select(TenderFile, DocumentText)
            .join(DocumentText, DocumentText.stored_file_id == TenderFile.stored_file_id)
            .where(TenderFile.id == item.tender_file_id, DocumentText.company_id == item.company_id)
        )
    ).first()
    if row is None or not row[1].text_key:
        return item.snippet or item.text, row[0].filename if row else None
    pages = await load_pages(store, row[1].text_key)
    next_form = min((f.page for f in forms if f.tender_file_id == item.tender_file_id and f.page and f.page > item.page), default=None)
    text = "\n".join(p.text for p in form_pages(pages, item.page, next_form, FORM_MAX_PAGES))
    return text[:FORM_MAX_CHARS], row[0].filename


def _form_markup(title: str, filled: str, filename: str | None, page: int | None) -> str:
    source = f"Copied from {filename}, page {page}." if filename else "Copied from the tender."
    lines = [f"# {title}", "", f"({source} Check it against the tender and complete the blanks before signing.)", ""]
    for line in filled.split("\n"):
        line = line.rstrip()
        # Keep the form's lines; turn long runs of dots or underscores into the standard blank.
        lines.append(re.sub(r"(?:_{4,}|\.{6,}|…{3,})", BLANK, line))
    lines += ["", "[[signature]]"]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


async def _create_from_template(session, company_id: uuid.UUID, user_id: uuid.UUID | None, tender: Tender | None, key: str, ctx) -> BidDocument:
    template = BY_KEY.get(key)
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "template not found")
    body, missing = fill_template(template.body, ctx)
    doc = BidDocument(
        company_id=company_id, tender_id=tender.id if tender else None, template_key=key, source="template",
        title=template.title, body=body, missing=missing, created_by=user_id,
    )
    session.add(doc)
    return doc


async def _create_from_form(session, store, company_id: uuid.UUID, user_id: uuid.UUID | None, tender: Tender, item: ExtractedItem, forms, ctx) -> tuple[BidDocument, str | None]:
    text, filename = await _form_text(session, store, item, forms)
    title = (item.text or "Tender form").strip()[:200]
    note = None
    if ai_enabled() and text.strip():
        try:
            async with ai_operation(session, "form_fill", company_id=company_id, tender_id=tender.id, user_id=user_id):
                filled = await fill_form_with_ai(title, text, ctx)
            doc = BidDocument(
                company_id=company_id, tender_id=tender.id, source="ai", title=filled.title.strip()[:300] or title,
                body=filled.body, missing=filled.missing[:30], extracted_item_id=item.id, created_by=user_id,
            )
            session.add(doc)
            return doc, None
        except AiError as exc:
            note = f"AI drafting was skipped ({exc}); the form was copied and filled by the rules."
    filled_text, _ = fill_form_text(text, ctx)
    body = _form_markup(title, filled_text, filename, item.page)
    doc = BidDocument(
        company_id=company_id, tender_id=tender.id, source="tender_form", title=title, body=body,
        missing=[], extracted_item_id=item.id, created_by=user_id,
    )
    session.add(doc)
    return doc, note


# --- routes ----------------------------------------------------------------------------------------


def _require_ai() -> None:
    if not ai_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, AI_OFF)


@router.post("/tenders/{tender_id}/forms/{item_id}/analysis")
async def analyse_tender_form(tender_id: uuid.UUID, item_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep,
                              force: bool = False) -> dict:
    """Field-by-field analysis of one of the tender's forms (annexures): what each field asks, the suggested answer
    with its sources, and what needs a person. Reused while the form text and the company's records are unchanged."""
    _require_ai()
    tender = await tender_or_404(session, user.company_id, tender_id)
    forms, _ = await _tender_texts(session, tender)
    item = next((f for f in forms if f.id == item_id), None)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "form not found in this tender")
    text, filename = await _form_text(session, store, item, forms)
    ctx = build_context(await _profile(session, user.company_id), tender)
    knowledge = await company_knowledge(session, user.company_id, closing_at=tender.closing_at)
    key = hashlib.sha256(json.dumps([text, ctx, knowledge], sort_keys=True, default=str).encode()).hexdigest()
    stored = ((tender.ai or {}).get("annexure_analysis") or {}).get(str(item.id)) or {}
    try:
        async with ai_operation(session, "annexure_analysis", company_id=user.company_id, tender_id=tender.id, user_id=user.id):
            if not force and stored.get("key") == key:
                note_reuse()
                result = {**stored["result"], "reused": True}
            else:
                result = await analyse_form((item.text or "Tender form").strip()[:200], text, ctx, knowledge)
                result.update(source={"file_name": filename, "page": item.page, "extracted_item_id": str(item.id)})
                done = dict((tender.ai or {}).get("annexure_analysis") or {})
                done[str(item.id)] = {"key": key, "result": result}
                tender.ai = {**(tender.ai or {}), "annexure_analysis": done}
    except AiError as exc:
        await session.commit()  # keep the usage record
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    await session.commit()
    return result


@router.post("/tenders/{tender_id}/bid-response", status_code=status.HTTP_201_CREATED)
async def create_bid_response(tender_id: uuid.UUID, body: BidResponseIn, user: CurrentUser, session: SessionDep) -> dict:
    """Draft narrative sections of the bid (technical approach, methodology, experience, ...) from the tender and the
    company's records, as a new bid document; every paragraph's sources are returned with it."""
    _require_ai()
    tender = await tender_or_404(session, user.company_id, tender_id)
    ctx = build_context(await _profile(session, user.company_id), tender)
    try:
        async with ai_operation(session, "bid_response", company_id=user.company_id, tender_id=tender.id, user_id=user.id):
            ai, text, inputs, evidence = await draft_bid_response(session, tender, body, ctx)
    except AiError as exc:
        await session.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    doc = BidDocument(company_id=user.company_id, tender_id=tender.id, source="ai", title=(ai.title.strip() or "Technical bid")[:300],
                      body=text, missing=inputs, created_by=user.id)
    session.add(doc)
    await session.flush()
    responses = dict((tender.ai or {}).get("bid_responses") or {})
    responses[str(doc.id)] = {"sections": list(body.sections), "evidence": evidence}
    tender.ai = {**(tender.ai or {}), "bid_responses": responses}
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.created",
                       entity_type="bid_document", entity_id=doc.id, details={"tender_id": str(tender.id), "source": "ai_response"})
    await session.commit()
    await session.refresh(doc)
    return {"document": _out(doc).model_dump(mode="json"), "evidence": evidence, "inputs_needed": inputs}


@router.get("/templates", response_model=list[TemplateOut])
async def list_templates(user: CurrentUser) -> list[TemplateOut]:
    return [TemplateOut(key=t.key, title=t.title, category=t.category, description=t.description) for t in TEMPLATES]


@router.get("/tenders/{tender_id}/bid-documents", response_model=BidDocumentsOut)
async def tender_bid_documents(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> BidDocumentsOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    drafts = await _drafts(session, user.company_id, tender.id)
    forms, texts = await _tender_texts(session, tender)
    drafted_templates = {d.template_key for d in drafts if d.template_key}
    drafted_forms = {d.extracted_item_id for d in drafts if d.extracted_item_id}
    suggestions = [
        SuggestionOut(template_key=k, title=BY_KEY[k].title, category=BY_KEY[k].category, reason=why, drafted=k in drafted_templates)
        for k, why in suggest_templates(texts) if not _covered_by_forms(k, forms)
    ]
    names = {
        f.id: f.filename
        for f in await session.scalars(select(TenderFile).where(TenderFile.id.in_([i.tender_file_id for i in forms if i.tender_file_id])))
    } if forms else {}
    annexures = await _annexures_by_item(session, tender)
    form_out = [
        FormOut(extracted_item_id=i.id, title=i.text, page=i.page, filename=names.get(i.tender_file_id),
                drafted=i.id in drafted_forms or i.id in annexures, annexure_id=annexures[i.id].id if i.id in annexures else None)
        for i in forms
    ]
    _, present = await library_images(session, store, user.company_id, load=False)
    return BidDocumentsOut(drafts=[_out(d) for d in drafts], suggestions=suggestions, forms=form_out, images=present, ai=ai_enabled())


@router.post("/tenders/{tender_id}/bid-documents", response_model=BidDocumentOut, status_code=status.HTTP_201_CREATED)
async def create_bid_document(tender_id: uuid.UUID, body: CreateIn, user: CurrentUser, session: SessionDep, store: StoreDep) -> BidDocumentOut:
    tender = await tender_or_404(session, user.company_id, tender_id)
    if bool(body.template_key) == bool(body.extracted_item_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give either template_key or extracted_item_id")
    ctx = build_context(await _profile(session, user.company_id), tender)
    if body.template_key:
        doc = await _create_from_template(session, user.company_id, user.id, tender, body.template_key, ctx)
    else:
        forms, _ = await _tender_texts(session, tender)
        item = next((f for f in forms if f.id == body.extracted_item_id), None)
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "form not found in this tender")
        doc, _ = await _create_from_form(session, store, user.company_id, user.id, tender, item, forms, ctx)
    await session.flush()
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.created",
                       entity_type="bid_document", entity_id=doc.id, details={"tender_id": str(tender.id), "source": doc.source})
    await session.commit()
    await session.refresh(doc)
    return _out(doc)


async def _annexures_by_item(session: AsyncSession, tender: Tender) -> dict:
    from app.models import Annexure

    rows = await session.scalars(
        select(Annexure).where(Annexure.tender_id == tender.id, Annexure.company_id == tender.company_id,
                               Annexure.removed_at.is_(None), Annexure.extracted_item_id.is_not(None))
    )
    return {a.extracted_item_id: a for a in rows}


async def prepare_bid_documents(
    session: AsyncSession, store: FileStore, tender: Tender, user_id: uuid.UUID | None, fill_with_ai: bool = False,
) -> int:
    """Draft every suggested template, and start the annexure workflow for every form of the tender that has
    neither an annexure nor a draft yet. Returns how many. Drafts already there are left as they are. Flushes;
    the caller commits."""
    from app.annexures.routes import annexure_for_item

    drafts = await _drafts(session, tender.company_id, tender.id)
    forms, texts = await _tender_texts(session, tender)
    ctx = build_context(await _profile(session, tender.company_id), tender)
    have_templates = {d.template_key for d in drafts if d.template_key}
    created = 0
    for item in forms:  # an older draft of the form is replaced by the annexure's document in the bid pack
        _, new = await annexure_for_item(session, item, user_id)
        created += int(new)
    new_docs = []
    for key, _ in suggest_templates(texts):
        if key not in have_templates and not _covered_by_forms(key, forms):
            new_docs.append(await _create_from_template(session, tender.company_id, user_id, tender, key, ctx))
            created += 1
    await session.flush()
    if fill_with_ai and ai_enabled():
        for doc in new_docs:  # what the profile and the tender's fields don't hold, Claude may find in the documents
            try:
                await fill_blanks_with_ai(session, store, doc, user_id)
            except AiError as exc:
                log.warning("blank fill skipped for %s: %s", doc.id, exc)
    if created:
        await log_activity(session, company_id=tender.company_id, user_id=user_id, action="bid_document.prepared",
                           entity_type="tender", entity_id=tender.id, details={"created": created, "automatic": user_id is None})
    return created


@router.post("/tenders/{tender_id}/bid-documents/prepare", response_model=BidDocumentsOut)
async def prepare_all(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> BidDocumentsOut:
    """Draft every suggested template and every form of the tender that isn't drafted yet."""
    tender = await tender_or_404(session, user.company_id, tender_id)
    await prepare_bid_documents(session, store, tender, user.id)
    await session.commit()
    return await tender_bid_documents(tender_id, user, session, store)


@router.get("/bid-documents", response_model=list[BidDocumentOut])
async def standalone_documents(user: CurrentUser, session: SessionDep) -> list[BidDocumentOut]:
    """Documents drafted outside any tender (from the template library)."""
    return [_out(d) for d in await _drafts(session, user.company_id, None)]


@router.post("/bid-documents", response_model=BidDocumentOut, status_code=status.HTTP_201_CREATED)
async def create_standalone(body: CreateIn, user: CurrentUser, session: SessionDep) -> BidDocumentOut:
    if not body.template_key:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "template_key is required")
    ctx = build_context(await _profile(session, user.company_id), None)
    doc = await _create_from_template(session, user.company_id, user.id, None, body.template_key, ctx)
    await session.commit()
    await session.refresh(doc)
    return _out(doc)


@router.get("/bid-documents/{doc_id}", response_model=BidDocumentOut)
async def get_bid_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> BidDocumentOut:
    return _out(await _draft_or_404(session, user.company_id, doc_id))


@router.patch("/bid-documents/{doc_id}", response_model=BidDocumentOut)
async def update_bid_document(doc_id: uuid.UUID, body: PatchIn, user: CurrentUser, session: SessionDep) -> BidDocumentOut:
    doc = await _draft_or_404(session, user.company_id, doc_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(doc, field, value.strip() if field == "title" else value)
    if "body" in changes:  # a fill the person edited away is theirs now
        doc.ai_fills = live_fills(doc.body, doc.ai_fills)
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.updated",
                       entity_type="bid_document", entity_id=doc.id, details={"fields": sorted(changes)})
    await session.commit()
    await session.refresh(doc)
    return _out(doc)


@router.post("/bid-documents/{doc_id}/fill-blanks", response_model=BidDocumentOut)
async def fill_blanks_route(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> BidDocumentOut:
    """Claude completes the blanks it can trace to the tender's documents or the company's records; the rest stay
    blank. Each fill comes back in `ai_fills` with its source, for a person to check before marking the draft final."""
    doc = await _draft_or_404(session, user.company_id, doc_id)
    if not ai_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, AI_OFF)
    if doc.status == "final":
        raise HTTPException(status.HTTP_409_CONFLICT, "the document is marked final: set it back to draft to change it")
    try:
        filled = await fill_blanks_with_ai(session, store, doc, user.id)
    except AiError as exc:
        await session.commit()  # keep the usage row
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.ai_filled",
                       entity_type="bid_document", entity_id=doc.id, details={"filled": filled})
    await session.commit()
    await session.refresh(doc)
    return _out(doc)


@router.post("/bid-documents/{doc_id}/refill", response_model=BidDocumentOut)
async def refill_bid_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> BidDocumentOut:
    """Draft it again from its template or form, with the profile as it is now (replaces the text)."""
    doc = await _draft_or_404(session, user.company_id, doc_id)
    tender = await session.get(Tender, doc.tender_id) if doc.tender_id else None
    ctx = build_context(await _profile(session, user.company_id), tender)
    doc.ai_fills = []
    if doc.template_key:
        doc.body, doc.missing = fill_template(BY_KEY[doc.template_key].body, ctx)
    elif doc.source == "annexure":
        from app.annexures.jobs import request_processing
        from app.models import Annexure

        annexure = await session.scalar(select(Annexure).where(Annexure.bid_document_id == doc.id))
        if annexure is None or annexure.removed_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "the annexure this was filled from is no longer there")
        await request_processing(session, annexure, "match")  # the profile may have changed: match and fill again
    elif doc.extracted_item_id and tender is not None:
        forms, _ = await _tender_texts(session, tender)
        item = next((f for f in forms if f.id == doc.extracted_item_id), None)
        if item is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "the tender form this was drafted from is no longer there")
        fresh, _ = await _create_from_form(session, store, user.company_id, user.id, tender, item, forms, ctx)
        doc.body, doc.missing, doc.source = fresh.body, fresh.missing, fresh.source
        session.expunge(fresh)
    doc.status = "draft"
    await session.commit()
    await session.refresh(doc)
    return _out(doc)


@router.delete("/bid-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_bid_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    doc = await _draft_or_404(session, user.company_id, doc_id)
    doc.removed_at = datetime.now(UTC)
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.removed",
                       entity_type="bid_document", entity_id=doc.id, details={"title": doc.title})
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def render_bid_document(session, store, company_id: uuid.UUID, doc: BidDocument, fmt: str) -> bytes:
    """A draft as PDF or Word. An annexure's document signs with the signatory chosen for it and starts with a
    "Before submitting" box listing what a person still has to do."""
    profile = await _profile(session, company_id)
    tender = await session.get(Tender, doc.tender_id) if doc.tender_id else None
    ctx = build_context(profile, tender)
    review = None
    signer: dict | None = None
    if doc.source == "annexure":
        from app.annexures.fill import review_lines
        from app.annexures.match import build_match_context
        from app.models import Annexure

        annexure = await session.scalar(select(Annexure).where(Annexure.bid_document_id == doc.id))
        if annexure is not None:
            chosen = build_match_context(profile, tender, annexure.signatory)
            ctx["signatory.name"], ctx["signatory.designation"] = chosen.get("signatory.name"), chosen.get("signatory.designation")
            review = review_lines(annexure, doc) or None
            if (annexure.signatory or {}).get("kind") == "director":
                from app.annexures.match import _chosen_director

                # The director's own signature, or none: the profile signatory's must never sign for them.
                signer = _chosen_director(list(profile.directors or []), annexure.signatory) or {}
    images, _ = await library_images(session, store, company_id, signer=signer)
    letterhead = BY_KEY[doc.template_key].letterhead if doc.template_key in BY_KEY else True
    blocks = parse(doc.body)
    render = to_pdf if fmt == "pdf" else to_docx
    return render(blocks, ctx, list(profile.turnover or []), images, letterhead, review)


async def _render(session, store, user, doc: BidDocument, fmt: str) -> bytes:
    return await render_bid_document(session, store, user.company_id, doc, fmt)


_MEDIA = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


@router.get("/bid-documents/{doc_id}/file")
async def download_bid_document(
    doc_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep,
    format: Literal["pdf", "docx"] = Query(default="pdf"),
) -> Response:
    doc = await _draft_or_404(session, user.company_id, doc_id)
    data = await _render(session, store, user, doc, format)
    name = safe_filename(doc.title, format)
    return Response(content=data, media_type=_MEDIA[format], headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/tenders/{tender_id}/bid-pack")
async def bid_pack(tender_id: uuid.UUID, user: CurrentUser, session: SessionDep, store: StoreDep) -> Response:
    """One ZIP: every draft as PDF, every library document the checklist matched, and a list of what's missing."""
    tender = await tender_or_404(session, user.company_id, tender_id)
    drafts = await _drafts(session, user.company_id, tender.id)
    # A form filled through the annexure workflow replaces any older draft of the same form.
    filled = {d.extracted_item_id for d in drafts if d.source == "annexure" and d.extracted_item_id}
    drafts = [d for d in drafts if d.source == "annexure" or d.extracted_item_id not in filled]
    from app.models import Annexure

    annexures = list(await session.scalars(
        select(Annexure).where(Annexure.tender_id == tender.id, Annexure.company_id == user.company_id,
                               Annexure.removed_at.is_(None), Annexure.bid_document_id.is_not(None))
        .order_by(Annexure.created_at)
    ))
    checklist = await build_checklist(session, tender)
    buffer = io.BytesIO()
    readme = [f"Bid pack for: {tender.title}", f"Tender: {tender.reference_no or ''} ({tender.portal_ref})", ""]
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        readme.append("FORMS (drafted by the app; sign and stamp where needed):")
        for n, doc in enumerate(drafts, start=1):
            name = f"1-forms/{n:02d} {safe_filename(doc.title, 'pdf')}"
            zf.writestr(name, await _render(session, store, user, doc, "pdf"))
            blanks = doc.body.count(BLANK)
            readme.append(f"  {name}" + (f"   <- {blanks} blank(s) to fill" if blanks else "") + ("" if doc.status == "final" else "   (draft)"))
        added: set[uuid.UUID] = set()
        attached = []
        for annexure in annexures:
            for item in annexure.items or []:
                if item.get("kind") != "attachment" or not item.get("library_document_id"):
                    continue
                library_doc = await session.get(LibraryDocument, uuid.UUID(item["library_document_id"]))
                if library_doc is None or library_doc.company_id != user.company_id or library_doc.removed_at is not None:
                    continue
                if library_doc.id in added:
                    continue
                stored = await session.get(StoredFile, library_doc.stored_file_id)
                try:
                    data = await store.get(stored.storage_key) if stored else None
                except FileStoreError:
                    data = None
                if data is None:
                    readme.append(f"  (could not fetch {library_doc.title})")
                    continue
                ext = posixpath.splitext(stored.original_name)[1].lower() or ".pdf"
                name = f"Attachments/{safe_filename(f'{library_doc.doc_type} - {library_doc.title}', ext.lstrip('.'))}"
                zf.writestr(name, data)
                added.add(library_doc.id)
                attached.append(f"  {name}   (for: {annexure.title[:60]} — {item.get('label', '')[:60]})")
        if attached:
            readme += ["", "ATTACHMENTS the annexures ask for (from the company library):", *attached]
        readme += ["", "DOCUMENTS from the company library:"]
        n = 0
        for entry in checklist.entries:
            if entry.status != "present" or entry.document is None or entry.document.id in added:
                continue
            stored = await session.get(StoredFile, entry.document.stored_file_id)
            if stored is None:
                continue
            try:
                data = await store.get(stored.storage_key)
            except FileStoreError:
                readme.append(f"  (could not fetch {entry.document.title})")
                continue
            n += 1
            ext = posixpath.splitext(stored.original_name)[1].lower() or ".pdf"
            name = f"2-documents/{n:02d} {safe_filename(f'{entry.document.doc_type} - {entry.document.title}', ext.lstrip('.'))}"
            zf.writestr(name, data)
            added.add(entry.document.id)
            readme.append(f"  {name}   (for: {entry.item.text[:90]})")
        missing = [e for e in checklist.entries if e.status == "missing"]
        if missing:
            readme += ["", "NOT IN THE LIBRARY (add the document, or check the drafted form named):"]
            readme += [f"  - {e.item.text[:120]}" + (f"   -> drafted: {e.draft.title}" if e.draft else "") for e in missing]
        zf.writestr("README.txt", "\r\n".join(readme) + "\r\n")
    await log_activity(session, company_id=user.company_id, user_id=user.id, action="bid_document.pack_downloaded",
                       entity_type="tender", entity_id=tender.id, details={"forms": len(drafts), "documents": len(added)})
    await session.commit()
    name = safe_filename(f"Bid pack {tender.portal_ref}", "zip")
    return Response(content=buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})
