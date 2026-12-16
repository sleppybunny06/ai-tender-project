"""The local runner fetches GeM documents for shortlisted tenders and attaches them through these routes."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import ActivityLog, Tender, TenderFile

RUNNER = {"X-Runner-Token": "test-runner-token"}


def pdf(n: int = 0) -> bytes:
    return f"%PDF-1.7 {n}\n".encode() + b"x" * 100


async def gem_tender(session, company, *, status="shortlisted", url="https://bidplus.gem.gov.in/showbidDocument/1",
                     closing_in_days: float | None = 5, portal="gem") -> Tender:
    t = Tender(
        company_id=company.id, portal=portal, portal_ref=f"GEM/2026/B/{uuid.uuid4().int % 10**7}", title="Laptops",
        raw={}, status=status, portal_url=url,
        closing_at=None if closing_in_days is None else datetime.now(UTC) + timedelta(days=closing_in_days),
    )
    session.add(t)
    await session.flush()
    return t


async def wanted(c) -> list[dict]:
    resp = await c.get("/ingest/wanted-documents", headers=RUNNER)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def send(c, tender_id, *files: tuple[str, bytes]):
    return await c.post(
        f"/ingest/tenders/{tender_id}/documents",
        headers=RUNNER,
        files=[("files", (name, content, "application/pdf")) for name, content in files],
    )


async def test_wanted_documents_needs_runner_token(fclient):
    assert (await fclient.get("/ingest/wanted-documents")).status_code == 401
    assert (await fclient.post(f"/ingest/tenders/{uuid.uuid4()}/documents", files=[("files", ("a.pdf", pdf()))])).status_code == 401


async def test_wanted_lists_only_shortlisted_open_gem_tenders_without_a_document(fclient, session, company):
    want = await gem_tender(session, company)
    no_deadline = await gem_tender(session, company, closing_in_days=None)
    await gem_tender(session, company, status="new")  # not shortlisted
    await gem_tender(session, company, closing_in_days=-1)  # closed
    await gem_tender(session, company, url=None)  # nothing to download
    await gem_tender(session, company, portal="cppp")  # behind a captcha
    has_doc = await gem_tender(session, company)
    await session.commit()
    assert (await send(fclient, has_doc.id, ("bid.pdf", pdf(1)))).status_code == 200
    has_doc.status = "shortlisted"  # e.g. someone moved it back; it still has its document
    await session.commit()

    rows = await wanted(fclient)
    assert {r["tender_id"] for r in rows} == {str(want.id), str(no_deadline.id)}
    row = next(r for r in rows if r["tender_id"] == str(want.id))
    assert row == {"tender_id": str(want.id), "portal_ref": want.portal_ref, "url": want.portal_url}


async def test_wanted_lists_a_tender_again_after_its_document_is_removed(fclient, session, company, admin_user, auth_headers):
    t = await gem_tender(session, company)
    await session.commit()
    attached = (await send(fclient, t.id, ("bid.pdf", pdf()))).json()["attached"][0]
    r = await fclient.delete(f"/tenders/{t.id}/files/{attached['id']}", headers=auth_headers(admin_user))
    assert r.status_code == 204
    t.status = "shortlisted"
    await session.commit()
    assert [r["tender_id"] for r in await wanted(fclient)] == [str(t.id)]


async def test_runner_document_is_attached_moves_status_and_is_logged(fclient, session, company):
    t = await gem_tender(session, company)
    await session.commit()
    resp = await send(fclient, t.id, ("GeM-GEM-2026-B-1.pdf", pdf()))
    assert resp.status_code == 200, resp.text
    (f,) = resp.json()["attached"]
    assert f["filename"] == "GeM-GEM-2026-B-1.pdf" and f["kind"] == "tender_document"
    assert f["uploaded_by_name"] is None

    await session.refresh(t)
    assert t.status == "documents_received"
    row = (await session.execute(select(TenderFile).where(TenderFile.tender_id == t.id))).scalars().one()
    assert row.uploaded_by is None
    log = (await session.execute(select(ActivityLog).where(ActivityLog.action == "tender.files_uploaded"))).scalars().one()
    assert log.user_id is None and log.details["via"] == "runner"
    assert await wanted(fclient) == []


async def test_runner_document_for_unknown_tender_is_404(fclient):
    assert (await send(fclient, uuid.uuid4(), ("a.pdf", pdf()))).status_code == 404


async def test_runner_document_rejects_a_non_pdf(fclient, session, company):
    t = await gem_tender(session, company)
    await session.commit()
    body = (await send(fclient, t.id, ("setup.exe", b"MZ"))).json()
    assert body["attached"] == [] and body["rejected"][0]["status"] == 415
