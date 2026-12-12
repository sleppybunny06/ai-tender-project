"""A person reviews an annexure: edits values, picks the signatory, fills again; tender annexures come through this
flow, and the bid pack carries the filled annexure and its attachments."""

import io
import uuid
import zipfile
from decimal import Decimal

import pymupdf
from sqlalchemy import select

from app.annexures import fill as annexure_fill
from app.annexures import identify, match
from app.annexures.jobs import run_annexure
from app.models import Annexure, BidDocument, ExtractedItem, Job, LibraryDocument, StoredFile
from app.reading.pipeline import text_of
from tests.reading_fixtures import attach, make_pdf, make_tender

FORM = """ANNEXURE-C
FORMAT OF BIDDER'S PARTICULARS
1. Name of the Bidder : ____________
2. CIN : ____________
3. Copy of GST registration certificate to be enclosed.
Signature of authorised signatory with seal
"""
PROFILE = {"legal_name": "Demo IT Solutions Pvt Ltd", "signatory_name": "A. Kumar", "signatory_designation": "Director",
           "directors": [{"name": "A. Kumar", "designation": "Director"}, {"name": "S. Devi", "designation": "Managing Director"}]}


def no_ai(monkeypatch):
    for module in (identify, match, annexure_fill):
        monkeypatch.setattr(module, "ai_enabled", lambda: False)


async def uploaded(fclient, h, session, store) -> Annexure:
    assert (await fclient.put("/company/profile", headers=h, json=PROFILE)).status_code == 200
    r = await fclient.post("/annexures", headers=h, files={"file": ("c.pdf", make_pdf(FORM), "application/pdf")})
    a = await session.get(Annexure, uuid.UUID(r.json()["id"]))
    await run_annexure(session, store, a.id)
    await session.refresh(a)
    return a


