"""Bid documents: templates filled from the profile and the tender, tender forms, downloads and the bid pack."""

import io
import types
import uuid
import zipfile
from decimal import Decimal

import pymupdf
from docx import Document

from app.drafting import routes as drafting_routes
from app.drafting.ai_draft import AiFilledForm
from app.drafting.fill import BLANK, build_context, fill_form_text, fill_template, indian_amount, suggest_templates
from app.drafting.render import parse
from app.drafting.templates import ALWAYS, BY_KEY, TEMPLATES
from app.models import ExtractedItem
from app.reading.pipeline import text_of
from tests.reading_fixtures import attach, make_pdf, make_tender

PROFILE = {
    "legal_name": "DEMO IT SOLUTIONS (OPC) PRIVATE LIMITED",
    "registered_address": "2nd Floor, Demo Tower, Morabadi, Ranchi-834008, Jharkhand",
    "pan": "AAPFU0939F", "gstin": "27AAPFU0939F1ZV", "udyam": "UDYAM-JH-20-0000001", "year_of_incorporation": 2016,
    "signatory_name": "A. Kumar", "signatory_designation": "Director", "phone": "9800000000", "email": "office@demo.example",
    "bank_account_name": "DEMO IT SOLUTIONS", "bank_account_number": "000011112222", "bank_ifsc": "SBIN0000001",
    "bank_name_branch": "SBI, Main Branch, Ranchi",
    "turnover": [{"year": "2023-24", "amount_inr": "23500000"}, {"year": "2022-23", "amount_inr": "11250000"}],
}
FORM_PAGE = """ANNEXURE-C
FORMAT OF BIDDER'S PARTICULARS
1. Name of the Bidder : ____________
2. Address : ____________
3. PAN No. : ____________
4. GST No. : ____________
5. E-mail : ____________
6. Number of years in business : ____________
"""


# --- pure functions ----------------------------------------------------------------------------


def test_templates_are_well_formed():
    assert len(TEMPLATES) >= 20
    assert len(BY_KEY) == len(TEMPLATES)
    assert set(ALWAYS) <= set(BY_KEY)
    for t in TEMPLATES:
        assert t.body.strip().endswith("[[signature]]") or "[[signature]]" in t.body, t.key
        assert t.keywords, t.key


def test_indian_amount():
    assert indian_amount("12345678.00") == "1,23,45,678"
    assert indian_amount(Decimal("50000")) == "50,000"
    assert indian_amount("999.5") == "999.50"
    assert indian_amount("x") is None


def test_fill_template_lists_what_is_missing():
    profile = types.SimpleNamespace(**{**{k: None for k in PROFILE}, "legal_name": "ACME LTD", "extras": {}, "turnover": [],
                                       "cin": None, "registered_address": None})
    ctx = build_context(profile, None)
    body, missing = fill_template(BY_KEY["bidder_information"].body, ctx)
    assert "ACME LTD" in body
    assert BLANK in body
    assert "PAN" in missing and "GSTIN" in missing and "Tender title" in missing


def test_place_comes_from_the_address():
    profile = types.SimpleNamespace(**{**PROFILE, "cin": None, "extras": {}})
    assert build_context(profile, None)["place"] == "Ranchi"


def test_tender_form_lines_are_filled_by_their_labels():
    ctx = {"company.legal_name": "ACME LTD", "company.address": "Ranchi", "company.pan": "AAPFU0939F", "company.gstin": None,
           "company.email": "a@b.in"}
    filled, keys = fill_form_text(FORM_PAGE, ctx)
    assert "1. Name of the Bidder: ACME LTD" in filled
    assert "3. PAN No.: AAPFU0939F" in filled
    assert "4. GST No. : ____________" in filled  # no GSTIN in the profile: left as it was
    assert "6. Number of years in business : ____________" in filled
    assert set(keys) == {"company.legal_name", "company.address", "company.pan", "company.email"}


def test_suggestions_follow_what_the_tender_asks_for():
    keys = [k for k, _ in suggest_templates(["Udyam certificate for EMD exemption", "Annexure-D: Declaration on land border countries"])]
    assert "mse_emd_exemption" in keys and "land_border" in keys
    assert set(ALWAYS) <= set(keys)
    assert keys.index("covering_letter") < keys.index("land_border")  # library order


def test_markup_parses_into_blocks():
    blocks = parse("# Title\n\nLine one\nLine two\n\n| A | B |\n| 1 | 2 |\n\n[[signature]]")
    assert [b.kind for b in blocks] == ["h1", "p", "table", "signature"]
    assert blocks[1].text == "Line one\nLine two"
    assert blocks[2].rows == [["A", "B"], ["1", "2"]]


