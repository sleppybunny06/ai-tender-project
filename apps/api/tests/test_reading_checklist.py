import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.models import ActivityLog, ExtractedItem, LibraryDocument, StoredFile
from app.reading.checklist import title_match
from tests.reading_fixtures import make_tender

TODAY = date.today()


async def library_doc(session, company, doc_type, title, *, valid_until=None, year=None, age_days=0, removed=False) -> LibraryDocument:
    sha = uuid.uuid4().hex * 2
    stored = StoredFile(company_id=company.id, sha256=sha, size=10, content_type="application/pdf", storage_key=f"blobs/{sha[:2]}/{sha}", original_name=f"{title}.pdf")
    session.add(stored)
    await session.flush()
    doc = LibraryDocument(
        company_id=company.id, doc_type=doc_type, title=title, stored_file_id=stored.id, filename=f"{title}.pdf",
        valid_until=valid_until, year=year, created_at=datetime.now(UTC) - timedelta(days=age_days),
        removed_at=datetime.now(UTC) if removed else None,
    )
    session.add(doc)
    await session.flush()
    return doc


async def requirement(session, tender, text, doc_type, **extra) -> ExtractedItem:
    item = ExtractedItem(
        company_id=tender.company_id, tender_id=tender.id, kind="required_document", text=text, origin_text=text,
        doc_type=doc_type, source="rule", page=extra.pop("page", 2), snippet=extra.pop("snippet", f"1. {text}"), **extra,
    )
    session.add(item)
    await session.flush()
    return item


