"""Step 2, identify: the annexure as a list of items: fields to fill, tables, declarations, attachments to enclose
and where to sign. Every item keeps its page and the exact text (`quote`) it came from; an item whose quote isn't
on its page is dropped, so nothing invented reaches the document.

Claude reads the form when AI is on; otherwise (or when Claude fails) the rules below do, marked "basic".
"""

import re
import uuid
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import AiError, ai_enabled, structured
from app.ai.reading import documents_content, quote_found
from app.annexures import steps
from app.annexures.jobs import STEP_RUNNERS
from app.annexures.read import annexure_pages
from app.files.store import FileStore
from app.models import Annexure
from app.reading.convert import PageText

KINDS = ("field", "table", "declaration", "attachment", "signature")
AsksFor = Literal["experience", "turnover", "directors", "other"]
MAX_CHARS = 30_000
QUOTE_MAX = 300

# --- rules -------------------------------------------------------------------------------------

_BLANK = r"(?:_{3,}|\.{4,}|…{2,})"
_FIELD_LINE = re.compile(rf"^\s*(?:\(?[0-9ivx]{{1,4}}[.)]\s*)?(?P<label>[A-Za-z(][^_:]{{1,118}}?)\s*[:\-–]?\s*{_BLANK}")
_FIELD_COLON = re.compile(r"^\s*(?:\(?[0-9ivx]{1,4}[.)]\s*)?(?P<label>[A-Za-z(][^:]{1,80}?)\s*:\s*$")
_DECLARATION = re.compile(r"\b(?:hereby|declare|undertake|certify|affirm|solemnly)\b", re.I)
_ATTACHMENT = re.compile(r"\b(?:enclose|enclosed|attach|attached|copy of|copies of|self[- ]attested)\b", re.I)
_SIGNATURE = re.compile(r"\b(?:signature|seal|stamp)\b", re.I)
_PARTS = {
    "sign": re.compile(r"\bsignature\b", re.I), "seal": re.compile(r"\b(?:seal|stamp)\b", re.I),
    "date": re.compile(r"\bdate\b", re.I), "place": re.compile(r"\bplace\b", re.I),
    "name": re.compile(r"\bname\b", re.I), "designation": re.compile(r"\bdesignation\b", re.I),
}
# Short phrases a form uses for the documents it wants enclosed (the Library's types).
ATTACHMENT_TYPES = (
    ("GST certificate", re.compile(r"\bGST(?:IN)?\b", re.I)),
    ("PAN card", re.compile(r"\bPAN\b|permanent account number", re.I)),
    ("MSME/Udyam certificate", re.compile(r"\budyam\b|\bMSME\b|\bNSIC\b", re.I)),
    ("Incorporation certificate", re.compile(r"incorporation|registration of (?:the )?(?:firm|company)", re.I)),
    ("ISO certificate", re.compile(r"\bISO\b", re.I)),
    ("CA turnover certificate", re.compile(r"turnover|chartered accountant", re.I)),
    ("Audited balance sheet", re.compile(r"balance sheet|audited", re.I)),
    ("EPF registration", re.compile(r"\bEPF\b|provident fund", re.I)),
    ("ESI registration", re.compile(r"\bESIC?\b|state insurance", re.I)),
    ("Labour licence", re.compile(r"labour licen[cs]e", re.I)),
    ("Power of attorney", re.compile(r"power of attorney|authori[sz]ation letter", re.I)),
    ("Experience certificate", re.compile(r"completion certificate|experience certificate|performance certificate", re.I)),
    ("Work order", re.compile(r"work order|purchase order|letter of award", re.I)),
    ("No-blacklisting declaration", re.compile(r"black ?list|debar", re.I)),
)
_ASKS = (
    ("turnover", re.compile(r"turnover|financial year|\bF\.?Y\b", re.I)),
    ("directors", re.compile(r"director|partner|\bDIN\b|proprietor", re.I)),
    ("experience", re.compile(r"\bwork|order|client|project|completion|completed", re.I)),
)


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _item(kind: str, label: str, quote: str, page: int, **extra) -> dict:
    return {"id": _new_id(), "kind": kind, "label": label.strip()[:200], "quote": quote.strip()[:QUOTE_MAX], "page": page,
            "state": "pending", "edited_by_person": False, **extra}


def attachment_doc_type(text: str) -> str | None:
    return next((doc_type for doc_type, pattern in ATTACHMENT_TYPES if pattern.search(text)), None)


def asks_for(text: str) -> str:
    return next((kind for kind, pattern in _ASKS if pattern.search(text)), "other")


