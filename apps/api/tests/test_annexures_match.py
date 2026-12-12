"""Matching an annexure's items to the company's data: profile, directors, past works, turnover, tender, Library."""

import uuid
from datetime import date, timedelta

import pytest

from app.annexures import match
from app.annexures.match import (
    build_match_context,
    match_field,
    pick_experience,
    run_match,
    synonym_key,
    table_rows,
)
from app.models import Annexure, CompanyProfile, LibraryDocument, StoredFile

PROFILE = dict(
    legal_name="Demo IT Solutions Pvt Ltd", registered_address="2nd Floor, Demo Tower, Morabadi, Ranchi-834008",
    pan="AAPFU0939F", gstin="27AAPFU0939F1ZV", signatory_name="A. Kumar", signatory_designation="Director",
    phone="9800000000", email="office@demo.example", bank_ifsc="SBIN0000001", bank_account_number="000011112222",
    turnover=[{"year": "2023-24", "amount_inr": "23500000"}, {"year": "2022-23", "amount_inr": "11250000"}],
    directors=[{"name": "A. Kumar", "designation": "Director", "din": "01234567", "pan": "ABCDE1234F"},
               {"name": "S. Devi", "designation": "Managing Director", "din": "07654321"}],
    filled_from={"gstin": {"library_document_id": str(uuid.uuid4()), "title": "GST certificate", "doc_type": "GST certificate", "page": 1}},
)
RECENT = (date.today() - timedelta(days=400)).isoformat()
OLD = (date.today() - timedelta(days=365 * 9)).isoformat()
WORKS = [
    {"id": "w1", "client": "JUIDCO", "work": "CCTV at 40 junctions", "order_no": "J/17", "completion_date": RECENT, "order_value_inr": "12000000"},
    {"id": "w2", "client": "Ranchi Municipal Corp", "work": "Wi-Fi hotspots", "completion_date": RECENT, "order_value_inr": "3000000"},
    {"id": "w3", "client": "NHAI", "work": "Toll plaza cameras", "completion_date": OLD, "order_value_inr": "9000000"},
    {"id": "w4", "client": "JBVNL", "work": "Smart meters", "completion_date": None, "order_value_inr": "8000000"},
]
CONDITIONS = "similar works completed in the last 7 years, each above Rs 50 lakh"


def profile(**overrides) -> CompanyProfile:
    return CompanyProfile(**{**PROFILE, "experience": WORKS, **overrides})


def field(label: str, **extra) -> dict:
    return {"id": uuid.uuid4().hex[:12], "kind": "field", "label": label, "quote": f"{label} : ____", "page": 1,
            "state": "pending", "edited_by_person": False, "key": None, "value": None, "source": None, **extra}


@pytest.mark.parametrize("label,key", [
    ("Name of the Bidder", "company.legal_name"), ("Name of the Firm / Company", "company.legal_name"),
    ("Registered office address", "company.address"), ("PAN No.", "company.pan"), ("GST Registration No.", "company.gstin"),
    ("GSTIN", "company.gstin"), ("CIN", "company.cin"), ("Udyam / MSME registration number", "company.udyam"),
    ("Year of establishment", "company.year"), ("Mobile No.", "company.phone"), ("E-mail ID", "company.email"),
    ("Bank account number", "company.bank_account_number"), ("IFSC code", "company.bank_ifsc"),
    ("Name of bank and branch", "company.bank_name_branch"), ("Name of authorised signatory", "signatory.name"),
    ("Designation", "signatory.designation"), ("Tender reference no.", "tender.reference_no"),
    ("Name of work", "tender.title"), ("EMD amount", "tender.emd"), ("Date", "today"), ("Place", "place"),
])
def test_synonyms_cover_common_labels(label, key):
    assert synonym_key(label) == key


def test_unknown_label_has_no_synonym():
    assert synonym_key("Number of engineers on payroll") is None


