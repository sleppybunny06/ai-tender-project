import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.files.store import LocalFileStore, blob_key, get_file_store
from app.models import ActivityLog, Company, StoredFile, Tender, TenderFile, User


def pdf(n: int = 0) -> bytes:
    return f"%PDF-1.7 {n}\n".encode() + b"x" * 100


@pytest.fixture
def store(tmp_path):
    return LocalFileStore(tmp_path)


@pytest.fixture
async def fclient(session, store):
    from app.db import get_session
    from app.main import create_app

    app = create_app(start_jobs=False)

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    app.dependency_overrides[get_file_store] = lambda: store
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def make_tender(session, company, *, expected=None, status="new", documents_changed=False) -> Tender:
    t = Tender(
        company_id=company.id, portal="manual", portal_ref=f"m-{uuid.uuid4()}", title="T",
        expected_documents=expected or [], raw={}, status=status, documents_changed=documents_changed,
    )
    session.add(t)
    await session.flush()
    return t


async def other_company_user(session) -> User:
    other = Company(name="Other Co")
    session.add(other)
    await session.flush()
    user = User(company_id=other.id, email=f"{uuid.uuid4().hex[:8]}@other.example", password_hash="x", name="Other", role="admin")
    session.add(user)
    await session.flush()
    return user


async def upload(c, headers, tender_id, *files: tuple[str, bytes], kind: str | None = None):
    return await c.post(
        f"/tenders/{tender_id}/files",
        headers=headers,
        files=[("files", (name, content, "application/octet-stream")) for name, content in files],
        data={"kind": kind} if kind else {},
    )


async def test_upload_attaches_and_lists(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    r = await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))
    assert r.status_code == 200, r.text
    body = r.json()
    (f,) = body["attached"]
    assert f["filename"] == "NIT.pdf"
    assert f["kind"] == "tender_document"
    assert f["size"] == len(pdf())
    assert f["content_type"] == "application/pdf"
    assert f["uploaded_by_name"] == admin_user.name
    assert body["rejected"] == [] and body["skipped"] == []

    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=auth_headers(admin_user))).json()
    assert [x["id"] for x in listed["files"]] == [f["id"]]
    log = (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.files_uploaded"))).scalars().one()
    assert log.details["filenames"] == ["NIT.pdf"]


async def test_batch_with_bad_file_keeps_good_ones(fclient, session, company, admin_user, auth_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 500)
    t = await make_tender(session, company)
    r = await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()), ("setup.exe", b"MZ"), ("scan.pdf", b"x" * 1000))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [f["filename"] for f in body["attached"]] == ["NIT.pdf"]
    assert [(x["filename"], x["status"]) for x in body["rejected"]] == [("setup.exe", 415), ("scan.pdf", 413)]
    assert all(x["message"] for x in body["rejected"])


async def test_same_file_twice_same_tender_no_duplicate(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    a = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    b = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    assert a["id"] == b["id"]
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=auth_headers(admin_user))).json()
    assert len(listed["files"]) == 1


async def test_same_file_two_tenders_one_blob(fclient, session, company, admin_user, auth_headers):
    t1, t2 = await make_tender(session, company), await make_tender(session, company)
    a = (await upload(fclient, auth_headers(admin_user), t1.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    b = (await upload(fclient, auth_headers(admin_user), t2.id, ("NIT copy.pdf", pdf()))).json()["attached"][0]
    assert a["id"] != b["id"]
    assert a["stored_file_id"] == b["stored_file_id"]
    assert await session.scalar(select(func.count()).select_from(StoredFile)) == 1


async def test_expected_documents_matched_case_insensitive(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, expected=["Tendernotice_1.pdf", "BOQ  Item 1.xls", "Corrigendum.pdf"])
    r = await upload(fclient, auth_headers(admin_user), t.id, ("tendernotice_1.PDF", pdf(1)), ("boq item 1.XLS ", b"boq"))
    ids = {f["filename"]: f["id"] for f in r.json()["attached"]}
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=auth_headers(admin_user))).json()
    assert listed["expected"] == [
        {"name": "Tendernotice_1.pdf", "received": True, "file_id": ids["tendernotice_1.PDF"]},
        {"name": "BOQ  Item 1.xls", "received": True, "file_id": ids["boq item 1.XLS"]},
        {"name": "Corrigendum.pdf", "received": False, "file_id": None},
    ]
    assert listed["unexpected"] == []


