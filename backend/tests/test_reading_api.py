import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.models import ExtractedItem, Job, TenderAnalysis
from app.reading.pipeline import JOB_KIND_READ, run_reading
from tests.reading_fixtures import FIXTURES, attach, make_pdf, make_tender

NIC_PAGES = (FIXTURES / "nic_nit.txt").read_text(encoding="utf-8").split("\f")


async def read_jobs(session) -> int:
    return await session.scalar(select(func.count()).select_from(Job).where(Job.kind == JOB_KIND_READ))


async def read_now(fclient, session, store, headers, tender) -> dict:
    """Start reading through the API, run the job inline, and return GET /analysis."""
    started = await fclient.post(f"/tenders/{tender.id}/analysis", headers=headers)
    assert started.status_code == 202, started.text
    await run_reading(session, store, uuid.UUID(started.json()["id"]))
    body = (await fclient.get(f"/tenders/{tender.id}/analysis", headers=headers)).json()
    await session.refresh(tender)
    return body


def field(body: dict, key: str) -> dict:
    return next(i for i in body["items"] if i["field_key"] == key)


async def test_start_reading_enqueues_job(fclient, session, store, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    first = await fclient.post(f"/tenders/{tender.id}/analysis", headers=auth_headers(admin_user))
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued" and first.json()["trigger"] == "manual"
    second = await fclient.post(f"/tenders/{tender.id}/analysis", headers=auth_headers(admin_user))
    assert second.json()["id"] == first.json()["id"]
    assert await read_jobs(session) == 1


async def test_start_without_documents_409(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    r = await fclient.post(f"/tenders/{tender.id}/analysis", headers=auth_headers(admin_user))
    assert r.status_code == 409
    assert r.json()["detail"] == "Upload the tender documents first."


async def test_get_reading_before_any_analysis(fclient, session, store, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = (await fclient.get(f"/tenders/{tender.id}/analysis", headers=auth_headers(admin_user))).json()
    assert body["analysis"] is None and body["items"] == []
    assert body["files"] == [
        {"tender_file_id": body["files"][0]["tender_file_id"], "filename": "NIT.pdf", "status": None, "page_count": 0,
         "ocr_pages_done": 0, "ocr_pages_total": 0, "message": None}
    ]


async def test_get_reading_shape(fclient, session, store, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    tf = await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, auth_headers(admin_user), tender)
    assert body["analysis"]["status"] == "done"
    assert body["analysis"]["finished_at"] is not None
    (f,) = body["files"]
    assert (f["filename"], f["status"], f["page_count"]) == ("NIT.pdf", "done", 5)
    kinds = [i["kind"] for i in body["items"]]
    assert kinds == sorted(kinds, key=["field", "required_document", "eligibility", "annexure"].index)
    emd = field(body, "emd_inr")
    assert emd["file"] == {"tender_file_id": str(tf.id), "filename": "NIT.pdf"}
    assert (emd["page"], emd["value"], emd["source"], emd["differs_from_portal"]) == (1, {"inr": "195100.00"}, "rule", False)
    assert emd["snippet"].startswith("EMD Amount")
    udyam = next(i for i in body["items"] if i["doc_type"] == "MSME/Udyam certificate")
    assert udyam["needs_review"] is True and udyam["checklist_choice"] == "auto"


async def test_differs_from_portal_flag(fclient, session, store, company, admin_user, auth_headers):
    tender = await make_tender(session, company, emd_inr=Decimal("100000"))
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, auth_headers(admin_user), tender)
    assert field(body, "emd_inr")["differs_from_portal"] is True
    assert field(body, "value_inr")["differs_from_portal"] is False


async def test_add_edit_delete_item(fclient, session, store, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    added = await fclient.post(
        f"/tenders/{tender.id}/items", headers=h, json={"kind": "eligibility", "text": "  Registered with RCD Jharkhand  "}
    )
    assert added.status_code == 201, added.text
    item = added.json()
    assert (item["source"], item["text"], item["file"], item["page"]) == ("user", "Registered with RCD Jharkhand", None, None)

    doc = await fclient.post(f"/tenders/{tender.id}/items", headers=h, json={"kind": "required_document", "text": "OEM letter"})
    assert doc.json()["doc_type"] == "Other"

    edited = await fclient.patch(f"/tenders/{tender.id}/items/{item['id']}", headers=h, json={"text": "Class I contractor in RCD"})
    assert edited.status_code == 200, edited.text
    assert (edited.json()["text"], edited.json()["user_edited"]) == ("Class I contractor in RCD", True)

    removed = await fclient.delete(f"/tenders/{tender.id}/items/{item['id']}", headers=h)
    assert removed.status_code == 204
    listed = (await fclient.get(f"/tenders/{tender.id}/analysis", headers=h)).json()["items"]
    assert [i["text"] for i in listed] == ["OEM letter"]
    row = await session.get(ExtractedItem, uuid.UUID(item["id"]))
    await session.refresh(row)
    assert row.removed_at is not None
    again = await fclient.patch(f"/tenders/{tender.id}/items/{item['id']}", headers=h, json={"text": "x"})
    assert again.status_code == 404


async def test_edit_clears_check_flag(fclient, session, store, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, h, tender)
    udyam = next(i for i in body["items"] if i["doc_type"] == "MSME/Udyam certificate")
    r = await fclient.patch(f"/tenders/{tender.id}/items/{udyam['id']}", headers=h, json={"doc_type": "MSME/Udyam certificate", "years_required": 1})
    assert (r.json()["needs_review"], r.json()["years_required"]) == (False, 1)


async def test_item_validation(fclient, session, store, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    other = await make_tender(session, company, "read-other")
    other_file = await attach(session, store, company, other, "NIT.pdf", make_pdf(*NIC_PAGES))
    url = f"/tenders/{tender.id}/items"
    assert (await fclient.post(url, headers=h, json={"kind": "eligibility", "text": ""})).status_code == 422
    assert (await fclient.post(url, headers=h, json={"kind": "field", "text": "EMD", "field_key": "emd_inr", "value": {"inr": "lots"}})).status_code == 422
    assert (await fclient.post(url, headers=h, json={"kind": "field", "text": "EMD"})).status_code == 422
    assert (await fclient.post(url, headers=h, json={"kind": "eligibility", "text": "x", "years_required": 50})).status_code == 422
    wrong_file = await fclient.post(url, headers=h, json={"kind": "annexure", "text": "Form 1", "tender_file_id": str(other_file.id), "page": 2})
    assert wrong_file.status_code == 422
    ok = await fclient.post(url, headers=h, json={"kind": "field", "text": "EMD", "field_key": "emd_inr", "value": {"inr": "5000"}})
    assert ok.status_code == 201 and ok.json()["value"] == {"inr": "5000.00"}


async def test_editing_filled_field_updates_tender(fclient, session, store, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, h, tender)
    emd = field(body, "emd_inr")
    r = await fclient.patch(f"/tenders/{tender.id}/items/{emd['id']}", headers=h, json={"value": {"inr": "2,00,000"}})
    assert r.status_code == 200, r.text
    await session.refresh(tender)
    assert tender.emd_inr == Decimal("200000")
    closing = field(body, "closing_at")
    r = await fclient.patch(f"/tenders/{tender.id}/items/{closing['id']}", headers=h, json={"value": {"at": "2026-12-03T17:00"}})
    assert r.json()["value"] == {"at": "2026-12-03T17:00:00+05:30"}


async def test_deleting_filled_field_clears_tender(fclient, session, store, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, h, tender)
    r = await fclient.delete(f"/tenders/{tender.id}/items/{field(body, 'emd_inr')['id']}", headers=h)
    assert r.status_code == 204
    await session.refresh(tender)
    assert tender.emd_inr is None
    assert "emd_inr" not in tender.raw["filled_from_documents"]
    assert tender.value_inr == Decimal("9754441.00")


async def test_other_company_404(fclient, session, store, company, admin_user, outsider, auth_headers):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    body = await read_now(fclient, session, store, auth_headers(admin_user), tender)
    item_id = body["items"][0]["id"]
    h = auth_headers(outsider)
    assert (await fclient.get(f"/tenders/{tender.id}/analysis", headers=h)).status_code == 404
    assert (await fclient.post(f"/tenders/{tender.id}/analysis", headers=h)).status_code == 404
    assert (await fclient.post(f"/tenders/{tender.id}/items", headers=h, json={"kind": "eligibility", "text": "x"})).status_code == 404
    assert (await fclient.patch(f"/tenders/{tender.id}/items/{item_id}", headers=h, json={"text": "x"})).status_code == 404
    assert (await fclient.delete(f"/tenders/{tender.id}/items/{item_id}", headers=h)).status_code == 404
    mine = await make_tender(session, outsider_company := await session.get(type(company), outsider.company_id), "read-out")
    assert outsider_company.id != company.id
    assert (await fclient.patch(f"/tenders/{mine.id}/items/{item_id}", headers=h, json={"text": "x"})).status_code == 404


async def upload(fclient, headers, tender, name: str, data: bytes, kind: str = "tender_document"):
    r = await fclient.post(
        f"/tenders/{tender.id}/files", headers=headers,
        files=[("files", (name, data, "application/octet-stream"))], data={"kind": kind},
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_reading_starts_as_soon_as_a_tender_document_is_uploaded(fclient, session, company, admin_user, auth_headers):
    # It no longer waits for every document on the portal's list: the first one is enough.
    h = auth_headers(admin_user)
    tender = await make_tender(session, company, status="shortlisted", expected_documents=["Tendernotice_1.pdf", "BOQ.xls"])
    await upload(fclient, h, tender, "Tendernotice_1.pdf", make_pdf(NIC_PAGES[0]))
    assert await read_jobs(session) == 1
    analysis = await session.scalar(select(TenderAnalysis).where(TenderAnalysis.tender_id == tender.id))
    assert (analysis.trigger, analysis.requested_by, analysis.status) == ("auto", admin_user.id, "queued")


async def test_files_uploaded_together_are_read_once(fclient, session, company, admin_user, auth_headers):
    # The web page sends one request per file. The job waits a few seconds, so the rest of a batch joins the
    # waiting reading instead of starting another.
    h = auth_headers(admin_user)
    tender = await make_tender(session, company, expected_documents=["Tendernotice_1.pdf", "BOQ.xls"])
    before = await session.scalar(select(func.now()))
    await upload(fclient, h, tender, "Tendernotice_1.pdf", make_pdf(NIC_PAGES[0]))
    await upload(fclient, h, tender, "BOQ (1).xls", (FIXTURES / "boq.xls").read_bytes())
    assert await read_jobs(session) == 1
    job = await session.scalar(select(Job).where(Job.kind == JOB_KIND_READ))
    assert 10 <= (job.run_after - before).total_seconds() <= 60


async def test_a_document_added_after_a_reading_is_read_again(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await upload(fclient, h, tender, "NIT.pdf", make_pdf(NIC_PAGES[0]))
    first = await session.scalar(select(TenderAnalysis).where(TenderAnalysis.tender_id == tender.id))
    first.status = "done"
    await session.flush()
    await upload(fclient, h, tender, "Corrigendum.pdf", make_pdf(NIC_PAGES[1]))
    assert await read_jobs(session) == 2
    statuses = sorted((await session.scalars(select(TenderAnalysis.status).where(TenderAnalysis.tender_id == tender.id))).all())
    assert statuses == ["done", "queued"]


async def test_auto_start_for_tender_without_expected_list(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company, status="new")
    await upload(fclient, auth_headers(admin_user), tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    assert await read_jobs(session) == 1


async def test_extra_files_do_not_start_reading(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company, expected_documents=["Tendernotice_1.pdf"])
    await upload(fclient, h, tender, "Our quote.pdf", make_pdf(NIC_PAGES[1]), kind="extra")
    assert await read_jobs(session) == 0
