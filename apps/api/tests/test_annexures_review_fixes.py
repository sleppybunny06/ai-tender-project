"""Fixes from the final review of the annexure workflow: each test reproduces one finding."""

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.annexures import fill as annexure_fill
from app.annexures import identify, match, steps
from app.annexures.checker import check, check_unfinished
from app.annexures.identify import carry_over_edits
from app.annexures.jobs import run_annexure
from app.annexures.match import build_match_context, parse_conditions, pick_experience, synonym_key
from app.models import Annexure, BidDocument, CompanyProfile, ExtractedItem, StoredFile
from app.reading.pipeline import text_of
from tests.reading_fixtures import attach, make_pdf, make_tender

NOW = datetime.now(UTC)
PROFILE = {"legal_name": "Demo IT Solutions Pvt Ltd", "registered_address": "Morabadi, Ranchi-834008", "signatory_name": "A. Kumar",
           "signatory_designation": "Director", "gstin": "27AAPFU0939F1ZV"}


def no_ai(monkeypatch):
    for module in (identify, match, annexure_fill):
        monkeypatch.setattr(module, "ai_enabled", lambda: False)


def done_until(a: Annexure, last: str) -> Annexure:
    steps.reset_from(a, "read")
    for name in steps.STEPS[: steps.STEPS.index(last) + 1]:
        steps.start(a, name)
        steps.finish(a, name, "ok")
    return a


# --- a person's change leaves fill "stale", not stuck ------------------------------------------------


async def test_changed_annexure_is_stale_not_stuck(session, company):
    a = done_until(Annexure(company_id=company.id, title="x", source="upload", steps={}, items=[]), "ready")
    steps.reset_from(a, "fill")
    steps.mark_stale(a, "fill")
    a.steps["match"]["finished_at"] = (NOW - timedelta(hours=2)).isoformat()
    session.add(a)
    await session.commit()
    assert steps.state(a, "fill") == "stale"
    assert {p["code"] for p in check(a, {}, NOW)} & {"not_started", "stalled"} == set()
    assert (await check_unfinished(session))["requeued"] == 0
    assert steps.next_step(a, resume=True) is None  # the job waits for the person


# --- no edits while a step runs (the job would overwrite them) ------------------------------------------


async def test_edits_wait_while_a_step_runs(fclient, admin_user, auth_headers, session, company):
    item = {"id": "f1", "kind": "field", "label": "CIN", "quote": "q", "page": 1, "state": "needs_input", "value": None, "source": None}
    a = done_until(Annexure(company_id=company.id, title="x", source="upload", steps={}, items=[item]), "identify")
    steps.start(a, "match")
    session.add(a)
    await session.commit()
    h = auth_headers(admin_user)
    r = await fclient.patch(f"/annexures/{a.id}/items/f1", headers=h, json={"value": "U1"})
    assert r.status_code == 409 and "running" in r.json()["detail"]
    assert (await fclient.patch(f"/annexures/{a.id}", headers=h, json={"signatory": {"kind": "profile"}})).status_code == 409


# --- chosen works and full edits survive a fresh reading ---------------------------------------------------


def test_chosen_works_and_full_edits_survive_reidentify():
    table = {"id": "t1", "kind": "table", "label": "Similar works", "quote": "Details of similar works", "page": 1,
             "selected_experience_ids": ["w2", "w1"], "edited_by_person": False, "rows": []}
    gone = {"id": "t2", "kind": "table", "label": "Old table", "quote": "Gone", "page": 1, "rows": [["1", "x"]],
            "state": "matched", "edited_by_person": True}
    new, orphans = carry_over_edits([table, gone], [{**table, "id": "n1", "selected_experience_ids": None}])
    assert new[0]["selected_experience_ids"] == ["w2", "w1"]
    assert orphans == [{"label": "Old table", "kind": "table", "quote": "Gone", "value": None, "rows": [["1", "x"]], "state": "matched"}]


# --- the right director signs, with no one else's signature -----------------------------------------------


