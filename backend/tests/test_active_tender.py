from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import ActivityLog, StoredFile, TenderFile, User
from tests.test_tender_files import make_tender, pdf

SHORTLIST_FIRST = "Shortlist this tender before collecting its documents"


def minutes_from_now(iso: str) -> float:
    return (datetime.fromisoformat(iso) - datetime.now(UTC)).total_seconds() / 60


async def activate(c, headers, tender_id):
    return await c.put("/active-tender", headers=headers, json={"tender_id": str(tender_id)})


async def set_expiry(session, user, when: datetime) -> None:
    db_user = await session.get(User, user.id)
    db_user.active_tender_expires_at = when
    await session.flush()


async def test_put_sets_and_get_returns_it(client, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="shortlisted", expected=["NIT.pdf"])
    r = await activate(client, auth_headers(admin_user), t.id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tender_id"] == str(t.id)
    assert body["title"] == "T"
    assert body["expected_documents"] == ["NIT.pdf"]
    assert 29 <= minutes_from_now(body["expires_at"]) <= 31

    got = await client.get("/active-tender", headers=auth_headers(admin_user))
    assert got.status_code == 200
    assert got.json()["tender_id"] == str(t.id)


async def test_get_is_null_when_unset(client, admin_user, auth_headers):
    r = await client.get("/active-tender", headers=auth_headers(admin_user))
    assert r.status_code == 200
    assert r.json() is None


async def test_get_is_null_after_expiry(client, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="shortlisted")
    await activate(client, auth_headers(admin_user), t.id)
    await set_expiry(session, admin_user, datetime.now(UTC) - timedelta(minutes=1))
    r = await client.get("/active-tender", headers=auth_headers(admin_user))
    assert r.json() is None


@pytest.mark.parametrize("status", ["new", "dropped"])
async def test_put_new_or_dropped_tender_409(client, session, company, admin_user, auth_headers, status):
    t = await make_tender(session, company, status=status)
    r = await activate(client, auth_headers(admin_user), t.id)
    assert r.status_code == 409
    assert r.json()["detail"] == SHORTLIST_FIRST


async def test_put_other_company_tender_404(client, session, admin_user, outsider, auth_headers):
    from app.models import Tender

    t = Tender(company_id=outsider.company_id, portal="manual", portal_ref="x-1", title="Theirs", raw={}, status="shortlisted")
    session.add(t)
    await session.flush()
    r = await activate(client, auth_headers(admin_user), t.id)
    assert r.status_code == 404


async def test_delete_clears(client, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="documents_received")
    await activate(client, auth_headers(admin_user), t.id)
    r = await client.delete("/active-tender", headers=auth_headers(admin_user))
    assert r.status_code == 204
    assert (await client.get("/active-tender", headers=auth_headers(admin_user))).json() is None


async def test_active_tender_is_per_user(client, session, company, admin_user, member_user, auth_headers):
    t = await make_tender(session, company, status="analysed")
    await activate(client, auth_headers(admin_user), t.id)
    r = await client.get("/active-tender", headers=auth_headers(member_user))
    assert r.json() is None


async def test_put_logs_activity(client, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="shortlisted")
    await activate(client, auth_headers(admin_user), t.id)
    logs = (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.collect_started"))).scalars().all()
    assert [log.entity_id for log in logs] == [t.id]


# --- uploads from the extension -------------------------------------------------------------

NO_ACTIVE = "No tender is collecting documents. Click Get documents in the app first."
CHANGED = "The tender collecting documents has changed. Nothing was saved."


async def send(c, headers, tender_id, name: str, content: bytes):
    return await c.post(
        "/active-tender/files",
        headers=headers,
        files=[("file", (name, content, "application/octet-stream"))],
        data={"tender_id": str(tender_id)},
    )


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


async def test_upload_to_active_attaches_and_extends(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    t = await make_tender(session, company, status="shortlisted")
    await activate(fclient, h, t.id)
    await set_expiry(session, admin_user, datetime.now(UTC) + timedelta(minutes=5))

    r = await send(fclient, h, t.id, "NIT.pdf", pdf())
    assert r.status_code == 200, r.text
    assert [f["filename"] for f in r.json()["attached"]] == ["NIT.pdf"]
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=h)).json()
    assert [f["filename"] for f in listed["files"]] == ["NIT.pdf"]
    active = (await fclient.get("/active-tender", headers=h)).json()
    assert 29 <= minutes_from_now(active["expires_at"]) <= 31
    log = (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.files_uploaded"))).scalars().one()
    assert log.details["via"] == "extension"


async def test_upload_without_active_409_nothing_stored(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="shortlisted")
    before = await count(session, StoredFile)
    r = await send(fclient, auth_headers(admin_user), t.id, "NIT.pdf", pdf())
    assert r.status_code == 409
    assert r.json()["detail"] == NO_ACTIVE
    assert await count(session, StoredFile) == before


async def test_upload_after_expiry_409(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    t = await make_tender(session, company, status="shortlisted")
    await activate(fclient, h, t.id)
    await set_expiry(session, admin_user, datetime.now(UTC) - timedelta(minutes=1))
    before = await count(session, StoredFile)
    r = await send(fclient, h, t.id, "NIT.pdf", pdf())
    assert r.status_code == 409
    assert r.json()["detail"] == NO_ACTIVE
    assert await count(session, StoredFile) == before


async def test_upload_for_switched_tender_409(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    a = await make_tender(session, company, status="shortlisted")
    b = await make_tender(session, company, status="shortlisted")
    await activate(fclient, h, a.id)
    await activate(fclient, h, b.id)
    r = await send(fclient, h, a.id, "NIT.pdf", pdf())
    assert r.status_code == 409
    assert r.json()["detail"] == CHANGED
    assert (await fclient.get(f"/tenders/{a.id}/files", headers=h)).json()["files"] == []


async def test_upload_rejected_type_does_not_extend(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    t = await make_tender(session, company, status="shortlisted")
    await activate(fclient, h, t.id)
    await set_expiry(session, admin_user, datetime.now(UTC) + timedelta(minutes=5))
    r = await send(fclient, h, t.id, "setup.exe", b"MZ")
    assert r.status_code == 200, r.text
    assert r.json()["rejected"][0]["status"] == 415
    active = (await fclient.get("/active-tender", headers=h)).json()
    assert 4 <= minutes_from_now(active["expires_at"]) <= 6


async def test_same_bytes_twice_one_attachment(fclient, session, company, admin_user, auth_headers):
    h = auth_headers(admin_user)
    t = await make_tender(session, company, status="shortlisted", expected=["tendernotice_1.PDF"])
    await activate(fclient, h, t.id)
    first = await send(fclient, h, t.id, "Tendernotice_1.pdf", pdf(7))
    second = await send(fclient, h, t.id, "Tendernotice_1.pdf", pdf(7))
    assert first.json()["attached"][0]["id"] == second.json()["attached"][0]["id"]
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=h)).json()
    assert len(listed["files"]) == 1
    assert listed["expected"][0]["received"] is True
    rows = await session.scalar(select(func.count(TenderFile.id)).where(TenderFile.tender_id == t.id))
    assert rows == 1