async def test_edit_item_marks_fill_stale(fclient, admin_user, auth_headers, session, store, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    a = await uploaded(fclient, h, session, store)
    assert [s["state"] for s in a.steps.values() if isinstance(s, dict) and "state" in s] == ["done"] * 5
    cin = next(i for i in a.items if i["label"] == "CIN")
    r = await fclient.patch(f"/annexures/{a.id}/items/{cin['id']}", headers=h, json={"value": "U72200JH2016PTC000001"})
    assert r.status_code == 200, r.text
    body = r.json()
    edited = next(i for i in body["items"] if i["id"] == cin["id"])
    assert edited["value"] == "U72200JH2016PTC000001" and edited["edited_by_person"] and edited["source"] == {"type": "person"}
    assert edited["state"] == "matched"
    steps = {s["name"]: s for s in body["steps"]}
    assert steps["match"]["state"] == "done" and steps["fill"]["state"] == "waiting" and steps["fill"]["message"] == "Changed — fill again"
    assert (await fclient.patch(f"/annexures/{a.id}/items/nope", headers=h, json={"value": "x"})).status_code == 404
    assert (await fclient.patch(f"/annexures/{a.id}/items/{cin['id']}", headers=h, json={"state": "bogus"})).status_code == 422


async def test_refill_uses_edit(fclient, admin_user, auth_headers, session, store, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    a = await uploaded(fclient, h, session, store)
    cin = next(i for i in a.items if i["label"] == "CIN")
    await fclient.patch(f"/annexures/{a.id}/items/{cin['id']}", headers=h, json={"value": "U72200JH2016PTC000001"})
    r = await fclient.post(f"/annexures/{a.id}/fill", headers=h)
    assert r.status_code == 202
    jobs = (await session.scalars(select(Job).where(Job.kind == "annexure_process"))).all()
    assert len(jobs) == 2
    await run_annexure(session, store, a.id)
    await session.refresh(a)
    doc = await session.get(BidDocument, a.bid_document_id)
    await session.refresh(doc)
    assert "U72200JH2016PTC000001" in doc.body and "CIN" not in doc.missing
    # The edit survives a fresh match too
    await fclient.post(f"/annexures/{a.id}/rerun", headers=h, json={"from_step": "match"})
    await run_annexure(session, store, a.id)
    await session.refresh(a)
    assert next(i for i in a.items if i["label"] == "CIN")["value"] == "U72200JH2016PTC000001"


async def test_signatory_choice_changes_signature_block(fclient, admin_user, auth_headers, session, store, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    a = await uploaded(fclient, h, session, store)
    assert (await fclient.patch(f"/annexures/{a.id}", headers=h, json={"signatory": {"kind": "director", "index": 5}})).status_code == 422
    r = await fclient.patch(f"/annexures/{a.id}", headers=h, json={"signatory": {"kind": "director", "index": 1}})
    assert r.status_code == 200, r.text
    assert {s["name"]: s["state"] for s in r.json()["steps"]}["match"] == "waiting"
    await run_annexure(session, store, a.id)
    pdf = await fclient.get(f"/bid-documents/{a.bid_document_id}/file", headers=h)
    text = "".join(p.get_text() for p in pymupdf.open(stream=pdf.content, filetype="pdf"))
    assert "S. Devi" in text and "Managing Director" in text


async def test_orphans_can_be_dismissed(fclient, admin_user, auth_headers, session, store, company):
    a = Annexure(company_id=company.id, title="x", source="upload", steps={}, orphaned_edits=[{"label": "GST", "value": "1"}, {"label": "PAN", "value": "2"}])
    session.add(a)
    await session.commit()
    h = auth_headers(admin_user)
    r = await fclient.delete(f"/annexures/{a.id}/orphans/0", headers=h)
    assert r.status_code == 200 and r.json()["orphaned_edits"] == [{"label": "PAN", "value": "2"}]
    assert (await fclient.delete(f"/annexures/{a.id}/orphans/7", headers=h)).status_code == 404


async def _tender_with_form(fclient, h, session, store, company):
    assert (await fclient.put("/company/profile", headers=h, json=PROFILE)).status_code == 200
    tender = await make_tender(session, company, reference_no="JH/IT/2026/12", emd_inr=Decimal("50000"))
    tf = await attach(session, store, company, tender, "nit.pdf", make_pdf("Notice inviting tender", FORM, "General conditions"))
    await text_of(session, store, await session.get(StoredFile, tf.stored_file_id))
    item = ExtractedItem(company_id=company.id, tender_id=tender.id, kind="annexure", text="Annexure-C: Format of bidder's particulars",
                         origin_text="x", source="rule", page=2, tender_file_id=tf.id, snippet="ANNEXURE-C")
    session.add(item)
    await session.commit()
    return tender, item


async def test_tender_reading_creates_annexures_not_tender_forms(fclient, admin_user, auth_headers, session, store, company, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    tender, item = await _tender_with_form(fclient, h, session, store, company)
    prepared = (await fclient.post(f"/tenders/{tender.id}/bid-documents/prepare", headers=h)).json()
    assert not any(d["source"] in ("tender_form", "ai") for d in prepared["drafts"])
    annexures = (await fclient.get(f"/annexures?tender_id={tender.id}", headers=h)).json()
    assert [x["extracted_item_id"] for x in annexures] == [str(item.id)]
    assert prepared["forms"][0]["annexure_id"] == annexures[0]["id"]
    await fclient.post(f"/tenders/{tender.id}/bid-documents/prepare", headers=h)
    assert len((await fclient.get(f"/annexures?tender_id={tender.id}", headers=h)).json()) == 1  # not twice
    await run_annexure(session, store, uuid.UUID(annexures[0]["id"]))
    a = await session.get(Annexure, uuid.UUID(annexures[0]["id"]))
    await session.refresh(a)
    assert a.page_from == 2 and a.page_to >= 2
    assert "Demo IT Solutions Pvt Ltd" in (await session.get(BidDocument, a.bid_document_id)).body


async def test_bid_pack_has_annexure_document_and_attachments(fclient, admin_user, auth_headers, session, store, company, monkeypatch):
    no_ai(monkeypatch)
    h = auth_headers(admin_user)
    tender, item = await _tender_with_form(fclient, h, session, store, company)
    old = BidDocument(company_id=company.id, tender_id=tender.id, source="tender_form", title="Old Annexure-C draft", body="old",
                      missing=[], extracted_item_id=item.id)
    session.add(old)
    up = await fclient.post("/library", headers=h, data={"doc_type": "GST certificate"},
                            files={"file": ("gst.pdf", make_pdf("GSTIN 27AAPFU0939F1ZV"), "application/pdf")})
    assert up.status_code in (200, 201), up.text
    await session.commit()
    await fclient.post(f"/tenders/{tender.id}/bid-documents/prepare", headers=h)
    a = await session.scalar(select(Annexure).where(Annexure.extracted_item_id == item.id))
    await run_annexure(session, store, a.id)
    await session.refresh(a)
    attachment = next(i for i in a.items if i["kind"] == "attachment")
    assert attachment["library_document_id"]
    pack = await fclient.get(f"/tenders/{tender.id}/bid-pack", headers=h)
    zf = zipfile.ZipFile(io.BytesIO(pack.content))
    names = zf.namelist()
    forms = [n for n in names if n.startswith("1-forms/")]
    assert any("Annexure-C" in n for n in forms) and not any("Old Annexure-C" in n for n in forms)
    assert any(n.startswith("Attachments/GST certificate - ") for n in names), names
    readme = zf.read("README.txt").decode()
    assert "Attachments/GST certificate" in readme
    assert (await session.scalar(select(LibraryDocument).where(LibraryDocument.company_id == company.id))) is not None
