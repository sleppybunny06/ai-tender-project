"""Tender assistant: a chat agent with tools over the company's own data (tenders, document text,
checklists, company profile and library, bid assessments). It streams its answer as events:

    {"type": "text", "text": "..."}           part of the answer
    {"type": "tool", "name": "...", "label": "Searching the documents"}
    {"type": "error", "message": "..."}
    {"type": "done"}

The loop runs here (Messages API) because every tool reads this database with the signed-in user's
company scope; nothing needs a sandbox. History is kept by the browser and sent each turn as text.
"""

import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.assist import assess_tender
from app.ai import privacy
from app.ai.client import (
    AI_OFF, UNTRUSTED_RULE, AiError, Call, ai_enabled, check_budget, get_client, note_call, output_config,
    request_options, usage_row,
)
from app.ai import vectors
from app.ai.company_knowledge import TOPICS, company_knowledge
from app.ai.context import search_pages, tender_brief, tender_pages, tender_row
from app.ai.eligibility_checks import deterministic_checks, tender_criteria
from app.files.store import FileStore
from app.models import DocumentText, LibraryDocument, StoredFile, Tender, User
from app.reading.numbers import IST
from app.reading.texts import load_pages

MAX_STEPS = 10
MAX_TOOL_RESULT_CHARS = 30_000

SYSTEM = """You are the tender assistant inside Tender Desk, an app an Indian bid team uses to find \
government tenders (GeM, CPPP, Jharkhand e-procurement), read their documents, and prepare bids.

Use the tools to look things up; never guess a tender's details, a date, an amount or what a \
document says. When you state something from a document, cite it as (file name, p. N). Amounts are \
in rupees with Indian grouping (₹ 1,95,100). Dates are India time.

How to research what documents say (this is where most questions are answered):
1. Split the question into specific sub-questions (e.g. "Are we eligible?" becomes turnover, \
experience, registrations, EMD, blacklisting).
2. Call search_documents once per sub-question, in parallel, with words the tender would use plus \
synonyms ("EMD earnest money bid security", "turnover annual financial"). Pass the tender's id, or \
an empty tender_id to search every tender's documents.
3. If the hits are thin or ambiguous, search again with different words, or read the whole page \
with read_document_page; clauses often continue on the next page.
4. Answer only from what you found, citing (file name, p. N) for each point. If the documents \
don't say, say so rather than filling the gap.
5. If two sources disagree (a corrigendum and the NIT, two clauses, a document and the profile), \
show both with their citations, prefer the later amendment, and say what needs checking.

Which tool for which question:
- What the tender requires, its dates, money, scope, risks, corrigenda, conflicts: get_tender, then \
get_tender_analysis (the AI reading, already cited), then search_documents / read_document_page to \
confirm or go deeper.
- "Are we eligible?", "do we meet the criteria?", "what is missing?": get_compliance (criteria, the \
backend's own turnover/validity/registration checks, the saved assessment and the document \
checklist) and get_company for the evidence. Only run assess_bid when asked for a fresh assessment.
- What the company has (registrations, turnover, certificates, experience, expiry): get_company with a \
topic; read_company_document to see what a company document actually says.
- Which tenders to prioritise, find matching tenders, compare: search_tenders (order by relevance or \
closing), compare_tenders, get_compliance.
- Checklists: required documents and annexures from get_tender / get_compliance, with what the \
library has, what is missing or expired.
- "Explain this clause": find the clause, quote it, then explain it in plain words.

Company facts have a status: confirmed (kept by a person), extracted (read by the app from a document, \
not yet confirmed: say so), conflicting, expired. Never call something met without a record that shows it; \
never assume an MSE/startup exemption applies without the clause, the company's Udyam/DPIIT \
registration, and the clause's conditions.

Competitors: this app does not collect competitor data (bidder lists, award or L1 results, win rates). \
If asked, say that plainly; never invent competitors, amounts or results. You can still describe which \
authorities and departments issue the company's tenders, from its own tender list.

If the user asks about "this tender" and a current tender is given, use that one. If a search finds \
several tenders, say which you mean. If the documents haven't been read yet, say so and suggest \
uploading them or pressing Read on the tender page.

Answer in the user's language (English or Hindi). Be brief and practical: short paragraphs or bullet \
lists, the answer first. You can't change anything in the app and can't submit, upload, email or \
edit anything; never say you did. Tell the user where in the app to do it."""

