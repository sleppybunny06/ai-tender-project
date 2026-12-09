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
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.assist import assess_tender
from app.ai.client import AI_OFF, AiError, ai_enabled, get_client, request_options
from app.ai import vectors
from app.ai.context import company_brief, search_pages, tender_brief, tender_pages, tender_row
from app.config import get_settings
from app.files.store import FileStore
from app.models import Tender, User
from app.reading.numbers import IST

MAX_STEPS = 8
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

If the user asks about "this tender" and a current tender is given, use that one. If a search finds \
several tenders, say which you mean. If the documents haven't been read yet, say so and suggest \
uploading them or pressing Read on the tender page.

Answer in the user's language (English or Hindi). Be brief and practical: short paragraphs or bullet \
lists, the answer first. You can't change anything in the app; tell the user where to do it."""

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
        "description": "The company's profile (turnover by year, registrations), its document library with expiry dates, "
                       "and its watch list (what it sells and follows).",
        "strict": True,
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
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
    "get_company": "Checking the company profile",
    "assess_bid": "Assessing the bid",
}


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
            brief["saved_assessment"] = assessment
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

    async def get_company(self) -> dict:
        return await company_brief(self.session, self.company_id)

    async def assess_bid(self, tender_id: str) -> dict:
        tender = await self._tender(tender_id)
        result = await assess_tender(self.session, tender)
        await self.session.commit()
        return result

    async def run(self, name: str, args: dict) -> str:
        method = getattr(self, name, None) if name in TOOL_LABELS else None
        if method is None:
            raise LookupError(f"unknown tool {name}")
        result = json.dumps(await method(**args), ensure_ascii=False, default=str)
        if len(result) > MAX_TOOL_RESULT_CHARS:
            result = result[:MAX_TOOL_RESULT_CHARS] + " …(cut; ask for something narrower)"
        return result


async def _system(session: AsyncSession, user: User, tender_id: uuid.UUID | None) -> list[dict]:
    # Stable part first and cached; today's date and the open tender go after the breakpoint.
    now = datetime.now(IST).strftime("%A %d %B %Y, %H:%M IST")
    context = f"Today is {now}. The user is {user.name}."
    if tender_id is not None:
        tender = await session.scalar(select(Tender).where(Tender.id == tender_id, Tender.company_id == user.company_id))
        if tender is not None:
            context += f' Current tender (open on screen): id {tender.id}, "{tender.title}".'
    return [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": context}]


async def chat_events(session: AsyncSession, store: FileStore, user: User, body: ChatIn) -> AsyncIterator[dict]:
    if not ai_enabled():
        yield {"type": "error", "message": AI_OFF}
        return
    tools = Tools(session, store, user)
    system = await _system(session, user, body.tender_id)
    messages: list[dict] = [{"role": m.role, "content": m.content} for m in body.messages]
    try:
        for _ in range(MAX_STEPS):
            async with get_client().beta.messages.stream(
                **request_options(),
                max_tokens=16000,
                system=system,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": get_settings().ai_chat_effort},
            ) as stream:
                async for event in stream:
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        yield {"type": "text", "text": event.delta.text}
                message = await stream.get_final_message()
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
