"""Steps 4 and 5, fill and ready: the annexure written out in the authority's own wording with the matched values,
then rendered to Word and PDF for a person to review.

The layout (the form's text with a placeholder where each item's answer goes) comes from Claude, or from the rules
when AI is off; values are put in by code, never by the model. Only a matched value with a source is used; anything
else prints as a highlighted blank. An item missing from the layout is appended under "Items to complete", so
nothing identified is lost.
"""

import re

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import AiError, ai_enabled, structured
from app.annexures import steps
from app.annexures.jobs import STEP_RUNNERS
from app.annexures.read import annexure_pages
from app.drafting.fill import BLANK
from app.files.store import FileStore
from app.models import Annexure, BidDocument

_PLACEHOLDER = re.compile(r"\{\{(item|table):([A-Za-z0-9_-]{1,40})\}\}")
_RUN = re.compile(r"(?:_{3,}|\.{6,}|…{3,})")
LAYOUT_KEY = "_layout"  # kept in Annexure.steps so filling again after an edit reuses the layout


def _norm(text) -> str:
    return re.sub(r"\W+", " ", str(text or "")).strip().lower()


def _usable(item: dict) -> bool:
    return item.get("state") == "matched" and item.get("value") not in (None, "") and bool(item.get("source"))


def _table_markup(item: dict) -> tuple[str, bool]:
    columns = item.get("columns") or ["Details"]
    rows = item.get("rows") or []
    lines = ["| " + " | ".join(columns) + " |"]
    for row in rows or [[BLANK] * len(columns)]:
        cells = [(c if str(c).strip() else BLANK) for c in row] + [BLANK] * (len(columns) - len(row))
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in cells[: len(columns)]) + " |")
    return "\n".join(lines), bool(rows)


def substitute(layout: str, items: list[dict]) -> tuple[str, list[str]]:
    """Values into the layout. Returns the body and the labels left blank. Unknown placeholders are dropped."""
    by_id = {i["id"]: i for i in items}
    missing: list[str] = []

    def put(m: re.Match) -> str:
        kind, item_id = m.groups()
        item = by_id.get(item_id)
        if item is None:
            return ""
        if kind == "table":
            markup, filled = _table_markup(item)
            if not filled:
                missing.append(item.get("label") or "Table")
            return "\n" + markup + "\n"
        if _usable(item):
            return str(item["value"]).replace("\n", " ")
        missing.append(item.get("label") or "Field")
        return BLANK

    body = _PLACEHOLDER.sub(put, layout)
    return re.sub(r"\n{3,}", "\n\n", body).strip() + "\n", list(dict.fromkeys(missing))


def missing_from_layout(layout: str, items: list[dict]) -> list[str]:
    """Ids of items the layout has no place for (fields and tables by placeholder, the signature by its block,
    declarations by their words)."""
    placed = {m.group(2) for m in _PLACEHOLDER.finditer(layout)}
    flat = _norm(layout)
    lost = []
    for item in items:
        kind = item["kind"]
        if kind in ("field", "table") and item["id"] not in placed:
            lost.append(item["id"])
        elif kind == "signature" and "[[signature]]" not in layout:
            lost.append(item["id"])
        elif kind == "declaration" and _norm(item.get("quote"))[:80] not in flat:
            lost.append(item["id"])
    return lost


def compose(layout: str, items: list[dict]) -> tuple[str, list[str]]:
    """The layout with anything it left out appended under "Items to complete", then filled in."""
    lost = set(missing_from_layout(layout, items))
    if lost:
        extra = ["", "## Items to complete", ""]
        for item in items:
            if item["id"] not in lost:
                continue
            if item["kind"] == "field":
                extra.append(f"{item.get('label')}: {{{{item:{item['id']}}}}}")
            elif item["kind"] == "table":
                extra += [item.get("label") or "Table", f"{{{{table:{item['id']}}}}}"]
            elif item["kind"] == "declaration":
                extra.append(item.get("quote") or item.get("label") or "")
            elif item["kind"] == "signature":
                extra.append("[[signature]]")
            extra.append("")
        layout = layout.rstrip() + "\n" + "\n".join(extra)
    return substitute(layout, items)


def layout_with_rules(form_text: str, items: list[dict]) -> str:
    """The form's own lines with each field's blank, each table and the signature replaced by placeholders."""
    lines = [line.rstrip() for line in form_text.replace("\r\n", "\n").split("\n")]
    by_line: dict[int, list[dict]] = {}
    norm_lines = [_norm(line) for line in lines]
    for item in items:
        quote = _norm(item.get("quote"))
        index = next((i for i, line in enumerate(norm_lines) if quote and (quote in line or line and line in quote)), None)
        if index is not None:
            by_line.setdefault(index, []).append(item)
    out: list[str] = []
    title_done = False
    signature_done = False
    for index, line in enumerate(lines):
        here = by_line.get(index, [])
        if not title_done and line.strip():
            out.append(f"# {line.strip()}")
            title_done = True
            continue
        table = next((i for i in here if i["kind"] == "table"), None)
        if table is not None:
            out += ["", f"{{{{table:{table['id']}}}}}", ""]
            continue
        if any(i["kind"] == "signature" for i in here):
            if not signature_done:
                out += ["", "[[signature]]"]
                signature_done = True
            continue
        for item in (i for i in here if i["kind"] == "field"):
            placeholder = f"{{{{item:{item['id']}}}}}"
            line = _RUN.sub(placeholder, line, count=1) if _RUN.search(line) else f"{line.rstrip(' :')}: {placeholder}"
        out.append(_RUN.sub(BLANK, line))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


