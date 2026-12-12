"""Annexures: upload, list, see, remove, re-run; the step engine that runs read → identify → match → fill → ready."""

import uuid

import pytest
from sqlalchemy import select

from app.annexures import jobs as annexure_jobs
from app.annexures import steps
from app.annexures.jobs import JOB_KIND_ANNEXURE, run_annexure
from app.jobs.runner import HANDLERS
from app.models import Annexure, ExtractedItem, Job
from tests.reading_fixtures import attach, make_pdf, make_tender

FORM = "ANNEXURE-C\nFORMAT OF BIDDER'S PARTICULARS\n1. Name of the Bidder : ____________\n"


async def upload(fclient, headers, name="annexure-c.pdf", data=None, **form):
    files = {"file": (name, data if data is not None else make_pdf(FORM), "application/pdf")}
    return await fclient.post("/annexures", headers=headers, files=files, data=form)


async def test_upload_creates_annexure_and_queues_job(fclient, admin_user, auth_headers, session):
    r = await upload(fclient, auth_headers(admin_user))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "annexure-c" and body["source"] == "upload" and body["tender_id"] is None
    assert [s["name"] for s in body["steps"]] == list(steps.STEPS)
    assert all(s["state"] == "waiting" for s in body["steps"])
    job = (await session.scalars(select(Job).where(Job.kind == JOB_KIND_ANNEXURE))).one()
    assert job.payload == {"annexure_id": body["id"]}
    assert JOB_KIND_ANNEXURE in HANDLERS
    listed = (await fclient.get("/annexures", headers=auth_headers(admin_user))).json()
    assert [a["id"] for a in listed] == [body["id"]]


async def test_upload_with_tender_and_rejects_zip(fclient, admin_user, auth_headers, session, company):
    h = auth_headers(admin_user)
    tender = await make_tender(session, company)
    await session.commit()
    r = await upload(fclient, h, tender_id=str(tender.id))
    assert r.status_code == 201 and r.json()["tender_id"] == str(tender.id)
    assert (await fclient.get(f"/annexures?tender_id={tender.id}", headers=h)).json()[0]["id"] == r.json()["id"]
    assert (await upload(fclient, h, name="all.zip", data=b"PK\x03\x04")).status_code == 415
    assert (await upload(fclient, h, tender_id=str(uuid.uuid4()))).status_code == 404


