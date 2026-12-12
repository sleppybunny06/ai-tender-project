"""Filling an annexure from its matched items, and the Word/PDF output for review."""

import io
import uuid

import pymupdf
from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from sqlalchemy import select

from app.annexures import fill as annexure_fill
from app.annexures import identify, match
from app.annexures.fill import compose, layout_with_rules, missing_from_layout, run_fill, run_ready, substitute
from app.annexures.identify import run_identify
from app.annexures.match import run_match
from app.annexures.read import run_read
from app.drafting.fill import BLANK
from app.drafting.render import parse, to_docx, to_pdf
from app.models import Annexure, BidDocument, CompanyProfile
from tests.reading_fixtures import make_pdf

FORM = """ANNEXURE-C
FORMAT OF BIDDER'S PARTICULARS
1. Name of the Bidder : ____________
2. CIN : ____________
3. Details of similar works:
| S.No | Name of client | Name of work |
4. I/We hereby declare that the information given above is true and correct.
Signature of authorised signatory with seal
"""


def field(id_, label, value=None, state="needs_input", source=None):
    return {"id": id_, "kind": "field", "label": label, "quote": f"{label} : ____", "page": 1, "state": state,
            "value": value, "source": source, "edited_by_person": False}


NAME = field("f1", "Name of the Bidder", "Demo IT Solutions Pvt Ltd", "matched", {"type": "profile", "ref": "company.legal_name"})
CIN = field("f2", "CIN")
TABLE = {"id": "t1", "kind": "table", "label": "Similar works", "quote": "| S.No | Name of client | Name of work |", "page": 1,
         "columns": ["S.No", "Name of client", "Name of work"], "rows": [["1", "JUIDCO", "CCTV"]], "state": "matched",
         "source": {"type": "experience"}, "edited_by_person": False}


def test_substitute_fills_values_and_blanks():
    body, missing = substitute("Name: {{item:f1}}\nCIN: {{item:f2}}\nGhost: {{item:zzz}}", [NAME, CIN])
    assert "Name: Demo IT Solutions Pvt Ltd" in body and f"CIN: {BLANK}" in body
    assert "zzz" not in body and "{{" not in body
    assert missing == ["CIN"]


def test_no_value_without_source():
    sneaky = field("f3", "PAN", "ABCDE1234F", "matched", None)
    body, missing = substitute("PAN: {{item:f3}}", [sneaky])
    assert "ABCDE1234F" not in body and missing == ["PAN"]


def test_tables_render_as_rows():
    body, missing = substitute("{{table:t1}}", [TABLE])
    assert "| S.No | Name of client | Name of work |" in body and "| 1 | JUIDCO | CCTV |" in body and missing == []
    empty = {**TABLE, "rows": [], "state": "needs_input"}
    body, missing = substitute("{{table:t1}}", [empty])
    assert f"| {BLANK} | {BLANK} | {BLANK} |" in body and missing == ["Similar works"]


def test_item_missing_from_ai_layout_is_appended():
    layout = "# ANNEXURE-C\nName: {{item:f1}}"
    lost = missing_from_layout(layout, [NAME, CIN, TABLE])
    assert lost == ["f2", "t1"]
    body, missing = compose(layout, [NAME, CIN, TABLE])
    assert "## Items to complete" in body and f"CIN: {BLANK}" in body and "| 1 | JUIDCO | CCTV |" in body
    assert missing == ["CIN"]


def test_layout_with_rules_places_every_item():
    items = identify.identify_with_rules([identify.PageText(page=1, text=FORM, method="text")])
    layout = layout_with_rules(FORM, items)
    assert layout.startswith("# ANNEXURE-C")
    assert missing_from_layout(layout, items) == []
    assert "[[signature]]" in layout and "____" not in layout


def test_docx_highlights_blanks():
    data = to_docx(parse(f"Name: {BLANK}\n\n| a | b |\n| {BLANK} | x |"), {}, [])
    doc = Document(io.BytesIO(data))
    runs = [r for p in doc.paragraphs for r in p.runs] + [r for t in doc.tables for c in t._cells for p in c.paragraphs for r in p.runs]
    blanks = [r for r in runs if r.text == BLANK]
    assert len(blanks) == 2 and all(r.font.highlight_color == WD_COLOR_INDEX.YELLOW for r in blanks)