LAYOUT_SYSTEM = """You lay out one form from an Indian government tender so a program can fill it in. You get the \
form's text (it may come from OCR) and the list of its items, each with an id.

Write the form out completely in its own wording, numbering and order (do not summarise, shorten or reword), \
using this markup: "# " for the title, "## " for subheadings, a blank line between paragraphs. Where a field's \
answer goes, write {{item:<id>}} instead of the blank. Where a table goes, write {{table:<id>}} on its own line \
instead of the table. Where the bidder signs, write [[signature]] on its own line (it prints the name, \
designation, date, place, signature and seal, so leave those lines out). Never write any value yourself: no \
names, numbers or dates. Leave out instructions meant only for the bidder ("to be given on letterhead")."""


class Layout(BaseModel):
    body: str


async def layout_with_ai(form_text: str, items: list[dict]) -> str:
    listed = "\n".join(f'- id {i["id"]} ({i["kind"]}): {i.get("label")} | "{i.get("quote")}"' for i in items)
    answer = await structured(
        LAYOUT_SYSTEM, [{"type": "text", "text": f"<form>\n{form_text}\n</form>"}, {"type": "text", "text": f"<items>\n{listed}\n</items>"}],
        Layout, effort="medium",
    )
    return answer.body


async def run_fill(session: AsyncSession, store: FileStore, a: Annexure) -> str | None:
    items = list(a.items or [])
    ids = sorted(i["id"] for i in items)
    kept = (a.steps or {}).get(LAYOUT_KEY) or {}
    note = ""
    if kept.get("item_ids") == ids and kept.get("text"):
        layout = kept["text"]
    else:
        pages = await annexure_pages(session, store, a) or []
        form_text = "\n".join(p.text for p in pages)
        layout = ""
        if ai_enabled():
            try:
                layout = await layout_with_ai(form_text, items)
            except AiError as exc:
                note = f" Laid out by the rules: AI was unavailable ({exc})."
        if not layout.strip():
            layout = layout_with_rules(form_text, items)
        a.steps = {**(a.steps or {}), LAYOUT_KEY: {"item_ids": ids, "text": layout}}
    body, missing = compose(layout, items)
    # Lock the row and read the document id it holds now: two runs at once must not make two documents.
    current = await session.scalar(select(Annexure.bid_document_id).where(Annexure.id == a.id).with_for_update())
    doc = await session.get(BidDocument, current) if current else None
    if doc is None or doc.removed_at is not None:
        doc = BidDocument(company_id=a.company_id, tender_id=a.tender_id, source="annexure", title=a.title[:300], body=body,
                          missing=missing[:50], extracted_item_id=a.extracted_item_id, created_by=a.created_by)
        session.add(doc)
        await session.flush()
        a.bid_document_id = doc.id
    else:
        doc.body, doc.missing, doc.title = body, missing[:50], a.title[:300]
    blanks = len(missing)
    return (f"Filled; {blanks} blank{'s' if blanks != 1 else ''} left for you." if blanks else "Filled; no blanks left.") + note


def review_lines(a: Annexure, doc: BidDocument) -> list[str]:
    """What a person must still do before submitting: blanks, documents to enclose, where to sign."""
    lines = [f"Fill in: {label}" for label in (doc.missing or [])]
    for item in a.items or []:
        if item["kind"] == "attachment":
            have = item.get("library_title")
            want = item.get("doc_type") or item.get("label")
            if have and not item.get("expired"):
                lines.append(f"Enclose: {want}" + (f" (Library: {have})" if have.strip().lower() != str(want).strip().lower() else ""))
            elif have:
                lines.append(f"Enclose: {want} (the Library copy has expired: upload a current one)")
            else:
                lines.append(f"Enclose: {want} (not in the Library yet)")
        elif item["kind"] == "signature":
            parts = ", ".join(item.get("parts") or ["sign"])
            lines.append(f"Sign: {item.get('quote') or 'where marked'} ({parts})")
    return lines


async def run_ready(session: AsyncSession, store: FileStore, a: Annexure) -> str | None:
    from app.drafting.routes import render_bid_document

    doc = await session.get(BidDocument, a.bid_document_id) if a.bid_document_id else None
    if doc is None:
        steps.needs_attention(a, "ready", "There is no filled document yet: fill the annexure first.")
        return None
    for fmt in ("pdf", "docx"):
        await render_bid_document(session, store, a.company_id, doc, fmt)
    return "Word and PDF ready for review."


STEP_RUNNERS["fill"] = run_fill
STEP_RUNNERS["ready"] = run_ready