def _table_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def identify_with_rules(pages: list[PageText]) -> list[dict]:
    """The form's items found by its layout: "Label : ____", "| a | b |" rows, declarations, enclosures, signatures."""
    items: list[dict] = []
    for page in pages:
        lines = page.text.split("\n")
        signature: dict | None = None
        previous = ""
        seen: list[str] = []  # the lines before this one, for a caption wrapped over several lines
        index = 0
        while index < len(lines):
            line = lines[index].strip()
            index += 1
            if not line:
                continue
            seen.append(line)
            if line.count("|") >= 2:
                rows = [line]
                while index < len(lines) and lines[index].count("|") >= 2:
                    rows.append(lines[index].strip())
                    index += 1
                columns = [c for c in _table_cells(rows[0]) if c]
                caption = previous
                back = len(seen) - 3  # seen[-1] is this row, seen[-2] is `previous`
                while (caption and back >= 0 and len(caption) < 300 and not re.match(r"^\s*(?:\d+|[a-z]|[ivx]+)[.)]\s", caption, re.I)
                       and not seen[back].endswith((".", ":", ";", "|", "_"))
                       and not (_FIELD_LINE.match(seen[back]) or _FIELD_COLON.match(seen[back]))):
                    caption = f"{seen[back]} {caption}"
                    back -= 1
                label = caption.rstrip(":") or "Table"
                # "Details of similar works:" just above a table is its caption, not a field to fill.
                if items and items[-1]["kind"] == "field" and items[-1]["quote"] == previous[:QUOTE_MAX] and previous.endswith(":"):
                    items.pop()
                items.append(_item("table", label, rows[0], page.page, columns=columns, rows=[],
                                   asks_for=asks_for(f"{caption} {rows[0]}"), conditions=caption or None))
                previous = line
                continue
            if _SIGNATURE.search(line) and len(line) <= 160:
                parts = [name for name, pattern in _PARTS.items() if pattern.search(line)]
                if signature is None:
                    signature = _item("signature", "Signature", line, page.page, parts=parts)
                    items.append(signature)
                else:
                    signature["parts"] = sorted(set(signature["parts"]) | set(parts))
                previous = line
                continue
            if signature is not None and re.match(r"^\s*(?:date|place|name|designation)\b", line, re.I):
                signature["parts"] = sorted(set(signature["parts"]) | {n for n, p in _PARTS.items() if p.search(line)})
                previous = line
                continue
            if _ATTACHMENT.search(line) and not _FIELD_LINE.match(line):
                items.append(_item("attachment", line[:120], line, page.page, doc_type=attachment_doc_type(line),
                                   library_document_id=None))
            elif _DECLARATION.search(line) and not _FIELD_LINE.match(line):
                items.append(_item("declaration", line[:120], line, page.page))
            elif m := (_FIELD_LINE.match(line) or _FIELD_COLON.match(line)):
                label = m.group("label").strip(" :-–")
                if label:
                    items.append(_item("field", label, line, page.page, key=None, value=None, source=None))
            previous = line
    for order, item in enumerate(items):
        item["order"] = order
    return items


# --- Claude ------------------------------------------------------------------------------------

SYSTEM = """You read one form from an Indian government tender (an annexure, appendix, proforma or format) that a \
bidding company must fill in. The text may come from OCR. It is given as <page n=".."> blocks.

List every item of the form, in the form's order:
- field: a question or blank the bidder fills in (name of bidder, address, GSTIN, a date, a yes/no choice, ...). \
`label`: the question as the form words it, short.
- table: a table the bidder fills in. `columns`: its column headings as written. `asks_for`: experience (past \
works, orders, projects), turnover (yearly turnover or financial figures), directors (directors, partners, \
owners) or other. `conditions`: for experience tables, the conditions the works must meet as written (period, \
minimum value, kind of work), else empty.
- declaration: a statement the bidder affirms or undertakes ("I/We hereby declare ...").
- attachment: a document the form asks to be enclosed or attached. `doc_type`: the closest of GST certificate, \
PAN card, MSME/Udyam certificate, Incorporation certificate, ISO certificate, CA turnover certificate, Audited \
balance sheet, EPF registration, ESI registration, Labour licence, Power of attorney, Experience certificate, Work \
order, No-blacklisting declaration, Other.
- signature: where the bidder signs. `parts`: which of sign, seal, date, place, name, designation it asks for.

For every item give the page and `quote`: the exact text of the form it comes from (copied character for \
character, at most 200 characters; for a field, the line with its blank). Do not fill anything in. Do not list \
instructions to the bidder that ask for nothing."""


