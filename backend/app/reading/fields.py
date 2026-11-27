"""Rules for the fixed values every tender states: amounts, dates and periods.

A label must start its line (after an optional serial number and an optional Hindi label ending in
"/", as GeM writes them) and may wrap over up to three lines. The value is the rest of the label's
last line, or the next line when that holds nothing else (GeM puts values on their own line).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.reading.convert import PageText
from app.reading.numbers import parse_datetime_ist, parse_days, parse_inr
from app.reading.sections import LABEL_PREFIX, match_label, next_line

SNIPPET_MAX = 300

_LABELS: dict[str, list[str]] = {
    "emd_inr": [
        r"EMD\s+Amount", r"Earnest\s+Money\s+Deposit", r"Amount\s+of\s+EMD", r"Bid\s+Security",
        r"EMD\s*\(\s*in\s*(?:Rs\.?|₹)\s*\)?",
    ],
    "value_inr": [
        r"Estimated\s+Bid\s+Value(?:\s+in\s+INR)?(?:\s*\(\s*Inclusive\s+of\s+all\s+taxes\s*\))?", r"Tender\s+Value",
        r"Estimated\s+Cost", r"Estimated\s+Value", r"Value\s+of\s+Work",
    ],
    "tender_fee_inr": [
        r"Tender\s+Fee", r"Cost\s+of\s+Tender\s+Document", r"Tender\s+Document\s+Fee", r"Document\s+Fee",
    ],
    "closing_at": [
        r"Bid\s+End\s+Date\s*/\s*Time", r"Bid\s+Submission\s+End\s+Date", r"Bid\s+Due\s+Date",
        r"Last\s+Date\s+(?:and\s+Time\s+)?(?:of|for)\s+(?:Online\s+)?(?:Bid\s+)?Submission",
        r"(?:ई\s*-\s*)?निविदा\s+प्राप्ति\s+की\s+(?:अंतिम\s+)?तिथि(?:\s+एवं\s+समय)?",  # Hindi NIC notices
    ],
    "opening_at": [
        r"Bid\s+Opening\s+Date\s*/\s*Time", r"Bid\s+Opening\s+Date", r"Technical\s+Bid\s+Opening\s+Date",
        r"Date\s+of\s+Opening", r"(?:ई\s*-\s*)?निविदा\s+खोलने\s+की\s+तिथि(?:\s+एवं\s+समय)?",
    ],
    "bid_validity_days": [
        r"Bid\s+Offer\s+Validity(?:\s*\(\s*From\s+End\s+Date\s*\))?", r"Bid\s+Validity\s*\(\s*Days\s*\)", r"Bid\s+Validity",
    ],
    "work_period_days": [
        r"Period\s+of\s+Work\s*\(\s*Days\s*\)", r"Period\s+of\s+Work", r"Completion\s+Period", r"Contract\s+Period",
    ],
}
LABEL_PATTERNS: dict[str, re.Pattern] = {
    key: re.compile(LABEL_PREFIX + r"(?:" + "|".join(labels) + r")", re.IGNORECASE) for key, labels in _LABELS.items()
}
_PARSERS: dict[str, Callable[[str], Decimal | datetime | int | None]] = {
    "emd_inr": parse_inr, "value_inr": parse_inr, "tender_fee_inr": parse_inr,
    "closing_at": lambda text: parse_datetime_ist(text, range_end=True), "opening_at": parse_datetime_ist,
    "bid_validity_days": parse_days, "work_period_days": parse_days,
}
# What may follow a label on its line when the value itself is on the next line.
_EMPTY_REST = re.compile(r"^[\s:\-–()₹/.,]*(?:(?:in|rs|inr|days?|time)\b[\s:\-–()₹/.,]*)*$", re.IGNORECASE)
NEXT_LINE_MAX = 60
# An amount or a period must come straight after its label, with only separators and a few
# words between: "EMD Amount in ₹ : 1,95,100", "Period of Work : Within 6 months". Not prose such
# as "Bid Security shall be furnished ... valid for 45 days".
# Any symbol may stand between: a PDF without a ₹ glyph shows "?" or, in old rupee fonts, "`".
_VALUE_LEAD = re.compile(
    r"^[^\w\n]*(?:(?:in|rs|inr|amount|of|is|days?|time|approx|about|within|upto|up\s+to)\b[^\w\n]*)*\d",
    re.IGNORECASE,
)
_NUMBER_KEYS = frozenset({"emd_inr", "value_inr", "tender_fee_inr", "bid_validity_days", "work_period_days"})
MAX_INR = Decimal("999999999999.99")  # Tender money columns are Numeric(14, 2)
MAX_DAYS = 3650


def _storable(key: str, value: Decimal | datetime | int) -> bool:
    """A tender ID or a phone number read as an amount would overflow its column and fail the job."""
    if key in ("emd_inr", "value_inr", "tender_fee_inr"):
        return 0 <= value <= MAX_INR
    if key in ("bid_validity_days", "work_period_days"):
        return 0 <= value <= MAX_DAYS
    return True


@dataclass
class FieldHit:
    key: str
    value: Decimal | datetime | int
    page: int
    snippet: str


def snippet_of(*lines: str) -> str:
    return "\n".join(line.strip() for line in lines)[:SNIPPET_MAX]


def _strict(key: str) -> Callable[[str], Decimal | datetime | int | None]:
    parse = _PARSERS[key]
    if key not in _NUMBER_KEYS:
        return parse
    return lambda text: parse(text) if _VALUE_LEAD.match(text) else None


def _is_label(line: str) -> bool:
    return any(p.match(line) for p in LABEL_PATTERNS.values())


def extract_fields(pages: list[PageText]) -> list[FieldHit]:
    """At most one hit per field key: the first page and line where its label has a value."""
    found: dict[str, FieldHit] = {}
    for page in pages:
        lines = page.text.split("\n")
        for index in range(len(lines)):
            for key, pattern in LABEL_PATTERNS.items():
                if key in found or not (hit := match_label(lines, index, pattern)):
                    continue
                parse = _strict(key)
                label_lines = lines[hit.first:hit.last + 1]
                value = parse(hit.rest)
                snippet = snippet_of(*label_lines)
                if value is None and _EMPTY_REST.match(hit.rest):
                    following = next_line(lines, hit.last)
                    if following and len(following) <= NEXT_LINE_MAX and not _is_label(following):
                        value = parse(following)
                        snippet = snippet_of(*label_lines, following)
                if value is not None and _storable(key, value):
                    found[key] = FieldHit(key, value, page.page, snippet)
    return list(found.values())