async def test_unexpected_files_listed(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, expected=["NIT.pdf"])
    r = await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf(1)), ("extra.pdf", pdf(2)))
    ids = {f["filename"]: f["id"] for f in r.json()["attached"]}
    await upload(fclient, auth_headers(admin_user), t.id, ("company letter.pdf", pdf(3)), kind="extra")
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=auth_headers(admin_user))).json()
    assert listed["unexpected"] == [ids["extra.pdf"]]  # "extra" kind files are never "unexpected"

    bare = await make_tender(session, company)
    await upload(fclient, auth_headers(admin_user), bare.id, ("NIT.pdf", pdf(1)))
    assert (await fclient.get(f"/tenders/{bare.id}/files", headers=auth_headers(admin_user))).json()["unexpected"] == []


async def test_status_moves_to_documents_received_and_clears_changed(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, status="shortlisted", documents_changed=True)
    await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))
    got = (await fclient.get(f"/tenders/{t.id}", headers=auth_headers(admin_user))).json()
    assert got["status"] == "documents_received"
    assert got["documents_changed"] is False

    analysed = await make_tender(session, company, status="analysed")
    await upload(fclient, auth_headers(admin_user), analysed.id, ("NIT.pdf", pdf()))
    assert (await fclient.get(f"/tenders/{analysed.id}", headers=auth_headers(admin_user))).json()["status"] == "analysed"


async def test_extra_kind_does_not_change_status(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company, documents_changed=True)
    r = await upload(fclient, auth_headers(admin_user), t.id, ("letter.pdf", pdf()), kind="extra")
    assert r.json()["attached"][0]["kind"] == "extra"
    got = (await fclient.get(f"/tenders/{t.id}", headers=auth_headers(admin_user))).json()
    assert got["status"] == "new"
    assert got["documents_changed"] is True


async def test_remove_hides_file_keeps_blob(fclient, session, company, admin_user, auth_headers, store):
    t = await make_tender(session, company)
    f = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    r = await fclient.delete(f"/tenders/{t.id}/files/{f['id']}", headers=auth_headers(admin_user))
    assert r.status_code == 204
    listed = (await fclient.get(f"/tenders/{t.id}/files", headers=auth_headers(admin_user))).json()
    assert listed["files"] == []
    row = await session.get(TenderFile, uuid.UUID(f["id"]))
    await session.refresh(row)
    assert row.removed_at is not None
    stored = await session.get(StoredFile, uuid.UUID(f["stored_file_id"]))
    assert await store.exists(blob_key(stored.sha256))
    assert (await fclient.get(f"/files/{f['stored_file_id']}/url", headers=auth_headers(admin_user))).status_code == 404
    again = await fclient.delete(f"/tenders/{t.id}/files/{f['id']}", headers=auth_headers(admin_user))
    assert again.status_code == 404
    assert (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.file_removed"))).scalars().one()


async def test_url_for_other_company_file_404(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    f = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    outsider = await other_company_user(session)
    r = await fclient.get(f"/files/{f['stored_file_id']}/url", headers=auth_headers(outsider))
    assert r.status_code == 404


async def test_url_returns_signed_url_with_expiry(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    f = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    r = await fclient.get(f"/files/{f['stored_file_id']}/url", headers=auth_headers(admin_user))
    assert r.status_code == 200
    assert r.json()["expires_in"] == 300
    assert r.json()["url"].startswith("file://")


async def test_upload_requires_login(fclient, session, company):
    t = await make_tender(session, company)
    r = await upload(fclient, {}, t.id, ("NIT.pdf", pdf()))
    assert r.status_code == 401


async def test_upload_to_other_company_tender_404(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    f = (await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))).json()["attached"][0]
    outsider = await other_company_user(session)
    h = auth_headers(outsider)
    assert (await upload(fclient, h, t.id, ("x.pdf", pdf(9)))).status_code == 404
    assert (await fclient.get(f"/tenders/{t.id}/files", headers=h)).status_code == 404
    assert (await fclient.delete(f"/tenders/{t.id}/files/{f['id']}", headers=h)).status_code == 404
    assert await session.scalar(select(func.count()).select_from(StoredFile)) == 1


async def test_storage_usage_endpoint(fclient, session, company, admin_user, auth_headers):
    t = await make_tender(session, company)
    await upload(fclient, auth_headers(admin_user), t.id, ("NIT.pdf", pdf()))
    r = await fclient.get("/storage/usage", headers=auth_headers(admin_user))
    assert r.status_code == 200
    assert r.json() == {
        "used_bytes": len(pdf()),
        "quota_bytes": get_settings().storage_quota_bytes,
        "percent": pytest.approx(len(pdf()) / get_settings().storage_quota_bytes * 100, abs=0.1),
        "level": "ok",
    }
