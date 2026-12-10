"""Company facts read from the company's own documents: GST, PAN, Udyam, incorporation and ISO certificates, bank
letters and cancelled cheques, CA turnover certificates.

Rules first. GSTIN, PAN, CIN, Udyam and IFSC have fixed legal formats (GSTIN even carries a check character), and
certificates print their labels the same way every time. Claude, when it is on, reads what rules can't (names,
addresses, turnover tables) and must quote the page each value is on (app/library/ai_facts.py).
"""

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.reading.convert import PageText

# Profile fields a document can fill. The order is the order the profile page shows them in.
PROFILE_KEYS = (
    "legal_name", "registered_address", "pan", "gstin", "cin", "udyam", "year_of_incorporation",
    "signatory_name", "signatory_designation", "phone", "email",
    "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name_branch",
)
QUOTE_MAX = 200


@dataclass
class Fact:
    key: str  # a PROFILE_KEYS entry, "valid_from", "valid_until", "doc_type" or "turnover:<FY>"
    value: str
    page: int
    quote: str
    source: str = "rule"  # rule | ai

    def as_json(self) -> dict:
        return asdict(self)


# --- formats -----------------------------------------------------------------------------------

_ENTITY = "ABCFGHLJPTK"  # 4th character of a PAN: the holder's type (C = company, F = firm, P = person ...)
PAN_RE = re.compile(rf"\b([A-Z]{{3}}[{_ENTITY}][A-Z]\d{{4}}[A-Z])\b")
GSTIN_RE = re.compile(rf"\b(\d{{2}}[A-Z]{{3}}[{_ENTITY}][A-Z]\d{{4}}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
CIN_RE = re.compile(r"\b([LU]\d{5}[A-Z]{2}(\d{4})(?:PLC|PTC|OPC|NPL|GOI|SGC|FLC|GAP|GAT|ULL|ULT|FTC)\d{6})\b")
UDYAM_RE = re.compile(r"\b(UDYAM-[A-Z]{2}-\d{2}-\d{7})\b")
IFSC_RE = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
PHONE_RE = re.compile(r"(?:mobile|mob\.?|phone|ph\.?|tel\.?|contact(?:\s*no\.?)?)\s*(?:no\.?)?\s*[:\-]?\s*((?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5})\b", re.I)
ACCOUNT_RE = re.compile(r"\b(?:a/?c|account)\s*(?:no\.?|number|num)\s*[:\-.]?\s*(\d[\d\s]{7,20}\d)\b", re.I)

_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum_ok(gstin: str) -> bool:
    """The 15th character of a GSTIN is a check character over the first 14 (base-36, alternating weights)."""
    if len(gstin) != 15 or any(c not in _GST_CHARS for c in gstin):
        return False
    total = 0
    for index, char in enumerate(gstin[:14]):
        product = _GST_CHARS.index(char) * (2 if index % 2 else 1)
        total += product // 36 + product % 36
    return _GST_CHARS[(36 - total % 36) % 36] == gstin[14]


# --- dates --------------------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_DATE_PATTERNS = (
    re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b"),  # 31/03/2027, 31-03-2027, 31.03.2027
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),  # 2027-03-31
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]{3,9})[,\s\-]+(\d{4})\b"),  # 31st March, 2027
    re.compile(r"\b([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b"),  # March 31, 2027
)


def find_dates(text: str) -> list[tuple[int, date]]:
    """(position, date) of every date in the text, in Indian day-first order."""
    found: list[tuple[int, date]] = []
    for kind, pattern in enumerate(_DATE_PATTERNS):
        for m in pattern.finditer(text):
            a, b, c = m.groups()
            try:
                if kind == 0:
                    day, month, year = int(a), int(b), int(c)
                elif kind == 1:
                    year, month, day = int(a), int(b), int(c)
                elif kind == 2:
                    day, month, year = int(a), _MONTHS.get(b[:3].lower(), 0), int(c)
                else:
                    month, day, year = _MONTHS.get(a[:3].lower(), 0), int(b), int(c)
                found.append((m.start(), date(year, month, day)))
            except ValueError:
                continue
    return sorted(found)