async def test_from_tender_item(fclient, admin_user, auth_headers, session, store, company):
    tender = await make_tender(session, company)
    tf = await attach(session, store, company, tender, "tender.pdf", make_pdf("Notice inviting tender", FORM))
    item = ExtractedItem(company_id=company.id, tender_id=tender.id, kind="annexure", text="Annexure-C: Bidder's particulars",
                         tender_file_id=tf.id, page=2, source="rule")
    other = ExtractedItem(company_id=company.id, tender_id=tender.id, kind="eligibility", text="Turnover", source="rule")
    session.add_all([item, other])
    await session.commit()
    h = auth_headers(admin_user)
    r = await fclient.post(f"/tenders/{tender.id}/annexures/from-item/{item.id}", headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source"] == "tender_reading" and body["title"] == "Annexure-C: Bidder's particulars"
    assert body["page_from"] == 2 and body["tender_file_id"] == str(tf.id)
    # The same item again gives the same annexure, not a second one
    again = await fclient.post(f"/tenders/{tender.id}/annexures/from-item/{item.id}", headers=h)
    assert again.status_code == 201 and again.json()["id"] == body["id"]
    assert (await fclient.post(f"/tenders/{tender.id}/annexures/from-item/{other.id}", headers=h)).status_code == 404


async def test_other_company_cannot_see_it(fclient, admin_user, outsider, auth_headers):
    body = (await upload(fclient, auth_headers(admin_user))).json()
    oh = auth_headers(outsider)
    assert (await fclient.get(f"/annexures/{body['id']}", headers=oh)).status_code == 404
    assert (await fclient.get("/annexures", headers=oh)).json() == []
    assert (await fclient.delete(f"/annexures/{body['id']}", headers=oh)).status_code == 404


async def test_remove(fclient, admin_user, auth_headers):
    h = auth_headers(admin_user)
    body = (await upload(fclient, h)).json()
    assert (await fclient.delete(f"/annexures/{body['id']}", headers=h)).status_code == 204
    assert (await fclient.get(f"/annexures/{body['id']}", headers=h)).status_code == 404
    assert (await fclient.get("/annexures", headers=h)).json() == []


async def test_rerun_resets_later_steps(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    body = (await upload(fclient, h)).json()
    a = await session.get(Annexure, uuid.UUID(body["id"]))
    for name in steps.STEPS:
        steps.start(a, name)
        steps.finish(a, name, "ok")
    await session.commit()
    r = await fclient.post(f"/annexures/{body['id']}/rerun", headers=h, json={"from_step": "identify"})
    assert r.status_code == 202, r.text
    states = {s["name"]: s["state"] for s in r.json()["steps"]}
    assert states == {"read": "done", "identify": "waiting", "match": "waiting", "fill": "waiting", "ready": "waiting"}
    jobs = (await session.scalars(select(Job).where(Job.kind == JOB_KIND_ANNEXURE))).all()
    assert len(jobs) == 2
    assert (await fclient.post(f"/annexures/{body['id']}/rerun", headers=h, json={"from_step": "nope"})).status_code == 422


def test_step_helpers():
    a = Annexure(title="x", source="upload", steps={})
    steps.reset_from(a, "read")
    assert steps.next_step(a) == "read"
    steps.start(a, "read")
    assert a.steps["read"]["state"] == "running" and a.steps["read"]["started_at"]
    steps.finish(a, "read", "Read 2 pages.")
    assert a.steps["read"] == {**a.steps["read"], "state": "done", "message": "Read 2 pages."}
    assert steps.next_step(a) == "identify"
    steps.needs_attention(a, "identify", "No items found.")
    assert a.steps["identify"]["state"] == "attention" and steps.next_step(a) is None


async def test_step_engine_runs_in_order_and_stops_on_failure(fclient, admin_user, auth_headers, session, store, monkeypatch):
    body = (await upload(fclient, auth_headers(admin_user))).json()
    calls: list[str] = []

    async def ok(session, store, a):
        calls.append("read")
        return "Read 1 page."

    async def boom(session, store, a):
        calls.append("identify")
        raise RuntimeError("Claude said no")

    after: list[str] = []

    async def hook(session, a):
        after.append(next((n for n in steps.STEPS if a.steps[n]["state"] in ("done", "failed")), ""))

    monkeypatch.setattr(annexure_jobs, "STEP_RUNNERS", {"read": ok, "identify": boom})
    monkeypatch.setattr(annexure_jobs, "AFTER_STEP", [hook])
    await run_annexure(session, store, uuid.UUID(body["id"]))
    a = await session.get(Annexure, uuid.UUID(body["id"]), populate_existing=True)
    assert calls == ["read", "identify"]
    assert a.steps["read"]["state"] == "done" and a.steps["read"]["message"] == "Read 1 page."
    assert a.steps["identify"]["state"] == "failed" and "Claude said no" in a.steps["identify"]["message"]
    assert a.steps["match"]["state"] == "waiting"
    assert len(after) == 2  # the checker hook ran after each step


async def test_missing_runner_is_a_failure_not_a_skip(fclient, admin_user, auth_headers, session, store, monkeypatch):
    body = (await upload(fclient, auth_headers(admin_user))).json()

    async def ok(session, store, a):
        return "done"

    monkeypatch.setattr(annexure_jobs, "STEP_RUNNERS", {"read": ok})
    monkeypatch.setattr(annexure_jobs, "AFTER_STEP", [])
    await run_annexure(session, store, uuid.UUID(body["id"]))
    a = await session.get(Annexure, uuid.UUID(body["id"]), populate_existing=True)
    assert a.steps["identify"]["state"] == "failed"


@pytest.mark.parametrize("name", ["annexure.txt"])
async def test_text_files_are_accepted(fclient, admin_user, auth_headers, name):
    r = await upload(fclient, auth_headers(admin_user), name=name, data=FORM.encode())
    assert r.status_code == 201, r.text