def test_match_field_with_source_document():
    ctx = build_match_context(profile(), None, {"kind": "profile"})
    gst = match_field(field("GST No."), ctx)
    assert gst["state"] == "matched" and gst["value"] == "27AAPFU0939F1ZV"
    assert gst["source"]["type"] == "profile" and gst["source"]["ref"] == "company.gstin"
    assert gst["source"]["document"]["title"] == "GST certificate" and gst["source"]["document"]["page"] == 1


def test_missing_profile_value_needs_input():
    ctx = build_match_context(profile(cin=None), None, {"kind": "profile"})
    cin = match_field(field("CIN"), ctx)
    assert cin["state"] == "needs_input" and cin["key"] == "company.cin" and cin["value"] is None and cin["source"] is None


def test_person_edit_wins():
    ctx = build_match_context(profile(), None, {"kind": "profile"})
    edited = field("GST No.", value="29AAAAA0000A1Z5", state="matched", source={"type": "person"}, edited_by_person=True)
    assert match_field(edited, ctx) == edited


def test_chosen_director_signs():
    ctx = build_match_context(profile(), None, {"kind": "director", "index": 1})
    signer = match_field(field("Name of authorised signatory"), ctx)
    assert signer["value"] == "S. Devi" and signer["source"]["type"] == "director"
    assert match_field(field("Designation"), ctx)["value"] == "Managing Director"


def test_turnover_and_director_tables():
    ctx = build_match_context(profile(), None, {"kind": "profile"})
    turnover = {"kind": "table", "columns": ["S.No", "Financial Year", "Turnover (Rs)"], "asks_for": "turnover"}
    assert table_rows(turnover, ctx, []) == [["1", "2023-24", "2,35,00,000"], ["2", "2022-23", "1,12,50,000"]]
    directors = {"kind": "table", "columns": ["Name", "Designation", "DIN"], "asks_for": "directors"}
    assert table_rows(directors, ctx, []) == [["A. Kumar", "Director", "01234567"], ["S. Devi", "Managing Director", "07654321"]]


def test_experience_table_rows():
    ctx = build_match_context(profile(), None, {"kind": "profile"})
    table = {"kind": "table", "columns": ["Sl. No.", "Name of client", "Name of work", "Order value (Rs)", "Date of completion"],
             "asks_for": "experience"}
    rows = table_rows(table, ctx, [WORKS[0]])
    assert rows == [["1", "JUIDCO", "CCTV at 40 junctions", "1,20,00,000", date.fromisoformat(RECENT).strftime("%d-%m-%Y")]]


async def test_pick_experience_by_rules_when_ai_off(monkeypatch):
    monkeypatch.setattr(match, "ai_enabled", lambda: False)
    picked, incomplete = await pick_experience(CONDITIONS, WORKS)
    assert [e["id"] for e, _ in picked] == ["w1"]  # w2 too small, w3 too old, w4 has no completion date
    assert "50 lakh" in picked[0][1] and incomplete == ["w4"]


async def test_pick_experience_skips_entries_without_value_when_conditions(monkeypatch):
    async def fake_structured(system, content, schema, effort=None):
        return schema(picks=[{"id": "w1", "reason": "Rs 1.2 cr, completed recently"}, {"id": "w4", "reason": "looks similar"},
                             {"id": "w2", "reason": "close enough"}, {"id": "nope", "reason": "invented"}])

    monkeypatch.setattr(match, "ai_enabled", lambda: True)
    monkeypatch.setattr(match, "structured", fake_structured)
    picked, incomplete = await pick_experience(CONDITIONS, WORKS)
    assert [e["id"] for e, _ in picked] == ["w1"]  # w4 lacks a date, w2 is below the value, "nope" isn't a work
    assert picked[0][1] == "Rs 1.2 cr, completed recently" and incomplete == ["w4"]


async def test_pick_experience_without_conditions_takes_all_newest_first(monkeypatch):
    monkeypatch.setattr(match, "ai_enabled", lambda: False)
    picked, incomplete = await pick_experience(None, WORKS)
    assert [e["id"] for e, _ in picked][:3] == ["w1", "w2", "w3"] or [e["id"] for e, _ in picked][:2] == ["w2", "w1"]
    assert {e["id"] for e, _ in picked} == {"w1", "w2", "w3", "w4"} and picked[0][1] == "No conditions stated"
    assert incomplete == []