_VALID_UNTIL = re.compile(
    r"(valid\s*(?:up\s*to|upto|till|until|thru|through)|date\s*of\s*expiry|expiry\s*date|expires?\s*on|"
    r"valid\s*to|validity\s*(?:up\s*to|upto|till))\b",
    re.I,
)
_VALID_FROM = re.compile(r"(valid\s*from|date\s*of\s*(?:issue|registration|liability)|issued\s*on|effective\s*from|from\s*date)\b", re.I)
_PERIOD = re.compile(r"period\s*of\s*validity", re.I)


def _date_after(text: str, start: int, within: int = 80) -> tuple[date, int] | None:
    for pos, found in find_dates(text[start : start + within]):
        return found, start + pos
    return None


def _quote(text: str, start: int, end: int) -> str:
    left = text.rfind("\n", 0, start) + 1
    right = text.find("\n", end)
    right = len(text) if right == -1 else right
    return " ".join(text[left:right].split())[:QUOTE_MAX]


# --- document types -----------------------------------------------------------------------------

_DOC_TYPES = (
    ("GST certificate", re.compile(r"form\s*gst\s*reg-?0?6|goods\s+and\s+services\s+tax|registration\s+certificate.*gstin", re.I | re.S)),
    ("MSME/Udyam certificate", re.compile(r"udyam\s+registration|udyam-[a-z]{2}-\d{2}|ministry\s+of\s+micro,?\s+small", re.I)),
    ("Incorporation certificate", re.compile(r"certificate\s+of\s+incorporation|registrar\s+of\s+companies", re.I)),
    ("PAN card", re.compile(r"permanent\s+account\s+number|income\s+tax\s+department", re.I)),
    ("ISO certificate", re.compile(r"\bISO\s*(?:/IEC\s*)?\d{4,5}(?::\d{4})?\b", re.I)),
    ("CA turnover certificate", re.compile(r"turnover.{0,400}chartered\s+accountant|chartered\s+accountant.{0,400}turnover|\bUDIN\b", re.I | re.S)),
    ("Audited balance sheet", re.compile(r"balance\s+sheet\s+as\s+at|profit\s+(?:and|&)\s+loss", re.I)),
    ("EPF registration", re.compile(r"employees'?\s*provident\s+fund", re.I)),
    ("ESI registration", re.compile(r"employees'?\s*state\s+insurance", re.I)),
    ("Labour licence", re.compile(r"contract\s+labour.{0,80}licen[cs]e|licen[cs]e.{0,80}contract\s+labour", re.I | re.S)),
    ("Power of attorney", re.compile(r"power\s+of\s+attorney", re.I)),
    ("Work order", re.compile(r"\bwork\s+order\b|\bsupply\s+order\b|\bpurchase\s+order\b|letter\s+of\s+award", re.I)),
    ("Experience certificate", re.compile(r"completion\s+certificate|experience\s+certificate|satisfactory(?:ly)?\s+complet", re.I)),
)


def guess_doc_type(text: str) -> str | None:
    """The type whose mark appears first: an EPF letter that later mentions the Registrar of Companies is an EPF
    letter, not an incorporation certificate."""
    head = text[:6000]
    hits = [(m.start(), index, doc_type) for index, (doc_type, pattern) in enumerate(_DOC_TYPES) if (m := pattern.search(head))]
    return min(hits)[2] if hits else None


# Documents written about the company by someone else (a certification body, an auditor, a client): their emails and
# phone numbers are the writer's, not the company's.
THIRD_PARTY_TYPES = {"ISO certificate", "CA turnover certificate", "Audited balance sheet", "Work order", "Experience certificate"}


# --- labelled values ----------------------------------------------------------------------------