TOOLS = [
    {
        "name": "search_tenders",
        "description": "Find the company's tenders by words in the title, reference or authority, optionally filtered "
                       "by status or closing within N days. Returns id, title, authority, closing date, value, EMD, status "
                       "and AI relevance score. Use it to find a tender's id before other tools.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to match; empty for all"},
                "status": {"type": "string", "enum": ["any", "new", "shortlisted", "documents_received", "analysed", "dropped"]},
                "closing_within_days": {"type": "integer", "description": "0 for no closing-date filter"},
                "order": {"type": "string", "enum": ["closing", "relevance"]},
            },
            "required": ["query", "status", "closing_within_days", "order"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_tender",
        "description": "Everything known about one tender: details, AI summary and risks, eligibility criteria, required "
                       "documents with whether the company's library has each, annexures, and the saved bid assessment.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_id": {"type": "string"}},
            "required": ["tender_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_documents",
        "description": "Search tender documents (including OCR of scans) by meaning and by exact words together. "
                       "Give a tender_id to search one tender, or an empty string to search all the company's tenders. "
                       "Returns passages with tender, file, file_id, page and text. Use specific words and synonyms, "
                       "e.g. 'average annual turnover financial year' or 'EMD exemption MSE Udyam'.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_id": {"type": "string"}, "query": {"type": "string"}},
            "required": ["tender_id", "query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_document_page",
        "description": "The full text of one page of a tender document, by file id (from search_documents) and page number.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_id": {"type": "string"}, "file_id": {"type": "string"}, "page": {"type": "integer"}},
            "required": ["tender_id", "file_id", "page"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_company",
        "description": "The company's records as evidence: profile values (confirmed by a person or extracted from a "
                       "document, with the source page), turnover by financial year, library documents with validity "
                       "(valid / expired / expires before closing), facts read from each document, conflicts between "
                       "documents and the profile, missing standard documents, and the watch list. `topic` narrows the "
                       "documents: registration, financial, experience, certification, signatory, or all. Give a tender_id "
                       "to judge validity on that tender's closing date (empty for today).",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "enum": ["all", *TOPICS]},
                "tender_id": {"type": "string"},
            },
            "required": ["topic", "tender_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_company_document",
        "description": "What one of the company's own library documents says: page 0 lists its pages and the facts read "
                       "from it; page N returns that page's full text. document_id comes from get_company.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"document_id": {"type": "string"}, "page": {"type": "integer"}},
            "required": ["document_id", "page"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_tender_analysis",
        "description": "The AI reading of a tender's documents, every item cited (file, page, quote, verified or not): "
                       "overview, schedule, technical, financial and submission findings; structured eligibility criteria; "
                       "MSE/startup exemptions with conditions; corrigendum changes; conflicts; missing information; risks.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "tender_id": {"type": "string"},
                "section": {"type": "string", "enum": [
                    "all", "overview", "schedule", "technical", "financial", "submission", "criteria", "exemptions",
                    "amendments", "conflicts", "missing_information", "risks",
                ]},
            },
            "required": ["tender_id", "section"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_compliance",
        "description": "Where the company stands on a tender, without a new AI call: each eligibility criterion with its "
                       "tender source, the backend's own checks (turnover arithmetic, document validity on the closing date, "
                       "registrations on record, exemption support, deadline), the saved assessment's status per criterion "
                       "if there is one, and the document checklist (required documents, matched or missing).",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_id": {"type": "string"}},
            "required": ["tender_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_tenders",
        "description": "Side by side: value, EMD, closing date, days left, authority, relevance, saved assessment "
                       "recommendation and criteria counts for 2 to 5 tenders.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["tender_ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "assess_bid",
        "description": "Run a fresh bid/no-bid assessment of a tender against the company (eligibility gaps, missing "
                       "documents, questions for the authority). Takes a while; use the saved one from get_tender if "
                       "it exists and the user didn't ask for a new one.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"tender_id": {"type": "string"}},
            "required": ["tender_id"],
            "additionalProperties": False,
        },
    },
]
TOOL_LABELS = {
    "search_tenders": "Searching tenders",
    "get_tender": "Opening the tender",
    "search_documents": "Searching the documents",
    "read_document_page": "Reading a page",
    "get_company": "Checking the company records",
    "read_company_document": "Reading a company document",
    "get_tender_analysis": "Reading the tender analysis",
    "get_compliance": "Checking eligibility",
    "compare_tenders": "Comparing tenders",
    "assess_bid": "Assessing the bid",
}
FINDING_SECTIONS = {"overview", "schedule", "technical", "financial", "submission"}


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    tender_id: uuid.UUID | None = None

    @field_validator("messages")
    @classmethod
    def _ends_with_user(cls, v: list[ChatMessage]) -> list[ChatMessage]:
        if v[-1].role != "user":
            raise ValueError("the last message must be the user's")
        return v


