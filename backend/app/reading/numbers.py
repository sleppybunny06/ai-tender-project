"""Amounts, dates and periods as Indian tender documents write them."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
LAKH = Decimal(100_000)
CRORE = Decimal(10_000_000)

_DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")
_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\b\.?)?", re.IGNORECASE)
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
_DATE = re.compile(
    r"\b(\d{1,2})[-/.](\d{1,2}|[A-Za-z]{3,9})[-/.](\d{4})"
    r"(?:\s*(?:,|at)?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([AaPp])\.?\s*[Mm]\b\.?)?)?"
)
_DAYS = re.compile(r"(\d+)\s*\(?\s*(days?|months?|years?|yrs?)?", re.IGNORECASE)


def parse_inr(text: str) -> Decimal | None:
    """₹ 1,95,100 / Rs. 50,000/- / 2.5 Lakh / 1.2 Crore → rupees, or None when there is no number."""
    match = _AMOUNT.search(_DIGIT_COMMA.sub("", text))
    if match is None:
        return None
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation:
        return None
    unit = (match.group(2) or "").lower()
    if unit.startswith(("lakh", "lac")):
        amount *= LAKH
    elif unit.startswith(("crore", "cr")):
        amount *= CRORE
    return amount


def parse_datetime_ist(text: str) -> datetime | None:
    """A day-first date, with an optional time, as an Asia/Kolkata datetime (date only → 00:00)."""
    match = _DATE.search(text)
    if match is None:
        return None
    day, month_text, year, hour, minute, second, half = match.groups()
    month = int(month_text) if month_text.isdigit() else _MONTHS.get(month_text[:3].lower())
    if month is None:
        return None
    h = int(hour) if hour else 0
    if half and 1 <= h <= 12:  # "15:00 PM" happens; a 24-hour time wins over the marker
        h = h % 12 + (12 if half.lower() == "p" else 0)
    try:
        return datetime(int(year), month, int(day), h, int(minute or 0), int(second or 0), tzinfo=IST)
    except ValueError:
        return None


def parse_days(text: str) -> int | None:
    """120 (Days) → 120, 6 months → 180, 1 year → 365."""
    match = _DAYS.search(text)
    if match is None:
        return None
    number = int(match.group(1))
    unit = (match.group(2) or "").lower()
    if unit.startswith("month"):
        return number * 30
    if unit.startswith(("year", "yr")):
        return number * 365
    return number
