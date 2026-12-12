"""Tender Intelligence: Claude reads a tender's documents as an expert bid analyst.

It returns the key values (which fill the tender's fields), the eligibility criteria in a structured form the
backend can compute with (turnover thresholds, years, project counts), required documents, annexures, and an
analysis: overview, technical, financial, submission and schedule findings; MSE/startup exemption clauses with
their conditions; corrigendum changes (what was superseded); conflicts between documents; missing information;
and risks. Every item cites its document and page and quotes the source text; the evidence engine
(app/ai/evidence.py) checks each quote against the extracted page text, and an item whose quote can't be found is
kept for review instead of trusted.

The rules (app/reading/*) still run: their values fill any field Claude didn't find, and they are the whole
reading when AI is off or fails. A reading is reused, not paid for again, while the documents, model and prompt
are unchanged (`reading_key`).
"""

import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel

from app.ai.client import model_for, structured
from app.ai.evidence import Evidence, attr, check, fence, quote_found  # noqa: F401  (quote_found re-exported)
from app.config import get_settings
from app.reading.convert import PageText
from app.reading.numbers import IST

PROMPT_VERSION = "tender-reading-v2"

FieldKey = Literal["value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "bid_validity_days", "work_period_days"]
MONEY = {"value_inr", "emd_inr", "tender_fee_inr"}
DATES = {"closing_at", "opening_at"}

SYSTEM = """You are a senior bid analyst for an Indian company that bids in government tenders (GeM, CPPP, \
state e-procurement portals). Read the tender's documents completely and produce the analysis a bid manager \
needs to decide whether to bid and what to prepare.

The documents are given as <document index=".." name=".."> blocks of <page n=".."> text. Some pages were read \
by OCR, so expect broken lines, Hindi, and mis-read characters; read through them. Documents named or headed \
corrigendum / addendum / amendment / clarification change the original tender: where they change a value or \
condition, use the revised one and record the change in `amendments`.

Ground rules:
- Extract only what the documents say. Never invent an item, value, date or condition. If something a bidder \
would expect is not stated, list it under `missing_information` instead of guessing.
- Every item gives `document` (the index), `page`, and `quote`: the shortest exact passage from that page, \
copied character for character (at most 200 characters), that supports it.
- Amounts are rupees as plain numbers ("195100", not "1.95 lakh"; "50 lakh" is "5000000", "2 crore" is \
"20000000"). Use "" when there is no amount and 0 when there is no count or period.

fields (one per key at most): value_inr, emd_inr, tender_fee_inr as rupee numbers ("Exempted"/"NA": leave the \
key out); closing_at, opening_at as ISO 8601 in India time ("2026-12-12T15:00:00"); bid_validity_days, \
work_period_days in whole days (months x 30, years x 365).

eligibility: every qualification criterion, one per item, with its numbers. `category`: turnover (minimum \
annual turnover in a year), average_turnover (average over several years), net_worth, similar_work (past \
projects of similar nature), registration (GST, PAN, company/firm registration, labour licence, EPF/ESI), \
certification (ISO, BIS, other certificates), msme_startup, blacklisting (non-blacklisting declaration), \
joint_venture, oem_authorisation, other. `hard`: true when failing it disqualifies the bid. `amount_inr`: the \
threshold (for similar work, the value of each required project). `period_years`: the years it is counted over \
(e.g. last 3 financial years). `project_count`: how many similar projects (0 if not stated).

required_documents: documents the bidder must upload or submit, named as the tender names them.
annexures: forms/formats the bidder must fill (Annexure, Appendix, Form, Schedule, Proforma), with their titles.

exemptions: clauses that exempt or relax something for MSEs (Udyam) or startups (DPIIT): what it applies to, \
for whom, and the conditions or limits exactly as stated (e.g. "only for the same category of items", "not for \
works contracts"). Only clauses the documents contain.

findings: everything else a bid manager must know, one fact per item, `category` one of:
- overview: issuing organisation, department, authority, scope of work, location, contract type, estimated \
value basis;
- schedule: pre-bid meeting, site visit, clarification deadline, submission and opening, milestones, \
delivery and completion periods;
- technical: specifications, equipment, staffing, standards, quality, delivery and service levels (SLA);
- financial: performance security / bank guarantee, security deposit, payment terms, penalties, liquidated \
damages, price variation, financial bid instructions;
- submission: how to submit (online / offline), technical and financial bid contents, signature and stamp, \
stamp paper (value), digital signature (class), notarisation, number of copies.
`topic` is a short label ("Performance security", "Pre-bid meeting"); `value` the key value if any.

amendments: each change a corrigendum makes: the topic, the original text or value, the revised one.
conflicts: places where two documents or two clauses contradict each other (both sides cited).
risks: what a bidder could easily miss or that makes bidding hard: strict or unusual eligibility, \
disqualification conditions, unusual contractual obligations (unlimited liability, high LD, long warranty), \
tight deadlines, ambiguous clauses, contradictions, important corrigendum changes, missing information. \
`severity` high when it can disqualify or cause loss, medium when it needs action, low otherwise. A risk \
about something the documents don't say has no source: give document -1, page 0 and an empty quote.

summary: 3-5 sentences: what is being bought, by whom, for how much, by when, and the main hurdle."""

_PRIORITY_TERMS = re.compile(
    r"eligib|qualif|turnover|net\s*worth|experience|similar\s+work|emd|earnest|bid\s+security|tender\s+fee|"
    r"annexure|appendix|proforma|format|schedule|corrigendum|addendum|amendment|msme|mse|udyam|startup|"
    r"performance\s+(?:security|guarantee)|penalt|liquidated|payment|blacklist|certificate|pre-?bid|"
    r"closing|submission|validity|completion|period|scope|specification",
    re.IGNORECASE,
)


class AiField(BaseModel):
    key: FieldKey
    value: str
    document: int
    page: int
    quote: str


class AiItem(BaseModel):
    text: str
    document: int
    page: int
    quote: str


class AiCriterion(BaseModel):
    text: str
    category: Literal[
        "turnover", "average_turnover", "net_worth", "similar_work", "registration", "certification",
        "msme_startup", "blacklisting", "joint_venture", "oem_authorisation", "other",
    ]
    hard: bool
    amount_inr: str
    period_years: int
    project_count: int
    document: int
    page: int
    quote: str


class AiExemption(BaseModel):
    applies_to: Literal["emd", "tender_fee", "turnover", "experience", "other"]
    beneficiary: Literal["msme", "startup", "msme_or_startup"]
    conditions: str
    document: int
    page: int
    quote: str


class AiFinding(BaseModel):
    category: Literal["overview", "schedule", "technical", "financial", "submission"]
    topic: str
    text: str
    value: str
    document: int
    page: int
    quote: str


class AiAmendment(BaseModel):
    topic: str
    original: str
    revised: str
    document: int
    page: int
    quote: str


class AiConflict(BaseModel):
    topic: str
    first: str
    first_document: int
    first_page: int
    first_quote: str
    second: str
    second_document: int
    second_page: int
    second_quote: str


class AiRisk(BaseModel):
    text: str
    severity: Literal["high", "medium", "low"]
    kind: Literal[
        "strict_eligibility", "disqualification", "contractual", "deadline", "ambiguity", "contradiction",
        "corrigendum", "missing_information", "other",
    ]
    document: int
    page: int
    quote: str


class AiReading(BaseModel):
    summary: str
    fields: list[AiField]
    eligibility: list[AiCriterion]
    required_documents: list[AiItem]
    annexures: list[AiItem]
    exemptions: list[AiExemption]
    findings: list[AiFinding]
    amendments: list[AiAmendment]
    conflicts: list[AiConflict]
    missing_information: list[str]
    risks: list[AiRisk]


# --- input -------------------------------------------------------------------------------------


def _is_amendment(name: str) -> bool:
    return bool(re.search(r"corrigend|addend|amend|clarif|revis", name, re.IGNORECASE))


def select_pages(files: list[tuple[str, list[PageText]]], max_chars: int) -> tuple[list[tuple[str, list[PageText]]], bool]:
    """The pages to send when the documents don't all fit: corrigenda and each file's first pages first, then
    the pages with the most eligibility / money / form / schedule terms, in document order. Returns (files, cut)."""
    sizes = {(i, p.page): len(p.text) + 30 for i, (_, pages) in enumerate(files) for p in pages}
    if sum(sizes.values()) <= max_chars:
        return files, False
    chosen: set[tuple[int, int]] = set()
    used = 0

    def take(key: tuple[int, int]) -> None:
        nonlocal used
        if key not in chosen and used + sizes[key] <= max_chars:
            chosen.add(key)
            used += sizes[key]

    for i, (name, pages) in enumerate(files):
        if _is_amendment(name):
            for p in pages:
                take((i, p.page))
    for i, (_, pages) in enumerate(files):
        for p in pages[:3]:
            take((i, p.page))
    scored = sorted(
        ((len(_PRIORITY_TERMS.findall(p.text)), i, p.page) for i, (_, pages) in enumerate(files) for p in pages),
        key=lambda s: (-s[0], s[1], s[2]),
    )
    for score, i, page in scored:
        if score:
            take((i, page))
    for key in sorted(sizes):  # fill what's left in order
        take(key)
    return [(name, [p for p in pages if (i, p.page) in chosen]) for i, (name, pages) in enumerate(files)], True


def documents_content(files: list[tuple[str, list[PageText]]], max_chars: int) -> tuple[str, bool]:
    """The documents as tagged text within `max_chars` (the most useful pages when they don't all fit).
    Returns (text, cut). Names and text are escaped so a document can't break out of its tags."""
    chosen, cut = select_pages(files, max_chars)
    parts: list[str] = []
    for index, (name, pages) in enumerate(chosen):
        parts.append(f'<document index="{index}" name="{attr(name)}">')
        parts += [f'<page n="{page.page}">\n{fence(page.text)}\n</page>' for page in pages]
        parts.append("</document>")
    return "\n".join(parts), cut


def reading_key(files: list[tuple[str, list[PageText]]]) -> str:
    """A hash of everything that decides the reading: documents, prompt, schema and model."""
    h = hashlib.sha256()
    for part in (PROMPT_VERSION, SYSTEM, json.dumps(AiReading.model_json_schema(), sort_keys=True),
                 model_for("tender_reading"), str(get_settings().ai_max_document_chars)):
        h.update(part.encode())
    for name, pages in files:
        h.update(f"\x00{name}".encode())
        for p in pages:
            h.update(f"\x01{p.page}\x02{p.text}".encode())
    return h.hexdigest()


async def read_with_ai(files: list[tuple[str, list[PageText]]]) -> tuple[AiReading, bool]:
    """Claude's reading of the files (name, pages), oldest first. Returns (reading, text was cut)."""
    text, cut = documents_content(files, get_settings().ai_max_document_chars)
    note = (
        "\nNote: the documents were too long to send whole; the pages most likely to matter were sent. Say so in "
        "missing_information if a needed section seems absent." if cut else ""
    )
    content = [
        {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "Read these tender documents and produce the complete analysis described." + note},
    ]
    return await structured(SYSTEM, content, AiReading), cut


# --- output ------------------------------------------------------------------------------------


def parse_field(key: str, value: str) -> Decimal | datetime | int | None:
    try:
        if key in MONEY:
            amount = Decimal(value.replace(",", "").replace("₹", "").strip())
            return amount if 0 < amount < Decimal("1e12") else None
        if key in DATES:
            at = datetime.fromisoformat(value.strip())
            return at if at.tzinfo else at.replace(tzinfo=IST)
        days = int(float(value.strip()))
        return days if 0 < days < 3650 else None
    except (InvalidOperation, ValueError):
        return None


def tender_evidence(files, document: int, page: int, quote: str, value: str | None = None) -> dict | None:
    """Checked evidence for a citation into `files` [(TenderFile, pages)], or None when the document doesn't exist."""
    if not 0 <= document < len(files):
        return None
    tender_file, pages = files[document]
    ev = Evidence(source="tender", document_id=str(tender_file.id), file_name=tender_file.filename, page=page,
                  quote=(quote or "").strip()[:200], value=value)
    return check(ev, pages).model_dump(exclude_none=True)


def analysis_of(reading: AiReading, files) -> dict:
    """The analysis part of the reading, every item with checked evidence. Items citing a document that doesn't
    exist are dropped; unverified items are kept and marked."""

    def cite(item, **extra) -> dict | None:
        ev = tender_evidence(files, item.document, item.page, item.quote)
        if ev is None:
            return None
        body = item.model_dump(exclude={"document", "page", "quote"})
        return {**body, **extra, "evidence": ev}

    def keep(items, **extra) -> list[dict]:
        return [c for c in (cite(i, **extra) for i in items) if c is not None]

    conflicts = []
    for c in reading.conflicts:
        a = tender_evidence(files, c.first_document, c.first_page, c.first_quote)
        b = tender_evidence(files, c.second_document, c.second_page, c.second_quote)
        if a and b:
            conflicts.append({"topic": c.topic, "first": c.first, "second": c.second, "evidence": [a, b],
                              "needs_human_verification": True})
    criteria = keep(reading.eligibility)
    for c in criteria:
        amount = Decimal(c["amount_inr"]) if re.fullmatch(r"\d+(?:\.\d+)?", c.get("amount_inr") or "") else None
        c["amount_inr"] = str(amount) if amount else ""
    return {
        "criteria": criteria,
        "exemptions": keep(reading.exemptions),
        "findings": keep(reading.findings),
        "amendments": keep(reading.amendments, superseded=True),
        "conflicts": conflicts,
        "missing_information": [m for m in reading.missing_information if m.strip()],
        "risks": keep([r for r in reading.risks if r.document >= 0])
        + [{**r.model_dump(exclude={"document", "page", "quote"}), "evidence": {"source": "tender", "status": "no_source"}}
           for r in reading.risks if r.document < 0],
        "prompt_version": PROMPT_VERSION,
    }
