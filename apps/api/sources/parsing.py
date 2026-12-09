"""Parsers for the messy amounts and dates found on Indian tender portals."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_BLANKS = {"", "-", "na", "n.a.", "n/a", "nil", "none", "null"}
_AMOUNT_RE = re.compile(r"^\d+(\.\d+)?$")


def parse_inr(text: str | None) -> Decimal | None:
    """'₹ 97,54,441.00' -> Decimal('9754441.00'); blanks, NA and non-numbers -> None."""
    if text is None:
        return None
    cleaned = str(text).strip()
    if cleaned.lower() in _BLANKS:
        return None
    cleaned = re.sub(r"(?i)^(₹|rs\.?|inr)\s*", "", cleaned)
    cleaned = cleaned.replace(",", "").replace(" ", "")
    if not _AMOUNT_RE.match(cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_nic_datetime(text: str | None) -> datetime | None:
    """NIC GePNIC format '01-Dec-2026 11:00 AM', in IST."""
    if not text:
        return None
    try:
        return datetime.strptime(" ".join(text.split()), "%d-%b-%Y %I:%M %p").replace(tzinfo=IST)
    except ValueError:
        return None


def parse_gem_datetime(text: str | None) -> datetime | None:
    """GeM sends '2026-11-26T18:00:00Z' but the value is Indian wall-clock time (its page shows it with getUTC*)."""
    if not text:
        return None
    try:
        naive = datetime.strptime(text.strip().rstrip("Z")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return naive.replace(tzinfo=IST)
