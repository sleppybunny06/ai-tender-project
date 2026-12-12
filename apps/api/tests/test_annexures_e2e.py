"""The whole annexure flow through the API: company data in, an annexure uploaded, read, identified, matched,
filled and rendered — with Claude (faked) and without it."""

import io
import re
import uuid
from datetime import date, timedelta

import pymupdf
from docx import Document

from app.annexures import fill as annexure_fill
from app.annexures import identify, match
from app.annexures.jobs import run_annexure
from app.models import Annexure
from tests.reading_fixtures import make_pdf

FORM = """ANNEXURE-D
BIDDER'S PARTICULARS AND EXPERIENCE
1. Name of the Bidder : ____________
2. GSTIN : ____________
3. Details of similar works completed in the last 7 years, each above Rs 50 lakh:
| S.No | Name of client | Name of work | Value (Rs) | Date of completion |
4. I/We hereby declare that the information given above is true and correct.
5. Enclose copy of GST certificate.
Signature of authorised signatory
"""
RECENT = (date.today() - timedelta(days=400)).isoformat()
PROFILE = {
    "legal_name": "Demo IT Solutions Pvt Ltd", "gstin": "27AAPFU0939F1ZV", "pan": "AAPFU0939F",
    "signatory_name": "A. Kumar", "signatory_designation": "Director",
    "turnover": [{"year": "2023-24", "amount_inr": "23500000"}],
    "directors": [{"name": "A. Kumar", "designation": "Director", "din": "01234567"}],
    "experience": [
        {"client": "JUIDCO", "work": "CCTV at 40 junctions", "completion_date": RECENT, "order_value_inr": "12000000"},
        {"client": "Ranchi Municipal Corp", "work": "Wi-Fi hotspots", "completion_date": RECENT, "order_value_inr": "3000000"},
        {"client": "NHAI", "work": "Toll plaza cameras", "completion_date": (date.today() - timedelta(days=365 * 9)).isoformat(),
         "order_value_inr": "9000000"},
    ],
}
FOUND = [
    {"kind": "field", "label": "Name of the Bidder", "quote": "1. Name of the Bidder", "page": 1},
    {"kind": "field", "label": "GSTIN", "quote": "2. GSTIN", "page": 1},
    {"kind": "table", "label": "Details of similar works", "quote": "Details of similar works completed in the last 7 years", "page": 1,
     "columns": ["S.No", "Name of client", "Name of work", "Value (Rs)", "Date of completion"], "asks_for": "experience",
     "conditions": "completed in the last 7 years, each above Rs 50 lakh"},
    {"kind": "declaration", "label": "Declaration", "quote": "I/We hereby declare that the information given above is true and correct.", "page": 1},
    {"kind": "attachment", "label": "GST certificate", "quote": "Enclose copy of GST certificate", "page": 1, "doc_type": "GST certificate"},
    {"kind": "signature", "label": "Signature", "quote": "Signature of authorised signatory", "page": 1, "parts": ["sign"]},
]


async def fake_structured(system, content, schema, effort=None):
    """Stands in for Claude in every step: a correct reading, every work offered (the rules must weed them out),
    and a layout that places every item."""
    name = schema.__name__
    if name == "IdentifiedItems":
        return schema(items=FOUND)
    if name == "Picks":
        ids = re.findall(r'"id": "([0-9a-f]+)"', content)
        return schema(picks=[{"id": i, "reason": "similar work"} for i in ids])
    if name == "KeyAnswers":
        return schema(answers=[])
    if name == "Layout":
        listed = content[1]["text"]
        lines = ["# ANNEXURE-D", "## BIDDER'S PARTICULARS AND EXPERIENCE"]
        for item_id, kind, label, quote in re.findall(r'- id (\w+) \((\w+)\): (.*?) \| "(.*?)"', listed):
            lines.append({"field": f"{label}: {{{{item:{item_id}}}}}", "table": f"{label}\n{{{{table:{item_id}}}}}",
                          "signature": "[[signature]]"}.get(kind, quote))
            lines.append("")
        return schema(body="\n".join(lines))
    raise AssertionError(f"unexpected Claude call for {name}")


def set_ai(monkeypatch, on: bool):
    for module in (identify, match, annexure_fill):
        monkeypatch.setattr(module, "ai_enabled", lambda: on)
        if on:
            monkeypatch.setattr(module, "structured", fake_structured)