# --- API ---------------------------------------------------------------------------------------


async def setup(fclient, headers, session, company, store, with_form=True):
    assert (await fclient.put("/company/profile", headers=headers, json=PROFILE)).status_code == 200
    tender = await make_tender(session, company, reference_no="JH/IT/2026/12", authority="Executive Engineer",
                               emd_inr=Decimal("50000"), bid_validity_days=120)
    tender.title = "Supply of desktop computers"
    if with_form:
        tf = await attach(session, store, company, tender, "nit.pdf", make_pdf("Notice inviting tender", FORM_PAGE, "General conditions"))
        await text_of(session, store, await session.get(drafting_routes.StoredFile, tf.stored_file_id))
        session.add(ExtractedItem(company_id=company.id, tender_id=tender.id, kind="annexure", text="Annexure-C: Format of bidder's particulars",
                                  origin_text="x", source="rule", page=2, tender_file_id=tf.id, snippet="ANNEXURE-C"))
        session.add(ExtractedItem(company_id=company.id, tender_id=tender.id, kind="required_document", origin_text="y",
                                  text="Declaration regarding land border countries", source="rule", page=1))
        await session.flush()
    return tender


async def test_suggestions_and_forms_for_a_tender(fclient, admin_user, auth_headers, session, company, store):
    h = auth_headers(admin_user)
    tender = await setup(fclient, h, session, company, store)
    r = await fclient.get(f"/tenders/{tender.id}/bid-documents", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    keys = [s["template_key"] for s in body["suggestions"]]
    assert "land_border" in keys and "covering_letter" in keys
    assert "bidder_information" not in keys  # the tender has its own particulars form (Annexure-C)
    assert body["forms"][0]["title"].startswith("Annexure-C") and body["forms"][0]["filename"] == "nit.pdf"
    assert body["images"] == {"letterhead": False, "signature": False, "seal": False}
    assert body["ai"] is False


async def test_prepare_all_then_edit_download_and_pack(fclient, admin_user, auth_headers, session, company, store):
    h = auth_headers(admin_user)
    tender = await setup(fclient, h, session, company, store)
    prepared = (await fclient.post(f"/tenders/{tender.id}/bid-documents/prepare", headers=h)).json()
    drafts = prepared["drafts"]
    assert len(drafts) == 1 + len(prepared["suggestions"])  # the form plus every suggestion
    assert all(s["drafted"] for s in prepared["suggestions"]) and prepared["forms"][0]["drafted"]
    again = (await fclient.post(f"/tenders/{tender.id}/bid-documents/prepare", headers=h)).json()
    assert len(again["drafts"]) == len(drafts)  # nothing drafted twice

    form = next(d for d in drafts if d["source"] == "tender_form")
    assert "Name of the Bidder: DEMO IT SOLUTIONS (OPC) PRIVATE LIMITED" in form["body"]
    assert "page 2" in form["body"]
    letter = next(d for d in drafts if d["template_key"] == "covering_letter")
    assert "JH/IT/2026/12" in letter["body"] and "50,000" in letter["body"] and "120 days" in letter["body"]
    assert letter["missing"] == []

    patched = await fclient.patch(f"/bid-documents/{letter['id']}", headers=h, json={"body": letter["body"] + "\n\nP.S. Edited.", "status": "final"})
    assert patched.status_code == 200 and patched.json()["status"] == "final"

    pdf = await fclient.get(f"/bid-documents/{letter['id']}/file", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    text = pymupdf.open(stream=pdf.content, filetype="pdf")[0].get_text()
    assert "DEMO IT SOLUTIONS" in text and "Edited." in text
    docx = await fclient.get(f"/bid-documents/{letter['id']}/file", params={"format": "docx"}, headers=h)
    assert docx.status_code == 200
    assert "Edited." in "\n".join(p.text for p in Document(io.BytesIO(docx.content)).paragraphs)

    pack = await fclient.get(f"/tenders/{tender.id}/bid-pack", headers=h)
    assert pack.status_code == 200 and pack.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(pack.content)).namelist()
    assert "README.txt" in names
    assert sum(n.startswith("1-forms/") for n in names) == len(drafts)


async def test_refill_after_the_profile_changes(fclient, admin_user, auth_headers, session, company, store):
    h = auth_headers(admin_user)
    tender = await setup(fclient, h, session, company, store, with_form=False)
    doc = (await fclient.post(f"/tenders/{tender.id}/bid-documents", headers=h, json={"template_key": "statutory_details"})).json()
    assert "CIN" in [m for m in doc["missing"] if m == "CIN"] or BLANK in doc["body"]
    await fclient.put("/company/profile", headers=h, json={**PROFILE, "cin": "U72200JH2016OPC000001"})
    refilled = (await fclient.post(f"/bid-documents/{doc['id']}/refill", headers=h)).json()
    assert "U72200JH2016OPC000001" in refilled["body"]


async def test_claude_fills_a_tender_form_when_on(fclient, admin_user, auth_headers, session, company, store, monkeypatch):
    seen = {}

    async def fake_fill(title, text, ctx):
        seen["text"], seen["ctx"] = text, ctx
        return AiFilledForm(
            title="Annexure-C: Bidder's particulars", body="# Bidder's particulars\n\n| Name | DEMO |\n\n[[signature]]", missing=["Years in business"],
        )

    monkeypatch.setattr(drafting_routes, "ai_enabled", lambda: True)
    monkeypatch.setattr(drafting_routes, "fill_form_with_ai", fake_fill)
    h = auth_headers(admin_user)
    tender = await setup(fclient, h, session, company, store)
    form_id = (await fclient.get(f"/tenders/{tender.id}/bid-documents", headers=h)).json()["forms"][0]["extracted_item_id"]
    r = await fclient.post(f"/tenders/{tender.id}/bid-documents", headers=h, json={"extracted_item_id": form_id})
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "ai" and r.json()["missing"] == ["Years in business"]
    assert "Name of the Bidder" in seen["text"]  # the form's page, sent to Claude
    assert seen["ctx"]["company.legal_name"] == PROFILE["legal_name"]


async def test_standalone_documents_and_other_companies(fclient, admin_user, auth_headers, session, outsider):
    h = auth_headers(admin_user)
    assert len((await fclient.get("/templates", headers=h)).json()) == len(TEMPLATES)
    doc = (await fclient.post("/bid-documents", headers=h, json={"template_key": "bank_details"})).json()
    assert doc["tender_id"] is None
    assert [d["id"] for d in (await fclient.get("/bid-documents", headers=h)).json()] == [doc["id"]]
    other = auth_headers(outsider)
    assert (await fclient.get(f"/bid-documents/{doc['id']}", headers=other)).status_code == 404
    assert (await fclient.delete(f"/bid-documents/{doc['id']}", headers=h)).status_code == 204
    assert (await fclient.get(f"/bid-documents/{doc['id']}", headers=h)).status_code == 404
    assert (await fclient.post("/bid-documents", headers=h, json={"template_key": "nope"})).status_code == 404
    assert uuid.UUID(doc["id"])


async def test_reading_a_tender_drafts_its_bid_documents_by_itself(fclient, admin_user, auth_headers, session, company, store):
    from sqlalchemy import select

    from app.drafting.jobs import JOB_KIND_PREPARE, run_preparing
    from app.jobs.runner import HANDLERS
    from app.models import Job
    from app.reading.pipeline import request_reading, run_reading

    h = auth_headers(admin_user)
    tender = await setup(fclient, h, session, company, store, with_form=False)
    await attach(session, store, company, tender, "bid.pdf", make_pdf(
        "Document required from seller: Bidder Turnover, Experience Criteria\nEMD Amount 25,000"))
    analysis = await request_reading(session, tender, None, "manual")
    await session.commit()
    await run_reading(session, store, analysis.id)
    jobs = (await session.scalars(select(Job).where(Job.kind == JOB_KIND_PREPARE))).all()
    assert [j.payload for j in jobs] == [{"tender_id": str(tender.id)}]
    assert JOB_KIND_PREPARE in HANDLERS

    created = await run_preparing(session, store, tender.id)
    assert created >= 5
    body = (await fclient.get(f"/tenders/{tender.id}/bid-documents", headers=h)).json()
    assert {d["template_key"] for d in body["drafts"]} >= {"covering_letter", "turnover_statement", "experience_statement"}
    assert await run_preparing(session, store, tender.id) == 0  # nothing drafted twice

    checklist = (await fclient.get(f"/tenders/{tender.id}/checklist", headers=h)).json()
    turnover = next(e for e in checklist["entries"] if "turnover" in e["item"]["text"].lower())
    assert turnover["status"] == "missing" and turnover["draft"]["title"] == "Annual turnover statement"
