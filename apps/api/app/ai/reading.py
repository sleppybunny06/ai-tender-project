"""Claude reads a tender's documents: key values, eligibility, required documents, annexures, a
summary and risks. Every item cites its document and page, and quotes the source text; an item whose
quote can't be found on that page is marked for review instead of trusted.

The rules (app/reading/*) still run: their values fill any field Claude didn't find, and they are
the whole reading when AI is off or fails.
"""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field

from app.ai.client import structured
from app.config import get_settings
from app.reading.convert import PageText
from app.reading.numbers import IST

FieldKey = Literal["value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "bid_validity_days", "work_period_days"]
MONEY = {"value_inr", "emd_inr", "tender_fee_inr"}
DATES = {"closing_at", "opening_at"}

SYSTEM = """You read Indian government tender documents (GeM, CPPP, state e-procurement portals) for a \
bid team that must decide quickly whether to bid and what to prepare.

The documents are given as <document index=".." name=".."> blocks of <page n=".."> text. Some pages \
were read by OCR, so expect broken lines, Hindi, and mis-read characters; read through them.

Extract only what the documents say. For every item give the document index and page number it is \
on, and `quote`: the shortest exact passage from that page (copied character for character, at most \
200 characters) that supports it. Never invent an item or a value.

Values (`fields`), one per key at most:
- value_inr, emd_inr, tender_fee_inr: rupee amounts as plain numbers ("195100", not "1.95 lakh"). \
"Exempted"/"NA" means leave the key out.
- closing_at, opening_at: ISO 8601 date-time in India time, e.g. "2026-12-12T15:00:00".
- bid_validity_days, work_period_days: whole days (convert months as 30 days, years as 365).
If a corrigendum, addendum or amendment changes a value, give the revised value from it.

Lists, each item one short self-contained line a bidder can act on, no duplicates:
- eligibility: qualification criteria (turnover, experience, similar work, registrations, \
certifications, MSE/startup relaxations, blacklisting declarations), with the numbers.
- required_documents: documents the bidder must upload or submit, named as the tender names them.
- annexures: forms/formats in the tender the bidder must fill (Annexure, Appendix, Form, Schedule), \
with their titles.

summary: 3-5 sentences on what is being bought, by whom, for how much, by when.
risks: points a bidder could easily miss or that make bidding hard (unusual penalties, tight \
timelines, high turnover bars, site visits, pre-bid meeting dates, OEM authorisation, local content)."""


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


class AiReading(BaseModel):
    summary: str
    fields: list[AiField]
    eligibility: list[AiItem]
    required_documents: list[AiItem]
    annexures: list[AiItem]
    risks: list[str] = Field(default_factory=list)


def documents_content(files: list[tuple[str, list[PageText]]], max_chars: int) -> tuple[str, bool]:
    """The documents as tagged text, cut at `max_chars`. Returns (text, cut)."""
    parts: list[str] = []
    used = 0
    for index, (name, pages) in enumerate(files):
        parts.append(f'<document index="{index}" name="{name}">')
        for page in pages:
            block = f'<page n="{page.page}">\n{page.text}\n</page>'
            if used + len(block) > max_chars:
                parts.append("</document>")
                return "\n".join(parts), True
            parts.append(block)
            used += len(block)
        parts.append("</document>")
    return "\n".join(parts), False


async def read_with_ai(files: list[tuple[str, list[PageText]]]) -> tuple[AiReading, bool]:
    """Claude's reading of the files (name, pages), oldest first. Returns (reading, text was cut)."""
    text, cut = documents_content(files, get_settings().ai_max_document_chars)
    content = [
        {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "Read these tender documents and extract everything described."},
    ]
    return await structured(SYSTEM, content, AiReading), cut


_SPACE = re.compile(r"\s+")


def _squash(text: str) -> str:
    return _SPACE.sub("", text).lower()


def quote_found(quote: str, pages: list[PageText], page: int) -> bool:
    """Whether the quote is on that page (ignoring spaces and case, which OCR and models both change)."""
    wanted = _squash(quote)
    return bool(wanted) and any(p.page == page and wanted in _squash(p.text) for p in pages)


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