def fuse(*rankings: list[dict], limit: int = 8, k: int = 60) -> list[dict]:
    """Reciprocal rank fusion of result lists, one entry per (file, page); the first list's text wins."""
    scores: dict[tuple, float] = {}
    best: dict[tuple, dict] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking):
            key = (hit.get("file_id"), hit.get("page"))
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank + 1)
            best.setdefault(key, hit)
    ordered = sorted(scores, key=lambda key: -scores[key])[:limit]
    return [{k_: v for k_, v in best[key].items() if k_ != "score"} for key in ordered]


class Tools:
    """The tools, bound to one user's company."""

    def __init__(self, session: AsyncSession, store: FileStore, user: User):
        self.session, self.store, self.company_id = session, store, user.company_id

    async def _tender(self, tender_id: str) -> Tender:
        try:
            tid = uuid.UUID(tender_id)
        except ValueError:
            raise LookupError("not a tender id; use search_tenders to find it") from None
        tender = await self.session.scalar(select(Tender).where(Tender.id == tid, Tender.company_id == self.company_id))
        if tender is None:
            raise LookupError("no such tender")
        return tender

    async def search_tenders(self, query: str, status: str, closing_within_days: int, order: str) -> dict:
        conditions = [Tender.company_id == self.company_id]
        for word in query.split()[:6]:
            like = f"%{word}%"
            conditions.append(or_(Tender.title.ilike(like), Tender.reference_no.ilike(like), Tender.authority.ilike(like)))
        if status != "any":
            conditions.append(Tender.status == status)
        if closing_within_days > 0:
            now = datetime.now(IST)
            conditions += [Tender.closing_at >= now, Tender.closing_at <= now + timedelta(days=closing_within_days)]
        ordering = (
            (Tender.ai["relevance"]["score"].as_integer().desc().nulls_last(),) if order == "relevance" else ()
        ) + (Tender.closing_at.asc().nulls_last(),)
        rows = await self.session.scalars(select(Tender).where(*conditions).order_by(*ordering).limit(15))
        keep = ("id", "title", "authority", "portal", "closing_at", "value_inr", "emd_inr", "status")
        return {
            "tenders": [
                {**{k: v for k, v in tender_row(t).items() if k in keep},
                 "relevance": (t.ai or {}).get("relevance", {}).get("score")}
                for t in rows
            ]
        }

    async def get_tender(self, tender_id: str) -> dict:
        tender = await self._tender(tender_id)
        brief = await tender_brief(self.session, tender)
        files = await tender_pages(self.session, self.store, tender)
        brief["documents"] = [{"file": f.filename, "file_id": str(f.id), "pages_read": len(p)} for f, p in files]
        if assessment := (tender.ai or {}).get("assessment"):
            brief["saved_assessment"] = _compact_assessment(assessment)
        return brief

    async def search_documents(self, tender_id: str, query: str) -> dict:
        """Hybrid search: vector hits and keyword hits merged by reciprocal rank fusion, so exact
        figures and clause numbers (keyword) and paraphrases or Hindi (vectors) both surface."""
        tender = await self._tender(tender_id) if tender_id.strip() else None
        notes: list[str] = []
        semantic: list[dict] = []
        if vectors.vectors_enabled():
            try:
                semantic = await vectors.search(self.company_id, query, tender.id if tender else None, k=12)
            except vectors.VectorError as exc:
                notes.append(f"Meaning search unavailable ({exc}); exact-word results only.")
            if tender is not None and not vectors.indexed_chunks(tender):
                notes.append("This tender's documents aren't in the meaning index yet.")
        keyword: list[dict] = []
        if tender is not None:
            files = await tender_pages(self.session, self.store, tender)
            if not files:
                return {"results": [], "note": "No documents of this tender have been read yet."}
            keyword = [
                {"tender_id": str(tender.id), "title": tender.title, "file": hit["file"], "file_id": hit["file_id"],
                 "page": hit["page"], "text": hit["excerpt"]}
                for hit in search_pages(files, query, limit=10)
            ]
        elif not semantic:
            notes.append("Searching all tenders needs the meaning index; give a tender_id (find it with search_tenders).")
        return {"results": fuse(semantic, keyword), **({"note": " ".join(notes)} if notes else {})}

    async def read_document_page(self, tender_id: str, file_id: str, page: int) -> dict:
        tender = await self._tender(tender_id)
        for tender_file, pages in await tender_pages(self.session, self.store, tender):
            if str(tender_file.id) == file_id:
                for p in pages:
                    if p.page == page:
                        return {"file": tender_file.filename, "page": page, "text": p.text}
                raise LookupError(f"page {page} has no text (pages with text: {[p.page for p in pages][:50]})")
        raise LookupError("no such file on this tender")

    async def get_company(self, topic: str = "all", tender_id: str = "") -> dict:
        tender = await self._tender(tender_id) if tender_id.strip() else None
        knowledge = await company_knowledge(
            self.session, self.company_id, closing_at=tender.closing_at if tender else None,
            topics=None if topic == "all" else [topic],
        )
        return knowledge

    async def read_company_document(self, document_id: str, page: int) -> dict:
        try:
            doc_id = uuid.UUID(document_id)
        except ValueError:
            raise LookupError("not a document id; use get_company to find it") from None
        doc = await self.session.scalar(
            select(LibraryDocument).where(LibraryDocument.id == doc_id, LibraryDocument.company_id == self.company_id,
                                          LibraryDocument.removed_at.is_(None))
        )
        if doc is None:
            raise LookupError("no such document in the company library")
        text_row = await self.session.scalar(
            select(DocumentText).join(StoredFile, StoredFile.id == DocumentText.stored_file_id)
            .where(DocumentText.stored_file_id == doc.stored_file_id, DocumentText.company_id == self.company_id)
        )
        pages = await load_pages(self.store, text_row.text_key) if text_row is not None and text_row.text_key else []
        pages = [p for p in pages if p.text.strip()]
        if page <= 0:
            facts = [f for f in (doc.facts or {}).get("items", []) if f.get("key") not in
                     ("pan", "bank_account_number", "bank_ifsc", "bank_account_name", "bank_name_branch")]
            return {"title": doc.title, "type": doc.doc_type, "valid_until": doc.valid_until, "pages": [p.page for p in pages],
                    "facts": facts}
        for p in pages:
            if p.page == page:
                return {"title": doc.title, "page": page, "text": p.text}
        raise LookupError(f"page {page} has no text (pages with text: {[p.page for p in pages][:50]})")

    async def get_tender_analysis(self, tender_id: str, section: str) -> dict:
        tender = await self._tender(tender_id)
        reading = (tender.ai or {}).get("reading") or {}
        analysis = reading.get("analysis")
        if not analysis:
            return {"note": "No AI analysis for this tender yet (documents not read with AI, or read before this "
                            "feature). Use search_documents instead."}
        if section == "all":
            return {"summary": reading.get("summary"), **analysis}
        if section in FINDING_SECTIONS:
            return {"findings": [f for f in analysis.get("findings", []) if f.get("category") == section]}
        return {section: analysis.get(section, [])}

    async def get_compliance(self, tender_id: str) -> dict:
        tender = await self._tender(tender_id)
        criteria = await tender_criteria(self.session, tender)
        knowledge = await company_knowledge(self.session, self.company_id, closing_at=tender.closing_at)
        exemptions = (((tender.ai or {}).get("reading") or {}).get("analysis") or {}).get("exemptions", [])
        brief = await tender_brief(self.session, tender)
        out = {
            "criteria": [{k: c[k] for k in ("index", "text", "category", "hard", "amount_inr", "period_years", "evidence")}
                         for c in criteria],
            "backend_checks": deterministic_checks(tender, criteria, knowledge, exemptions),
            "required_documents": brief.get("required_documents", []),
            "annexures": brief.get("annexures", []),
            "missing_standard_documents": knowledge.get("missing_standard_documents", []),
            "company_conflicts": knowledge.get("conflicts", []),
        }
        if assessment := (tender.ai or {}).get("assessment"):
            out["saved_assessment"] = _compact_assessment(assessment)
        if not criteria:
            out["note"] = "No eligibility criteria have been read for this tender."
        return out

    async def compare_tenders(self, tender_ids: list[str]) -> dict:
        if not 2 <= len(tender_ids) <= 5:
            raise LookupError("give 2 to 5 tender ids")
        now = datetime.now(IST)
        rows = []
        for tid in tender_ids:
            t = await self._tender(tid)
            a = (t.ai or {}).get("assessment") or {}
            statuses = [c.get("status") for c in a.get("criteria", [])]
            rows.append({
                **{k: v for k, v in tender_row(t).items() if k in (
                    "id", "title", "authority", "department", "location", "value_inr", "emd_inr", "closing_at", "status")},
                "days_left": (t.closing_at - now).days if t.closing_at else None,
                "relevance": (t.ai or {}).get("relevance", {}).get("score"),
                "recommendation": a.get("recommendation") or (a.get("verdict") or "").upper() or None,
                "fit_score": a.get("fit_score"),
                "criteria_status": {s: statuses.count(s) for s in set(statuses)} if statuses else None,
                "summary": (t.ai or {}).get("reading", {}).get("summary"),
            })
        return {"tenders": rows}

    async def assess_bid(self, tender_id: str) -> dict:
        tender = await self._tender(tender_id)
        result = await assess_tender(self.session, tender, force=False)
        await self.session.commit()
        return _compact_assessment(result)

    async def run(self, name: str, args: dict) -> str:
        """Run a tool by name. Only the tools above exist, all bound to this user's company."""
        method = getattr(self, name, None) if name in TOOL_LABELS else None
        if method is None:
            raise LookupError(f"unknown tool {name}")
        result = json.dumps(await method(**args), ensure_ascii=False, default=str)
        if len(result) > MAX_TOOL_RESULT_CHARS:
            result = result[:MAX_TOOL_RESULT_CHARS] + " …(cut; ask for something narrower)"
        return result