async def test_unknown_label_asks_claude_once(monkeypatch):
    calls = []

    async def fake_structured(system, content, schema, effort=None):
        calls.append(schema)
        return schema(answers=[{"label": "Firm's legal style", "key": "company.legal_name"},
                               {"label": "Engineers on payroll", "key": "company.payroll"}])

    monkeypatch.setattr(match, "structured", fake_structured)
    keys = await match.propose_keys_with_ai(["Firm's legal style", "Engineers on payroll"])
    assert keys == {"Firm's legal style": "company.legal_name", "Engineers on payroll": None}
    assert len(calls) == 1


async def _library_doc(session, company, doc_type, valid_until=None) -> LibraryDocument:
    stored = StoredFile(company_id=company.id, storage_key=f"k/{uuid.uuid4()}", sha256=uuid.uuid4().hex * 2, size=10, original_name="x.pdf",
                        content_type="application/pdf")
    session.add(stored)
    await session.flush()
    doc = LibraryDocument(company_id=company.id, doc_type=doc_type, title=doc_type, stored_file_id=stored.id, filename="x.pdf",
                          valid_until=valid_until)
    session.add(doc)
    await session.flush()
    return doc


async def test_run_match_end_to_end(session, company, store, monkeypatch):
    monkeypatch.setattr(match, "ai_enabled", lambda: False)
    session.add(CompanyProfile(company_id=company.id, **{k: v for k, v in PROFILE.items()}, experience=WORKS))
    expired = await _library_doc(session, company, "GST certificate", valid_until=date.today() - timedelta(days=1))
    valid = await _library_doc(session, company, "GST certificate", valid_until=date.today() + timedelta(days=100))
    items = [
        field("Name of the Bidder"), field("CIN"),
        {"id": "t1", "kind": "table", "label": "Similar works", "quote": "q", "page": 1, "state": "pending", "edited_by_person": False,
         "columns": ["S.No", "Name of client", "Name of work", "Value", "Date of completion"], "rows": [], "asks_for": "experience",
         "conditions": CONDITIONS},
        {"id": "a1", "kind": "attachment", "label": "GST", "quote": "q", "page": 1, "state": "pending", "edited_by_person": False,
         "doc_type": "GST certificate", "library_document_id": None},
        {"id": "a2", "kind": "attachment", "label": "ISO", "quote": "q", "page": 1, "state": "pending", "edited_by_person": False,
         "doc_type": "ISO certificate", "library_document_id": None},
        {"id": "d1", "kind": "declaration", "label": "I declare", "quote": "q", "page": 1, "state": "pending", "edited_by_person": False},
        {"id": "s1", "kind": "signature", "label": "Signature", "quote": "q", "page": 1, "state": "pending", "edited_by_person": False,
         "parts": ["sign", "seal"]},
    ]
    a = Annexure(company_id=company.id, title="x", source="upload", items=items, steps={})
    session.add(a)
    await session.flush()
    message = await run_match(session, store, a)
    by_id = {i["id"]: i for i in a.items}
    name, cin = a.items[0], a.items[1]
    assert name["state"] == "matched" and name["value"] == "Demo IT Solutions Pvt Ltd"
    assert cin["state"] == "needs_input"
    assert [r[1] for r in by_id["t1"]["rows"]] == ["JUIDCO"] and by_id["t1"]["picked"][0]["id"] == "w1"
    assert by_id["t1"]["incomplete_entry_ids"] == ["w4"]
    assert by_id["a1"]["library_document_id"] == str(valid.id) and by_id["a1"]["state"] == "matched"
    assert by_id["a2"]["library_document_id"] is None and by_id["a2"]["state"] == "needs_input"
    assert by_id["d1"]["state"] == "matched" and by_id["s1"]["signer"] == {"name": "A. Kumar", "designation": "Director"}
    assert "1 of 2 fields" in message
    assert expired.id != valid.id