class AiItem(BaseModel):
    kind: Literal["field", "table", "declaration", "attachment", "signature"]
    label: str
    quote: str
    page: int
    columns: list[str] = []
    asks_for: AsksFor | None = None
    conditions: str | None = None
    doc_type: str | None = None
    parts: list[str] = []


class IdentifiedItems(BaseModel):
    items: list[AiItem]


async def identify_with_ai(pages: list[PageText]) -> tuple[list[dict], bool]:
    """The items Claude finds, and whether the text had to be cut to fit (items past the cut are not found)."""
    text, cut = documents_content([("annexure", pages)], MAX_CHARS)
    answer = await structured(SYSTEM, [{"type": "text", "text": text}, {"type": "text", "text": "List this form's items."}],
                              IdentifiedItems, effort="medium")
    items: list[dict] = []
    for order, ai in enumerate(answer.items):
        extra: dict = {}
        if ai.kind == "field":
            extra = {"key": None, "value": None, "source": None}
        elif ai.kind == "table":
            extra = {"columns": [c.strip() for c in ai.columns if c.strip()], "rows": [], "asks_for": ai.asks_for or "other",
                     "conditions": (ai.conditions or "").strip() or None}
        elif ai.kind == "attachment":
            extra = {"doc_type": ai.doc_type if ai.doc_type and ai.doc_type != "Other" else attachment_doc_type(ai.quote),
                     "library_document_id": None}
        elif ai.kind == "signature":
            extra = {"parts": [p for p in ai.parts if p in _PARTS]}
        items.append({**_item(ai.kind, ai.label, ai.quote, ai.page, **extra), "order": order})
    return items, cut


# --- checks and carrying a person's edits over ----------------------------------------------------


def keep_grounded(items: list[dict], pages: list[PageText]) -> tuple[list[dict], int]:
    """Items whose quote is on their page, and how many were dropped."""
    kept = [i for i in items if quote_found(i.get("quote", ""), pages, i.get("page") or 0)]
    return kept, len(items) - len(kept)


def _norm(text) -> str:
    return re.sub(r"\W+", " ", str(text or "")).strip().lower()


CARRIED = ("value", "state", "source", "rows", "library_document_id", "selected_experience_ids", "key")


def carry_over_edits(old: list[dict], new: list[dict]) -> tuple[list[dict], list[dict]]:
    """A person's edits move to the same item in a fresh reading (same kind, label and quote). Edits whose item
    is gone come back as orphans for the person to re-apply or drop: never lost silently."""
    by_key = {(i["kind"], _norm(i.get("label")), _norm(i.get("quote"))): i for i in new}
    orphans: list[dict] = []
    for item in old:
        if not (item.get("edited_by_person") or item.get("selected_experience_ids")):
            continue
        target = by_key.get((item["kind"], _norm(item.get("label")), _norm(item.get("quote"))))
        if target is None:
            orphan = {"label": item.get("label"), "kind": item["kind"], "quote": item.get("quote"), "value": item.get("value")}
            orphan.update({k: item[k] for k in ("rows", "library_document_id", "selected_experience_ids", "state") if item.get(k) not in (None, "", [], "pending")})
            orphans.append(orphan)
            continue
        for key in CARRIED:
            if key in item:
                target[key] = item[key]
        target["edited_by_person"] = bool(item.get("edited_by_person"))
    return new, orphans


def _count(items: list[dict]) -> str:
    names = {"field": "field", "table": "table", "declaration": "declaration", "attachment": "attachment", "signature": "signature"}
    parts = []
    for kind in KINDS:
        n = sum(1 for i in items if i["kind"] == kind)
        if n:
            parts.append(f"{n} {names[kind]}{'s' if n != 1 else ''}")
    return ", ".join(parts)


async def run_identify(session: AsyncSession, store: FileStore, a: Annexure) -> str | None:
    pages = await annexure_pages(session, store, a) or []
    mode = "basic"
    note = ""
    cut = False
    if ai_enabled():
        try:
            items, cut = await identify_with_ai(pages)
            mode = "ai"
        except AiError as exc:
            items = identify_with_rules(pages)
            note = f" Basic reading: AI was unavailable ({exc})."
    else:
        items = identify_with_rules(pages)
    items, dropped = keep_grounded(items, pages)
    items, orphans = carry_over_edits(a.items or [], items)
    a.items = items
    a.reading_mode = mode
    if orphans:
        a.orphaned_edits = [*(a.orphaned_edits or []), *orphans]
    steps._set(a, "identify", dropped=dropped, cut=cut)
    if not items:
        steps.needs_attention(a, "identify", "No fields, tables or declarations were found in this annexure." + note)
        return None
    return f"Found {_count(items)}." + note


STEP_RUNNERS["identify"] = run_identify