async def checklist(fclient, headers, tender) -> dict:
    r = await fclient.get(f"/tenders/{tender.id}/checklist", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def entry_for(body, item) -> dict:
    return next(e for e in body["entries"] if e["item"]["id"] == str(item.id))


async def test_type_match_prefers_valid_newest(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    gst = await requirement(session, tender, "GST registration certificate", "GST certificate")
    await library_doc(session, company, "GST certificate", "GST old", valid_until=TODAY - timedelta(days=10), age_days=1)
    await library_doc(session, company, "GST certificate", "GST till 2 years", valid_until=TODAY + timedelta(days=730), age_days=30)
    await library_doc(session, company, "GST certificate", "GST till 1 year", valid_until=TODAY + timedelta(days=365), age_days=2)
    e = entry_for(await checklist(fclient, auth_headers(admin_user), tender), gst)
    assert (e["status"], e["match"], e["document"]["title"], e["warnings"]) == ("present", "type", "GST till 2 years", [])
    assert set(e["document"]) == {"id", "title", "doc_type", "valid_until", "stored_file_id"}


async def test_expired_only_match_is_present_with_warning(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    gst = await requirement(session, tender, "GST registration certificate", "GST certificate")
    expired_on = TODAY - timedelta(days=5)
    await library_doc(session, company, "GST certificate", "GST old", valid_until=expired_on)
    e = entry_for(await checklist(fclient, auth_headers(admin_user), tender), gst)
    assert (e["status"], e["document"]["title"]) == ("present", "GST old")
    assert e["warnings"] == [{"code": "expired", "date": expired_on.isoformat()}]


async def test_other_type_title_match(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    oem = await requirement(session, tender, "OEM Authorization Certificate", "Other")
    await library_doc(session, company, "Other", "OEM authorization letter - Dell")
    await library_doc(session, company, "Other", "Company profile")
    e = entry_for(await checklist(fclient, auth_headers(admin_user), tender), oem)
    assert (e["status"], e["match"], e["document"]["title"]) == ("present", "title", "OEM authorization letter - Dell")


def test_title_match_rules():
    def doc(title, age):
        return LibraryDocument(title=title, doc_type="Other", created_at=datetime.now(UTC) - timedelta(days=age))

    letters = [doc("OEM authorization letter - Lenovo", 5), doc("OEM authorization letter - Dell", 1)]
    assert title_match("OEM Authorization Certificate", letters).title == "OEM authorization letter - Dell"
    assert title_match("Certificate (Requested in ATC)", letters) is None
    assert title_match("Valid scanned copy of the certificate", [doc("Certificate copy", 1)]) is None


async def test_missing_keeps_quote_and_page(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    labour = await requirement(session, tender, "Valid labour licence.", "Labour licence", page=4, snippet="7. Valid labour licence.")
    e = entry_for(await checklist(fclient, auth_headers(admin_user), tender), labour)
    assert (e["status"], e["document"], e["match"]) == ("missing", None, None)
    assert (e["item"]["page"], e["item"]["snippet"]) == (4, "7. Valid labour licence.")


async def test_years_warning(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company)
    turnover = await requirement(session, tender, "CA turnover certificate for the last 3 years", "CA turnover certificate", years_required=3)
    await library_doc(session, company, "CA turnover certificate", "Turnover 24-25", year="2024-25")
    await library_doc(session, company, "CA turnover certificate", "Turnover 23-24", year="2023-24")
    await library_doc(session, company, "CA turnover certificate", "Turnover 23-24 copy", year="2023-24")
    await library_doc(session, company, "CA turnover certificate", "Turnover 22-23 removed", year="2022-23", removed=True)
    e = entry_for(await checklist(fclient, auth_headers(admin_user), tender), turnover)
    assert e["status"] == "present"
    assert e["warnings"] == [{"code": "years", "required": 3, "available": 2}]


async def test_override_not_applicable_and_will_arrange(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    pan = await requirement(session, tender, "PAN card of the firm.", "PAN card")
    r = await fclient.put(f"/tenders/{tender.id}/checklist/{pan.id}", headers=h, json={"choice": "not_applicable"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["document"], r.json()["item"]["checklist_choice"]) == ("not_applicable", None, "not_applicable")
    r = await fclient.put(f"/tenders/{tender.id}/checklist/{pan.id}", headers=h, json={"choice": "will_arrange"})
    assert r.json()["status"] == "will_arrange"
    await session.refresh(pan)
    assert (pan.checklist_choice, pan.user_edited) == ("will_arrange", False)
    log = (await session.scalars(select(ActivityLog).where(ActivityLog.action == "tender.checklist_changed"))).all()
    assert [entry.details["choice"] for entry in log] == ["not_applicable", "will_arrange"]


async def test_override_specific_file(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    oem = await requirement(session, tender, "Certificate (Requested in ATC)", "Other")
    doc = await library_doc(session, company, "ISO certificate", "ISO 9001")
    r = await fclient.put(f"/tenders/{tender.id}/checklist/{oem.id}", headers=h, json={"choice": "file", "library_document_id": str(doc.id)})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["match"], r.json()["document"]["id"]) == ("present", "user", str(doc.id))
    back = await fclient.put(f"/tenders/{tender.id}/checklist/{oem.id}", headers=h, json={"choice": "auto"})
    assert (back.json()["status"], back.json()["match"]) == ("missing", None)
    await session.refresh(oem)
    assert oem.chosen_library_document_id is None


async def test_chosen_file_removed_warns_missing(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    pan = await requirement(session, tender, "PAN card of the firm.", "PAN card")
    doc = await library_doc(session, company, "PAN card", "PAN")
    await fclient.put(f"/tenders/{tender.id}/checklist/{pan.id}", headers=h, json={"choice": "file", "library_document_id": str(doc.id)})
    doc.removed_at = datetime.now(UTC)
    await session.flush()
    e = entry_for(await checklist(fclient, h, tender), pan)
    assert (e["status"], e["document"], e["warnings"]) == ("missing", None, [{"code": "chosen_removed"}])


async def test_other_company_library_document_rejected(fclient, session, company, admin_user, outsider, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    pan = await requirement(session, tender, "PAN card of the firm.", "PAN card")
    other_company = await session.get(type(company), outsider.company_id)
    theirs = await library_doc(session, other_company, "PAN card", "Their PAN")
    url = f"/tenders/{tender.id}/checklist/{pan.id}"
    assert (await fclient.put(url, headers=h, json={"choice": "file", "library_document_id": str(theirs.id)})).status_code == 404
    assert (await fclient.put(url, headers=h, json={"choice": "file"})).status_code == 422
    assert (await fclient.put(url, headers=auth_headers(outsider), json={"choice": "auto"})).status_code == 404
    assert (await fclient.get(f"/tenders/{tender.id}/checklist", headers=auth_headers(outsider))).status_code == 404


async def test_superseded_and_removed_items_excluded(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    live = await requirement(session, tender, "PAN card of the firm.", "PAN card")
    old = await requirement(session, tender, "Old PAN wording", "PAN card", superseded_at=datetime.now(UTC))
    gone = await requirement(session, tender, "Labour licence", "Labour licence", removed_at=datetime.now(UTC))
    await session.flush()
    body = await checklist(fclient, h, tender)
    assert [e["item"]["id"] for e in body["entries"]] == [str(live.id)]
    assert (await fclient.put(f"/tenders/{tender.id}/checklist/{old.id}", headers=h, json={"choice": "auto"})).status_code == 404
    assert (await fclient.put(f"/tenders/{tender.id}/checklist/{gone.id}", headers=h, json={"choice": "auto"})).status_code == 404


async def test_counts(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await requirement(session, tender, "GST certificate", "GST certificate")
    await requirement(session, tender, "PAN card", "PAN card")
    await requirement(session, tender, "Labour licence", "Labour licence", checklist_choice="not_applicable")
    await requirement(session, tender, "ISO certificate", "ISO certificate", checklist_choice="will_arrange")
    await library_doc(session, company, "GST certificate", "GST")
    body = await checklist(fclient, h, tender)
    assert body["counts"] == {"present": 1, "missing": 1, "not_applicable": 1, "will_arrange": 1}