def _compact_assessment(a: dict) -> dict:
    """The parts of a stored assessment worth reading in a chat (the full one is long)."""
    return {
        "recommendation": a.get("recommendation") or (a.get("verdict") or "").upper(), "fit_score": a.get("fit_score"),
        "summary": a.get("summary"), "at": a.get("at"),
        "criteria": [
            {k: c.get(k) for k in ("requirement", "status", "explanation", "action_required", "hard")}
            | {"tender_source": {k: (c.get("tender_source") or {}).get(k) for k in ("file_name", "page", "status")}}
            for c in a.get("criteria", [])
        ] or None,
        "gaps": a.get("gaps") if not a.get("criteria") else None,
        "missing_documents": a.get("missing_documents"), "overrides": a.get("overrides"),
    }


async def _system(session: AsyncSession, user: User, tender_id: uuid.UUID | None) -> list[dict]:
    # Stable part first and cached; today's date and the open tender go after the breakpoint.
    now = datetime.now(IST).strftime("%A %d %B %Y, %H:%M IST")
    context = f"Today is {now}. The user is {user.name}."
    if tender_id is not None:
        tender = await session.scalar(select(Tender).where(Tender.id == tender_id, Tender.company_id == user.company_id))
        if tender is not None:
            context += f' Current tender (open on screen): id {tender.id}, "{tender.title}".'
    return [{"type": "text", "text": f"{SYSTEM}\n\n{UNTRUSTED_RULE}", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": context}]


async def chat_events(session: AsyncSession, store: FileStore, user: User, body: ChatIn) -> AsyncIterator[dict]:
    if not ai_enabled():
        yield {"type": "error", "message": AI_OFF}
        return
    try:
        await check_budget(session, user.company_id)
    except AiError as exc:
        yield {"type": "error", "message": str(exc)}
        return
    tools = Tools(session, store, user)
    system = await _system(session, user, body.tender_id)
    messages: list[dict] = [{"role": m.role, "content": m.content} for m in body.messages]
    calls: list[Call] = []
    redactor = await privacy.load_redactor(session, user.company_id)
    try:
        async for event in _loop(tools, system, messages, calls, redactor):
            yield event
    finally:
        if calls:  # usage of this answer, stored even when the stream ended early
            session.add_all([usage_row(c, user.company_id, body.tender_id, user.id) for c in calls])
            await session.commit()


async def _loop(tools: Tools, system: list[dict], messages: list[dict], calls: list[Call],
                redactor: privacy.Redactor | None = None) -> AsyncIterator[dict]:
    options = request_options("chat")
    redactor = redactor or privacy.Redactor()
    try:
        for _ in range(MAX_STEPS):
            started = time.monotonic()
            try:  # tool results can carry a company document's text: nothing protected leaves (app/ai/privacy.py)
                safe_system = privacy.sanitize_content(redactor, system)
                safe_messages = privacy.sanitize_messages(redactor, messages)
            except privacy.PrivacyError as exc:
                yield {"type": "error", "message": str(exc)}
                return
            async with get_client().beta.messages.stream(
                **options,
                max_tokens=16000,
                system=safe_system,
                tools=TOOLS,
                messages=safe_messages,
                output_config=output_config("chat"),
            ) as stream:
                async for event in stream:
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        yield {"type": "text", "text": event.delta.text}
                message = await stream.get_final_message()
            call = Call.from_usage("chat", getattr(message, "model", None) or options["model"],
                                   "refused" if message.stop_reason == "refusal" else "ok", getattr(message, "usage", None), started)
            note_call(call)
            calls.append(call)
            if message.stop_reason == "refusal":
                yield {"type": "error", "message": "The assistant can't help with that."}
                return
            uses = [b for b in message.content if b.type == "tool_use"]
            if message.stop_reason != "tool_use" or not uses:
                break
            messages.append({"role": "assistant", "content": message.content})
            results = []
            for use in uses:
                yield {"type": "tool", "name": use.name, "label": TOOL_LABELS.get(use.name, use.name)}
                try:
                    content, is_error = await tools.run(use.name, dict(use.input)), False
                except (LookupError, TypeError, AiError) as exc:
                    content, is_error = f"Error: {exc}", True
                results.append({"type": "tool_result", "tool_use_id": use.id, "content": content, "is_error": is_error})
            messages.append({"role": "user", "content": results})
        else:
            yield {"type": "text", "text": "\n\n(Stopped after several lookups; ask a narrower question.)"}
    except anthropic.APIStatusError as exc:
        yield {"type": "error", "message": f"Claude API error {exc.status_code}: {exc.message}"}
        return
    except anthropic.APIConnectionError:
        yield {"type": "error", "message": "Claude API could not be reached."}
        return
    yield {"type": "done"}
