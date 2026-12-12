"""The checker: after every step (and from a cron route) it says what isn't progressing correctly."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.annexures import steps
from app.annexures.checker import check
from app.annexures.jobs import AFTER_STEP, load_step_modules
from app.drafting.fill import BLANK
from app.models import Annexure, Job

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def annexure(done_until: str | None = "ready", items=None, **kw) -> Annexure:
    a = Annexure(title="Annexure-C", source="upload", steps={}, items=items or [], **{"orphaned_edits": [], "reading_mode": "ai", **kw})
    steps.reset_from(a, "read")
    if done_until:
        for name in steps.STEPS[: steps.STEPS.index(done_until) + 1]:
            steps.start(a, name)
            steps.finish(a, name, "ok")
    return a


def field(label, state="matched", value="x", source=None, key=None):
    return {"id": uuid.uuid4().hex[:12], "kind": "field", "label": label, "quote": f"{label} : ____", "page": 1, "state": state,
            "value": value if state == "matched" else None, "source": source if source is not None else ({"type": "profile"} if state == "matched" else None),
            "key": key}


def codes(problems) -> set[str]:
    return {p["code"] for p in problems}


def test_finished_annexure_is_never_stalled():
    a = annexure(items=[field("Name of the Bidder", value="Demo Ltd")])
    assert check(a, {"body": "Name of the Bidder: Demo Ltd", "missing": []}, NOW + timedelta(days=30)) == []


def test_stalled_step():
    a = annexure(done_until="read")
    steps.start(a, "identify")
    a.steps["identify"]["started_at"] = (NOW - timedelta(minutes=10)).isoformat()
    problem = next(p for p in check(a, {}, NOW) if p["code"] == "stalled")
    assert problem["step"] == "identify" and problem["severity"] == "error" and problem["action"]


def test_not_started():
    a = annexure(done_until="read", updated_at=NOW - timedelta(minutes=30))
    a.steps["read"]["finished_at"] = (NOW - timedelta(minutes=30)).isoformat()
    assert "not_started" in codes(check(a, {}, NOW))
    a.steps["read"]["finished_at"] = (NOW - timedelta(minutes=1)).isoformat()
    assert "not_started" not in codes(check(a, {}, NOW))


def test_failed_step_carries_its_message():
    a = annexure(done_until="read")
    steps.fail(a, "identify", "Identify failed: timeout")
    problem = next(p for p in check(a, {}, NOW) if p["code"] == "failed")
    assert "timeout" in problem["message"] and problem["step"] == "identify"


def test_render_failed():
    a = annexure(done_until="fill")
    steps.fail(a, "ready", "Ready failed: bad image")
    assert "render_failed" in codes(check(a, {}, NOW))


def test_no_text_and_no_items():
    a = annexure(done_until=None)
    steps.needs_attention(a, "read", "No text could be read from this file.")
    assert "no_text" in codes(check(a, {}, NOW))
    b = annexure(done_until="read")
    steps.needs_attention(b, "identify", "No fields, tables or declarations were found in this annexure.")
    assert "no_items" in codes(check(b, {}, NOW))


def test_ungrounded_items_and_basic_reading():
    a = annexure(done_until="identify", reading_mode="basic")
    a.steps["identify"]["dropped"] = 2
    found = {p["code"]: p for p in check(a, {}, NOW)}
    assert found["ungrounded_items"]["severity"] == "warning" and "2" in found["ungrounded_items"]["message"]
    assert found["basic_reading"]["severity"] == "warning"


def test_nothing_matched_and_profile_gaps():
    items = [field("CIN", state="needs_input", key="company.cin"), field("Engineers on payroll", state="needs_input")]
    found = {p["code"]: p for p in check(annexure(done_until="match", items=items), {}, NOW)}
    assert found["nothing_matched"]["severity"] == "error"
    assert "CIN" in found["profile_gaps"]["message"] and "Engineers" not in found["profile_gaps"]["message"]
    assert "Company page" in found["profile_gaps"]["action"]


def test_attachments_missing_or_expired():
    items = [
        {"id": "a1", "kind": "attachment", "label": "ISO", "quote": "q", "page": 1, "state": "needs_input", "doc_type": "ISO certificate",
         "library_document_id": None, "expired": False},
        {"id": "a2", "kind": "attachment", "label": "GST", "quote": "q", "page": 1, "state": "needs_input", "doc_type": "GST certificate",
         "library_document_id": str(uuid.uuid4()), "expired": True},
    ]
    found = {p["code"]: p for p in check(annexure(done_until="match", items=items), {}, NOW)}
    assert "ISO certificate" in found["attachment_missing"]["message"]
    assert "GST certificate" in found["attachment_expired"]["message"]


def test_experience_incomplete():
    table = {"id": "t1", "kind": "table", "label": "Similar works", "quote": "q", "page": 1, "state": "matched", "columns": ["a"],
             "rows": [["x"]], "asks_for": "experience", "incomplete_entry_ids": ["w4", "w5"]}
    problem = next(p for p in check(annexure(done_until="match", items=[table]), {}, NOW) if p["code"] == "experience_incomplete")
    assert "2 past works" in problem["message"]


def test_item_lost_and_untraceable_value_and_blanks():
    name = field("Name of the Bidder", value="Demo Ltd")
    cin = field("CIN", state="needs_input", key="company.cin")
    sneaky = {**field("PAN", value="ABCDE1234F"), "source": None}
    a = annexure(items=[name, cin, sneaky])
    found = {p["code"]: p for p in check(a, {"body": f"CIN: {BLANK}", "missing": ["CIN"]}, NOW)}
    assert "Name of the Bidder" in found["item_lost"]["message"] and found["item_lost"]["severity"] == "error"
    assert "PAN" in found["untraceable_value"]["message"]
    assert found["blanks_left"]["severity"] == "warning" and "1 blank" in found["blanks_left"]["message"]


def test_orphaned_edits():
    a = annexure(orphaned_edits=[{"label": "GST No.", "kind": "field", "value": "x", "quote": "q"}])
    assert "orphaned_edits" in codes(check(a, {"body": "", "missing": []}, NOW))


def test_checker_runs_after_every_step():
    load_step_modules()
    from app.annexures import checker

    assert checker.check_and_store in AFTER_STEP


async def test_cron_requeues_stalled_once(client, session, company, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "cron_token", "t" * 32)
    a = annexure(done_until="read", company_id=company.id)
    steps.start(a, "identify")
    a.steps["identify"]["started_at"] = (datetime.now(UTC) - timedelta(minutes=30)).isoformat()
    session.add(a)
    await session.commit()
    h = {"X-Cron-Token": "t" * 32}
    first = await client.post("/jobs/annexure-checks", headers=h)
    assert first.status_code == 200, first.text
    assert first.json() == {"checked": 1, "requeued": 1}
    await session.refresh(a)
    steps.start(a, "identify")  # the worker picks it up again and stalls again
    a.steps = {**a.steps, "identify": {**a.steps["identify"], "started_at": (datetime.now(UTC) - timedelta(minutes=30)).isoformat()}}
    await session.commit()
    second = await client.post("/jobs/annexure-checks", headers=h)
    assert second.json()["requeued"] == 0  # once only; the checker shows it as stalled instead
    jobs = (await session.scalars(select(Job).where(Job.kind == "annexure_process"))).all()
    assert len(jobs) == 1
    await session.refresh(a)
    assert any(p["code"] == "stalled" for p in a.checks)
    assert (await client.post("/jobs/annexure-checks")).status_code in (401, 403)


async def test_job_runner_checks_annexures_every_ten_minutes_when_idle(session, company):
    from tests.test_jobs import _Borrowed
    from app.jobs.runner import ANNEXURE_CHECK_SECONDS, JobRunner

    a = annexure(done_until="read", company_id=company.id)
    steps.start(a, "identify")
    a.steps["identify"]["started_at"] = (datetime.now(UTC) - timedelta(minutes=30)).isoformat()
    session.add(a)
    await session.commit()

    class SessionFactory:
        def __call__(self):
            return _Borrowed(session)

    runner = JobRunner(SessionFactory())
    assert await runner.check_annexures_if_due(now=1000.0) == {"checked": 1, "requeued": 1}
    assert await runner.check_annexures_if_due(now=1000.0 + ANNEXURE_CHECK_SECONDS - 1) is None  # not yet
    assert (await runner.check_annexures_if_due(now=1000.0 + ANNEXURE_CHECK_SECONDS))["requeued"] == 0  # once only
    assert ANNEXURE_CHECK_SECONDS == 600
