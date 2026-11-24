from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models import ActivityLog, CrawlRun, Tender
from app.tenders.schemas import TenderIn
from app.tenders.service import upsert_tenders

IST = ZoneInfo("Asia/Kolkata")


def rec(ref="2026_BCD_1", **kw) -> TenderIn:
    base = {"portal": "jharkhand", "portal_ref": ref, "title": f"Tender {ref}"}
    base.update(kw)
    return TenderIn(**base)


async def _get(session, company, ref, portal="jharkhand") -> list[Tender]:
    rows = await session.execute(
        select(Tender).where(Tender.company_id == company.id, Tender.portal == portal, Tender.portal_ref == ref)
    )
    return list(rows.scalars())


async def test_upsert_creates_then_updates_not_duplicates(session, company):
    first = await upsert_tenders(session, company.id, [rec(closing_at=datetime(2026, 12, 1, 11, 0, tzinfo=IST))])
    assert (first.created, first.updated) == (1, 0)
    second = await upsert_tenders(session, company.id, [rec(closing_at=datetime(2026, 12, 8, 11, 0, tzinfo=IST))])
    assert (second.created, second.updated) == (0, 1)
    rows = await _get(session, company, "2026_BCD_1")
    assert len(rows) == 1
    await session.refresh(rows[0])
    assert rows[0].closing_at == datetime(2026, 12, 8, 11, 0, tzinfo=IST)


async def test_upsert_does_not_blank_existing_value(session, company):
    await upsert_tenders(session, company.id, [rec(value_inr=Decimal("9754441"), authority="EE BCD")])
    await upsert_tenders(session, company.id, [rec(value_inr=None, authority=None)])
    (t,) = await _get(session, company, "2026_BCD_1")
    await session.refresh(t)
    assert t.value_inr == Decimal("9754441")
    assert t.authority == "EE BCD"


async def test_upsert_merges_raw(session, company):
    await upsert_tenders(session, company.id, [rec(raw={"a": 1})])
    await upsert_tenders(session, company.id, [rec(raw={"b": 2})])
    (t,) = await _get(session, company, "2026_BCD_1")
    await session.refresh(t)
    assert t.raw == {"a": 1, "b": 2}


async def test_new_documents_flag_shortlisted_only(session, company):
    await upsert_tenders(session, company.id, [rec("S1", expected_documents=["NIT.pdf"]), rec("N1", expected_documents=["NIT.pdf"])])
    (shortlisted,) = await _get(session, company, "S1")
    shortlisted.status = "shortlisted"
    await session.flush()
    await upsert_tenders(
        session,
        company.id,
        [rec("S1", expected_documents=["NIT.pdf", "Corrigendum.pdf"]), rec("N1", expected_documents=["NIT.pdf", "Corrigendum.pdf"])],
    )
    (s1,) = await _get(session, company, "S1")
    (n1,) = await _get(session, company, "N1")
    await session.refresh(s1)
    await session.refresh(n1)
    assert s1.documents_changed is True
    assert s1.expected_documents == ["NIT.pdf", "Corrigendum.pdf"]
    assert s1.status == "shortlisted"
    assert n1.documents_changed is False


async def test_list_filters_and_pagination(client, session, company, member_user, auth_headers):
    await upsert_tenders(
        session,
        company.id,
        [
            rec("A", title="Laptop supply", value_inr=Decimal("500000"), authority="JUIDCO", closing_at=datetime(2026, 12, 1, tzinfo=IST)),
            rec("B", title="Road repair", value_inr=Decimal("9000000"), authority="RCD", closing_at=datetime(2026, 12, 5, tzinfo=IST)),
            rec("C", portal="gem", title="Laptop and printer", value_inr=None, closing_at=datetime(2026, 12, 3, tzinfo=IST)),
        ],
    )
    h = auth_headers(member_user)
    all_ = (await client.get("/tenders", headers=h)).json()
    assert all_["total"] == 3
    assert [t["portal_ref"] for t in all_["items"]] == ["A", "C", "B"]  # closing ascending
    assert (await client.get("/tenders?portal=gem", headers=h)).json()["total"] == 1
    assert (await client.get("/tenders?q=laptop", headers=h)).json()["total"] == 2
    assert (await client.get("/tenders?q=juidco", headers=h)).json()["total"] == 1
    assert (await client.get("/tenders?value_min=1000000", headers=h)).json()["total"] == 1
    assert (await client.get("/tenders?closing_to=2026-12-03T23:59:00%2B05:30", headers=h)).json()["total"] == 2
    page = (await client.get("/tenders?page=2&page_size=2", headers=h)).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert (await client.get("/tenders?status=shortlisted", headers=h)).json()["total"] == 0


async def test_list_requires_login(client):
    assert (await client.get("/tenders")).status_code == 401