def test_pdf_and_docx_render_with_review_box():
    review = ["Fill in: CIN", "Enclose: GST certificate", "Sign: Signature of authorised signatory with seal"]
    pdf = to_pdf(parse(f"# Form\nName: {BLANK}"), {}, [], review=review)
    text = "".join(page.get_text() for page in pymupdf.open(stream=pdf, filetype="pdf"))
    text = text.replace("\ufb01", "fi")  # PDF text extraction keeps the "fi" ligature
    assert "Before submitting" in text and "Enclose: GST certificate" in text
    docx = Document(io.BytesIO(to_docx(parse("# Form"), {}, [], review=review)))
    cells = [c.text for t in docx.tables for c in t._cells]
    assert any("Before submitting" in c and "Fill in: CIN" in c for c in cells)


async def test_fill_creates_bid_document_linked_to_annexure(fclient, admin_user, auth_headers, session, store, company, monkeypatch):
    for module in (identify, match, annexure_fill):
        monkeypatch.setattr(module, "ai_enabled", lambda: False)
    session.add(CompanyProfile(company_id=company.id, legal_name="Demo IT Solutions Pvt Ltd", signatory_name="A. Kumar",
                               signatory_designation="Director",
                               experience=[{"id": "w1", "client": "JUIDCO", "work": "CCTV", "completion_date": "2024-03-31"}]))
    await session.commit()
    r = await fclient.post("/annexures", headers=auth_headers(admin_user), files={"file": ("c.pdf", make_pdf(FORM), "application/pdf")})
    a = await session.get(Annexure, uuid.UUID(r.json()["id"]))
    for runner in (run_read, run_identify, run_match):
        await runner(session, store, a)
    message = await run_fill(session, store, a)
    doc = await session.get(BidDocument, a.bid_document_id)
    assert doc.source == "annexure" and doc.title == a.title and doc.company_id == company.id
    assert "Demo IT Solutions Pvt Ltd" in doc.body and "| 1 | JUIDCO | CCTV |" in doc.body and "[[signature]]" in doc.body
    assert doc.missing == ["CIN"] and "1 blank" in message
    # Filling again updates the same document
    await run_fill(session, store, a)
    assert len((await session.scalars(select(BidDocument).where(BidDocument.source == "annexure"))).all()) == 1
    assert await run_ready(session, store, a) == "Word and PDF ready for review."
    h = auth_headers(admin_user)
    for fmt in ("pdf", "docx"):
        got = await fclient.get(f"/bid-documents/{doc.id}/file?format={fmt}", headers=h)
        assert got.status_code == 200 and len(got.content) > 1000


async def test_ai_layout_is_used_and_kept_for_refill(fclient, admin_user, auth_headers, session, store, company, monkeypatch):
    calls = []

    async def fake_structured(system, content, schema, effort=None):
        calls.append(1)
        return schema(body="# ANNEXURE-C\nName of the Bidder: {{item:%s}}\n[[signature]]" % a.items[0]["id"])

    for module in (identify, match):
        monkeypatch.setattr(module, "ai_enabled", lambda: False)
    monkeypatch.setattr(annexure_fill, "ai_enabled", lambda: True)
    monkeypatch.setattr(annexure_fill, "structured", fake_structured)
    r = await fclient.post("/annexures", headers=auth_headers(admin_user), files={"file": ("c.pdf", make_pdf(FORM), "application/pdf")})
    a = await session.get(Annexure, uuid.UUID(r.json()["id"]))
    for runner in (run_read, run_identify, run_match):
        await runner(session, store, a)
    await run_fill(session, store, a)
    await run_fill(session, store, a)
    assert len(calls) == 1  # the layout is reused while the items are the same
    doc = await session.get(BidDocument, a.bid_document_id)
    assert "## Items to complete" in doc.body  # the AI layout left items out; they were appended