async def setup(fclient, h) -> None:
    r = await fclient.put("/company/profile", headers=h, json=PROFILE)
    assert r.status_code == 200, r.text
    gst = await fclient.post("/library", headers=h, data={"doc_type": "GST certificate"},
                             files={"file": ("gst.pdf", make_pdf("Certificate of registration\nGSTIN 27AAPFU0939F1ZV"), "application/pdf")})
    assert gst.status_code == 201, gst.text


async def upload_and_run(fclient, h, session, store) -> dict:
    r = await fclient.post("/annexures", headers=h, files={"file": ("annexure-d.pdf", make_pdf(FORM), "application/pdf")})
    assert r.status_code in (201, 202), r.text
    annexure_id = uuid.UUID(r.json()["id"])
    await run_annexure(session, store, annexure_id)
    a = await session.get(Annexure, annexure_id)
    await session.refresh(a)
    got = await fclient.get(f"/annexures/{annexure_id}", headers=h)
    assert got.status_code == 200
    return got.json()


async def downloads(fclient, h, doc_id) -> str:
    pdf = await fclient.get(f"/bid-documents/{doc_id}/file?format=pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    docx = await fclient.get(f"/bid-documents/{doc_id}/file?format=docx", headers=h)
    assert docx.status_code == 200
    assert Document(io.BytesIO(docx.content)).paragraphs
    return "".join(p.get_text() for p in pymupdf.open(stream=pdf.content, filetype="pdf")).replace("ﬁ", "fi")


async def test_upload_to_ready_with_fake_claude(fclient, admin_user, auth_headers, session, store, monkeypatch):
    set_ai(monkeypatch, True)
    h = auth_headers(admin_user)
    await setup(fclient, h)
    a = await upload_and_run(fclient, h, session, store)

    assert [s["state"] for s in a["steps"]] == ["done"] * 5, a["steps"]
    assert a["reading_mode"] == "ai"
    assert {i["kind"] for i in a["items"]} == {"field", "table", "declaration", "attachment", "signature"}
    by_label = {i["label"]: i for i in a["items"]}
    name, gstin = by_label["Name of the Bidder"], by_label["GSTIN"]
    assert name["value"] == "Demo IT Solutions Pvt Ltd" and name["source"]["type"] == "profile"
    assert gstin["value"] == "27AAPFU0939F1ZV" and gstin["source"]["ref"] == "company.gstin"
    table = by_label["Details of similar works"]
    assert [row[1] for row in table["rows"]] == ["JUIDCO"]  # the small and the old work don't qualify
    attachment = by_label["GST certificate"]
    assert attachment["library_document_id"] and attachment["state"] == "matched"
    assert {c["code"] for c in a["checks"]} <= {"blanks_left"}, a["checks"]

    text = await downloads(fclient, h, a["bid_document_id"])
    assert "Demo IT Solutions Pvt Ltd" in text and "27AAPFU0939F1ZV" in text and "JUIDCO" in text
    assert "I/We hereby declare" in text and "Before submitting" in text and "Enclose: GST certificate" in text
    assert "Ranchi Municipal" not in text and "NHAI" not in text


async def test_upload_to_ready_without_ai(fclient, admin_user, auth_headers, session, store, monkeypatch):
    set_ai(monkeypatch, False)
    h = auth_headers(admin_user)
    await setup(fclient, h)
    a = await upload_and_run(fclient, h, session, store)

    assert [s["state"] for s in a["steps"]] == ["done"] * 5, a["steps"]
    assert a["reading_mode"] == "basic"
    codes = {c["code"] for c in a["checks"]}
    assert "basic_reading" in codes and not codes & {"failed", "stalled", "item_lost", "untraceable_value", "nothing_matched"}
    by_label = {i["label"]: i for i in a["items"]}
    assert by_label["Name of the Bidder"]["value"] == "Demo IT Solutions Pvt Ltd"
    assert by_label["GSTIN"]["value"] == "27AAPFU0939F1ZV"

    text = await downloads(fclient, h, a["bid_document_id"])
    assert "Demo IT Solutions Pvt Ltd" in text and "27AAPFU0939F1ZV" in text and "JUIDCO" in text