async def test_manual_tender_created_with_portal_manual(client, member_user, auth_headers):
    resp = await client.post(
        "/tenders",
        headers=auth_headers(member_user),
        json={"title": "Tender from email", "reference_no": "REF-9", "authority": "XYZ", "emd_inr": "25000"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["portal"] == "manual"
    assert body["portal_ref"]
    assert body["status"] == "new"
    assert Decimal(body["emd_inr"]) == Decimal("25000")


async def test_get_tender_404(client, member_user, auth_headers):
    resp = await client.get("/tenders/00000000-0000-0000-0000-000000000000", headers=auth_headers(member_user))
    assert resp.status_code == 404


async def test_status_change_logged(client, session, company, member_user, auth_headers):
    await upsert_tenders(session, company.id, [rec("X")])
    (t,) = await _get(session, company, "X")
    resp = await client.patch(f"/tenders/{t.id}/status", headers=auth_headers(member_user), json={"status": "shortlisted"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "shortlisted"
    logs = (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.status_changed"))).scalars().all()
    assert len(logs) == 1 and logs[0].details == {"from": "new", "to": "shortlisted"}


async def test_invalid_status_422(client, session, company, member_user, auth_headers):
    await upsert_tenders(session, company.id, [rec("Y")])
    (t,) = await _get(session, company, "Y")
    resp = await client.patch(f"/tenders/{t.id}/status", headers=auth_headers(member_user), json={"status": "won"})
    assert resp.status_code == 422


async def test_ingest_requires_runner_token(client):
    resp = await client.post("/ingest/tenders", json={"source": "cppp", "records": []})
    assert resp.status_code == 401


async def test_ingest_upserts_and_records_run(client, session, company):
    body = {
        "source": "cppp",
        "records": [rec("R1", portal="cppp").model_dump(mode="json"), rec("R2", portal="cppp").model_dump(mode="json")],
        "warnings": ["org 'Foo' not found"],
    }
    resp = await client.post("/ingest/tenders", json=body, headers={"X-Runner-Token": "test-runner-token"})
    assert resp.status_code == 200
    assert resp.json() == {"created": 2, "updated": 0}
    run = (await session.execute(select(CrawlRun))).scalars().one()
    assert (run.source, run.mode, run.status, run.found, run.created) == ("cppp", "runner", "succeeded", 2, 2)
    assert run.warnings == ["org 'Foo' not found"]


async def test_ingest_skips_wrong_portal_for_source(client, session):
    body = {"source": "cppp", "records": [rec("R1", portal="gem").model_dump(mode="json")]}
    resp = await client.post("/ingest/tenders", json=body, headers={"X-Runner-Token": "test-runner-token"})
    assert resp.status_code == 200
    assert resp.json() == {"created": 0, "updated": 0}
    run = (await session.execute(select(CrawlRun))).scalars().one()
    assert any("R1" in w and "not cppp" in w for w in run.warnings)


# --- review fixes: field limits, timezones, per-record validation ---------------------------


async def test_long_portal_text_fields_are_stored(session, company):
    long = "X" * 500
    await upsert_tenders(session, company.id, [rec("L1", location=long, category=long, pincode="834001 (Ranchi)", reference_no=long)])
    (t,) = await _get(session, company, "L1")
    await session.refresh(t)
    assert t.location == long and t.pincode == "834001 (Ranchi)"


def test_amount_too_large_for_column_becomes_none():
    assert rec(value_inr=Decimal("1" + "0" * 15)).value_inr is None
    assert rec(value_inr=Decimal("999999999999.99")).value_inr == Decimal("999999999999.99")


def test_naive_datetimes_are_treated_as_ist():
    t = rec(closing_at="2026-12-01T11:00")
    assert t.closing_at == datetime(2026, 12, 1, 11, 0, tzinfo=IST)


async def test_manual_tender_naive_closing_is_ist(client, member_user, auth_headers):
    resp = await client.post(
        "/tenders", headers=auth_headers(member_user), json={"title": "From email", "closing_at": "2026-12-01T11:00"}
    )
    assert datetime.fromisoformat(resp.json()["closing_at"]) == datetime(2026, 12, 1, 11, 0, tzinfo=IST)


async def test_ingest_skips_invalid_record_with_warning(client, session):
    good = rec("G1", portal="cppp").model_dump(mode="json")
    bad = {"portal": "cppp", "portal_ref": "B1", "title": ""}  # empty title is invalid
    resp = await client.post(
        "/ingest/tenders", json={"source": "cppp", "records": [good, bad]}, headers={"X-Runner-Token": "test-runner-token"}
    )
    assert resp.status_code == 200
    assert resp.json() == {"created": 1, "updated": 0}
    run = (await session.execute(select(CrawlRun))).scalars().one()
    assert any("B1" in w for w in run.warnings)