def test_signer_is_found_by_din_not_position():
    profile = CompanyProfile(**PROFILE, directors=[{"name": "S. Devi", "designation": "MD", "din": "07654321"},
                                                    {"name": "R. Rao", "designation": "Director", "din": "01111111"}])
    choice = {"kind": "director", "index": 1, "din": "07654321", "name": "S. Devi"}  # chosen when S. Devi was second
    assert build_match_context(profile, None, choice)["signatory.name"] == "S. Devi"
    removed = CompanyProfile(**PROFILE, directors=[{"name": "R. Rao", "din": "01111111"}])
    ctx = build_match_context(removed, None, choice)
    assert ctx["signatory.name"] is None  # the chosen director is gone: ask, don't sign as someone else


def _png(seed: int) -> bytes:
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4 + seed, 4), False)
    pix.set_rect(pix.irect, (seed * 40 % 256, 0, 0))
    return pix.tobytes("png")


async def _signature(fclient, headers, seed: int, title: str) -> str:
    r = await fclient.post("/library", headers=headers, data={"doc_type": "Signature", "title": title},
                           files={"file": (f"{title}.png", _png(seed), "image/png")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.parametrize("own_signature", [False, True])
async def test_a_director_signs_with_their_own_signature_only(fclient, admin_user, auth_headers, session, store, company,
                                                              monkeypatch, own_signature):
    from app.drafting import routes as drafting_routes

    headers = auth_headers(admin_user)
    profile_sig = await _signature(fclient, headers, 1, "Signatory")
    devi_sig = await _signature(fclient, headers, 2, "S Devi") if own_signature else None
    session.add(CompanyProfile(company_id=company.id, **PROFILE,
                               directors=[{"name": "S. Devi", "din": "07654321", "signature_document_id": devi_sig}]))
    doc = BidDocument(company_id=company.id, source="annexure", title="A", body="# A\n\n[[signature]]", missing=[])
    session.add(doc)
    await session.flush()
    session.add(Annexure(company_id=company.id, title="A", source="upload", steps={}, bid_document_id=doc.id,
                         signatory={"kind": "director", "index": 0, "din": "07654321", "name": "S. Devi"}))
    await session.commit()
    seen = {}

    def fake_pdf(blocks, ctx, turnover, imgs=None, letterhead=True, review=None):
        seen["images"], seen["name"] = imgs, ctx["signatory.name"]
        return b"%PDF-1.4"

    monkeypatch.setattr(drafting_routes, "to_pdf", fake_pdf)
    r = await fclient.get(f"/bid-documents/{doc.id}/file", headers=headers)
    assert r.status_code == 200
    assert seen["name"] == "S. Devi"
    # Never the profile signatory's signature for a director: theirs, or none (they sign by hand).
    assert seen["images"].signature == (_png(2) if own_signature else None)
    assert profile_sig  # the profile signatory has one in the Library all along


async def test_the_profile_signatory_never_signs_with_a_directors_signature(fclient, admin_user, auth_headers, session, store, company):
    from app.drafting.routes import library_images

    headers = auth_headers(admin_user)
    await _signature(fclient, headers, 1, "Signatory")
    devi_sig = await _signature(fclient, headers, 2, "S Devi")  # newer, but a director's
    session.add(CompanyProfile(company_id=company.id, **PROFILE,
                               directors=[{"name": "S. Devi", "din": "07654321", "signature_document_id": devi_sig}]))
    await session.commit()
    images, present = await library_images(session, store, company.id)
    assert images.signature == _png(1) and present["signature"]


# --- labels that only look like company details ------------------------------------------------------------


@pytest.mark.parametrize("label,key", [
    ("EMD Bank Guarantee No. & Date", None), ("Date of issue of bank guarantee", None),
    ("Whether registered under MSME (Yes/No)", None), ("PAN of the authorised signatory", None),
    ("Address of the client", None), ("GST paid on turnover", None),
    ("Name and address of the bidder", "company.name_and_address"),
    ("Name of bank and branch", "company.bank_name_branch"), ("Bank account number", "company.bank_account_number"),
    ("GST Registration No.", "company.gstin"), ("GSTIN", "company.gstin"), ("PAN No.", "company.pan"),
])
def test_labels_are_not_misfiled(label, key):
    assert synonym_key(label) == key


def test_name_and_address_together():
    ctx = build_match_context(CompanyProfile(**PROFILE), None, {"kind": "profile"})
    assert ctx["company.name_and_address"] == "Demo IT Solutions Pvt Ltd, Morabadi, Ranchi-834008"


# --- experience conditions the rules can't read aren't "met" ------------------------------------------------


def test_conditions_parsing():
    assert parse_conditions("value Rs 50 lakh or more, completed in the last 5 years") == (Decimal(5_000_000), 5)
    assert parse_conditions("average annual turnover 3 crore")[0] is None  # "over" inside "turnover"
    assert parse_conditions("each not less than 40% of the estimated cost")[0] is None


async def test_unreadable_conditions_pick_nothing_without_ai(monkeypatch):
    monkeypatch.setattr(match, "ai_enabled", lambda: False)
    works = [{"id": "w1", "client": "JUIDCO", "work": "CCTV", "completion_date": "2025-01-01", "order_value_inr": "100"}]
    picked, incomplete = await pick_experience("each not less than 40% of the estimated cost", works)
    assert picked == [] and incomplete == []


def test_checker_flags_unchecked_conditions():
    table = {"id": "t1", "kind": "table", "label": "Similar works", "quote": "q", "page": 1, "state": "needs_input", "rows": [],
             "asks_for": "experience", "conditions": "40% of the estimated cost", "conditions_unchecked": True}
    a = done_until(Annexure(title="x", source="upload", steps={}, items=[table], orphaned_edits=[]), "match")
    assert "experience_unchecked" in {p["code"] for p in check(a, {}, NOW)}


# --- two annexures on one page --------------------------------------------------------------------------------


TWO_ON_ONE_PAGE = """ANNEXURE-VII
BANK DETAILS
Bank account number : ________
ANNEXURE-VIII
DECLARATION OF NON-BLACKLISTING
I/We hereby declare that we are not blacklisted.
Signature of authorised signatory"""


async def test_two_annexures_on_one_page_get_their_own_text(fclient, admin_user, auth_headers, session, store, monkeypatch):
    from app.annexures.read import annexure_pages

    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    r = await fclient.post("/annexures", headers=h, files={"file": ("forms.pdf", make_pdf("Cover page", TWO_ON_ONE_PAGE), "application/pdf")})
    await run_annexure(session, store, uuid.UUID(r.json()["id"]))
    children = (await session.scalars(select(Annexure).where(Annexure.parent_id == uuid.UUID(r.json()["id"])).order_by(Annexure.title))).all()
    assert [c.title.split(":")[0] for c in children] == ["Annexure-VII", "Annexure-VIII"]
    first = "\n".join(p.text for p in await annexure_pages(session, store, children[0]))
    second = "\n".join(p.text for p in await annexure_pages(session, store, children[1]))
    assert "Bank account number" in first and "blacklisted" not in first
    assert "blacklisted" in second and "Bank account number" not in second


async def test_tender_form_sharing_a_page_is_cut_at_the_next_form(session, store, company):
    from app.annexures.read import annexure_pages

    tender = await make_tender(session, company)
    tf = await attach(session, store, company, tender, "nit.pdf", make_pdf("Notice", TWO_ON_ONE_PAGE))
    await text_of(session, store, await session.get(StoredFile, tf.stored_file_id))
    first = ExtractedItem(company_id=company.id, tender_id=tender.id, kind="annexure", text="Annexure-VII: Bank details", origin_text="x",
                          source="rule", page=2, tender_file_id=tf.id, snippet="ANNEXURE-VII\nBANK DETAILS")
    second = ExtractedItem(company_id=company.id, tender_id=tender.id, kind="annexure", text="Annexure-VIII: Declaration", origin_text="x",
                           source="rule", page=2, tender_file_id=tf.id, snippet="ANNEXURE-VIII\nDECLARATION OF NON-BLACKLISTING")
    session.add_all([first, second])
    await session.flush()
    a = Annexure(company_id=company.id, tender_id=tender.id, source="tender_reading", extracted_item_id=first.id, tender_file_id=tf.id,
                 page_from=2, title=first.text, steps={})
    session.add(a)
    await session.flush()
    text = "\n".join(p.text for p in await annexure_pages(session, store, a))
    assert "Bank account number" in text and "blacklisted" not in text


# --- a long annexure cut for Claude is reported ------------------------------------------------------------------


async def test_cut_text_is_reported(session, store, company, monkeypatch):
    seen = {}

    async def fake_structured(system, content, schema, effort=None):
        seen["text"] = content[0]["text"]
        return schema(items=[{"kind": "field", "label": "Name of the Bidder", "quote": "Name of the Bidder", "page": 1}])

    monkeypatch.setattr(identify, "ai_enabled", lambda: True)
    monkeypatch.setattr(identify, "structured", fake_structured)
    monkeypatch.setattr(identify, "MAX_CHARS", 200)
    pdf = make_pdf("Name of the Bidder : ____", "x " * 300, "GSTIN : ____")
    stored = StoredFile(company_id=company.id, storage_key=f"k/{uuid.uuid4()}", sha256=uuid.uuid4().hex * 2, size=len(pdf),
                        original_name="a.pdf", content_type="application/pdf")
    await store.put(stored.storage_key, pdf, "application/pdf")
    session.add(stored)
    await session.flush()
    a = done_until(Annexure(company_id=company.id, title="x", source="upload", stored_file_id=stored.id, steps={}, items=[],
                            orphaned_edits=[]), "read")
    await identify.run_identify(session, store, a)
    steps.finish(a, "identify", "ok")
    assert a.steps["identify"]["cut"] is True
    assert "text_cut" in {p["code"] for p in check(a, {}, NOW)}


# --- bid pack and removal -----------------------------------------------------------------------------------------


async def test_uploaded_annexure_attachments_go_in_the_pack_and_removal_retires_the_document(fclient, admin_user, auth_headers, session, store, company, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    assert (await fclient.put("/company/profile", headers=h, json=PROFILE)).status_code == 200
    tender = await make_tender(session, company)
    await session.commit()
    gst = await fclient.post("/library", headers=h, data={"doc_type": "GST certificate"},
                             files={"file": ("gst.pdf", make_pdf("GSTIN 27AAPFU0939F1ZV"), "application/pdf")})
    assert gst.status_code == 201
    form = "ANNEXURE-B\nName of the Bidder : ____\nCopy of GST registration certificate to be enclosed.\nSignature of authorised signatory"
    r = await fclient.post("/annexures", headers=h, data={"tender_id": str(tender.id)}, files={"file": ("b.pdf", make_pdf(form), "application/pdf")})
    annexure_id = uuid.UUID(r.json()["id"])
    await run_annexure(session, store, annexure_id)
    names = zipfile.ZipFile(io.BytesIO((await fclient.get(f"/tenders/{tender.id}/bid-pack", headers=h)).content)).namelist()
    assert any(n.startswith("Attachments/GST certificate") for n in names), names
    a = await session.get(Annexure, annexure_id)
    await session.refresh(a)
    assert (await fclient.delete(f"/annexures/{annexure_id}", headers=h)).status_code == 204
    doc = await session.get(BidDocument, a.bid_document_id)
    await session.refresh(doc)
    assert doc.removed_at is not None


async def test_split_parent_is_not_filled(fclient, admin_user, auth_headers, session, store, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    r = await fclient.post("/annexures", headers=h, files={"file": ("forms.pdf", make_pdf(TWO_ON_ONE_PAGE), "application/pdf")})
    await run_annexure(session, store, uuid.UUID(r.json()["id"]))
    again = await fclient.post(f"/annexures/{r.json()['id']}/fill", headers=h)
    assert again.status_code == 409 and "each" in again.json()["detail"]