_LABELS = {
    "legal_name": re.compile(r"(?:legal\s+name(?:\s+of\s+business)?|name\s+of\s+(?:the\s+)?enterprise|name\s+of\s+(?:the\s+)?company|name\s+of\s+(?:the\s+)?firm)\s*[:\-]?\s*(.+)", re.I),
    "registered_address": re.compile(r"(?:address\s+of\s+principal\s+place\s+of\s+business|registered\s+(?:office\s+)?address|official\s+address\s+of\s+enterprise)\s*[:\-]?\s*(.*)", re.I),
    "bank_account_name": re.compile(r"(?:account\s+holder(?:'?s)?\s+name|a/?c\s+name|name\s+of\s+(?:the\s+)?account\s+holder|account\s+name)\s*[:\-]?\s*(.+)", re.I),
    "bank_name_branch": re.compile(r"(?:bank\s+name(?:\s*(?:and|&)\s*branch)?|name\s+of\s+(?:the\s+)?bank)\s*[:\-]?\s*(.+)", re.I),
}
_INCORPORATED = re.compile(r"(?:hereby\s+)?certif(?:y|ied)\s+that\s+(.{3,120}?)\s+is\s+incorporated", re.I | re.S)
_NAME_NOISE = re.compile(r"^(?:m/?s\.?\s+)", re.I)
_ADDRESS_STOP = re.compile(r"^(?:date\s+of|type\s+of|constitution|period\s+of|trade\s+name|particulars|approving|signature|\d+\.(?:\s|$))", re.I)


def _label_value(key: str, text: str) -> tuple[str, int, int] | None:
    match = _LABELS[key].search(text)
    if not match:
        return None
    value = match.group(1).strip(" :-\t")
    end = match.end()
    if key == "registered_address":
        # Addresses run over several lines; read on until the next label.
        lines = [value] if value else []
        for line in text[end:].split("\n")[1:6]:
            line = line.strip()
            if not line or _ADDRESS_STOP.match(line) or len(line) > 160:
                break
            lines.append(line)
            end = text.find(line, end) + len(line)
        value = ", ".join(lines)
    value = " ".join(value.split()).strip(" ,;:-")
    if key in ("legal_name", "bank_account_name"):
        value = _NAME_NOISE.sub("", value)
    if len(value) < 3 or len(value) > 300:
        return None
    return value, match.start(), end


def _turnover_amount(text: str) -> Decimal | None:
    """'Rs. 1,23,45,678.00' -> 12345678.00; '2.50 Crore' -> 25000000; '45.5 lakh' -> 4550000."""
    m = re.search(r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr\.?|lakhs?|lacs?)?", text, re.I)
    if not m:
        return None
    try:
        amount = Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    unit = (m.group(2) or "").lower()
    if unit.startswith("cr"):
        amount *= 10_000_000
    elif unit.startswith(("lakh", "lac")):
        amount *= 100_000
    return amount


_FY = re.compile(r"\b(?:F\.?\s*Y\.?\s*)?(20\d{2})\s*[-–/]\s*(20)?(\d{2})\b")


def turnover_years(text: str) -> list[tuple[str, Decimal, str]]:
    """(financial year, amount, the line) for lines that name one financial year and an amount after it."""
    rows: dict[str, tuple[str, Decimal, str]] = {}
    for line in text.split("\n"):
        years = list(_FY.finditer(line))
        if len(years) != 1:
            continue
        m = years[0]
        start, short = int(m.group(1)), int(m.group(3))
        if (start + 1) % 100 != short:
            continue
        amount = _turnover_amount(line[m.end():])
        if amount is None or amount < 10_000:  # serial numbers and percentages are not turnover
            continue
        fy = f"{start}-{short:02d}"
        rows.setdefault(fy, (fy, amount.quantize(Decimal("0.01")), " ".join(line.split())[:QUOTE_MAX]))
    return sorted(rows.values())


# --- reading one document -----------------------------------------------------------------------


def read_facts(pages: list[PageText]) -> list[Fact]:
    """Everything the rules find, first occurrence of each key."""
    facts: dict[str, Fact] = {}

    def add(key: str, value: str, page: int, quote: str) -> None:
        facts.setdefault(key, Fact(key=key, value=value, page=page, quote=quote))

    full = "\n".join(p.text for p in pages)
    doc_type = guess_doc_type(full)
    if doc_type:
        first = next((p for p in pages if guess_doc_type(p.text) == doc_type), pages[0] if pages else None)
        if first is not None:
            add("doc_type", doc_type, first.page, doc_type)

    for page in pages:
        text = page.text
        upper = text.upper()
        for m in GSTIN_RE.finditer(upper):
            if gstin_checksum_ok(m.group(1)):
                add("gstin", m.group(1), page.page, _quote(text, m.start(), m.end()))
                add("pan", m.group(1)[2:12], page.page, _quote(text, m.start(), m.end()))
        for m in CIN_RE.finditer(upper):
            add("cin", m.group(1), page.page, _quote(text, m.start(), m.end()))
            add("year_of_incorporation", m.group(2), page.page, _quote(text, m.start(), m.end()))
        for m in UDYAM_RE.finditer(upper):
            add("udyam", m.group(1), page.page, _quote(text, m.start(), m.end()))
        if "gstin" not in facts:
            for m in PAN_RE.finditer(upper):
                add("pan", m.group(1), page.page, _quote(text, m.start(), m.end()))
                break
        for m in re.finditer(r"IFSC", upper):
            if ifsc := IFSC_RE.search(upper, m.end(), m.end() + 40):
                add("bank_ifsc", ifsc.group(1), page.page, _quote(text, m.start(), ifsc.end()))
                break
        if m := ACCOUNT_RE.search(text):
            add("bank_account_number", re.sub(r"\s", "", m.group(1)), page.page, _quote(text, m.start(), m.end()))
        if doc_type not in THIRD_PARTY_TYPES:
            if m := EMAIL_RE.search(text):
                add("email", m.group(1).lower(), page.page, _quote(text, m.start(), m.end()))
            if m := PHONE_RE.search(text):
                add("phone", re.sub(r"[\s-]", "", m.group(1)), page.page, _quote(text, m.start(), m.end()))
        for key in _LABELS:
            if key not in facts and (found := _label_value(key, text)):
                value, start, end = found
                add(key, value, page.page, _quote(text, start, min(end, start + QUOTE_MAX)))
        if "legal_name" not in facts and (m := _INCORPORATED.search(text)):
            name = " ".join(m.group(1).split()).strip(" ,")
            if 3 <= len(name) <= 200:
                add("legal_name", name, page.page, _quote(text, m.start(), m.end()))

        # Validity: "Period of Validity From 01/04/2024 To 31/03/2027", "Valid upto 14-08-2027", "Expiry Date: ..."
        if m := _PERIOD.search(text):
            dates = [d for _, d in find_dates(text[m.end() : m.end() + 160])]
            if len(dates) >= 2:
                add("valid_from", dates[0].isoformat(), page.page, _quote(text, m.start(), m.end() + 60))
                add("valid_until", dates[1].isoformat(), page.page, _quote(text, m.start(), m.end() + 60))
        for m in _VALID_UNTIL.finditer(text):
            if hit := _date_after(text, m.end()):
                add("valid_until", hit[0].isoformat(), page.page, _quote(text, m.start(), hit[1]))
                break
        for m in _VALID_FROM.finditer(text):
            if hit := _date_after(text, m.end()):
                add("valid_from", hit[0].isoformat(), page.page, _quote(text, m.start(), hit[1]))
                break

    if doc_type in ("CA turnover certificate", "Audited balance sheet"):
        for page in pages:
            for fy, amount, line in turnover_years(page.text):
                add(f"turnover:{fy}", str(amount), page.page, line)

    # A licence that ran out before it began is a misread: keep neither date.
    if "valid_from" in facts and "valid_until" in facts and facts["valid_until"].value < facts["valid_from"].value:
        facts.pop("valid_from")
    return list(facts.values())
