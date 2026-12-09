from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.jobs import crawl as crawl_module
from app.jobs.crawl import JOB_KIND_CRAWL, run_crawl
from app.jobs.queue import claim_next, enqueue, fail, finish
from app.jobs.runner import JobRunner
from app.models import CrawlRun, Job, Tender
from app.tenders.schemas import TenderIn
from app.tenders.service import upsert_tenders
from sources.base import CaptchaError, FetchResult, TenderRecord


def _now():
    return datetime.now(UTC)


class FakeFetcher:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.seen_known = None

    async def fetch(self, watch, known):
        self.seen_known = known
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def fake_fetcher(monkeypatch):
    holder = {}

    def install(fetcher):
        holder["f"] = fetcher
        monkeypatch.setattr(crawl_module, "make_fetcher", lambda source, client, delay: fetcher)
        return fetcher

    return install


def _records(*refs, portal="jharkhand"):
    return [TenderRecord(portal=portal, portal_ref=r, title=f"T {r}", value_inr=Decimal("100")) for r in refs]


# --- queue -------------------------------------------------------------------------------------


async def test_claim_next_skips_future_jobs(session):
    await enqueue(session, "x", {}, run_after=_now() + timedelta(hours=1))
    assert await claim_next(session) is None
    due = await enqueue(session, "x", {"n": 1})
    job = await claim_next(session)
    assert job.id == due.id
    assert job.status == "running"
    assert job.attempts == 1
    assert job.locked_at is not None
    assert await claim_next(session) is None


async def test_stale_running_job_is_reclaimed(session):
    job = Job(kind="x", payload={}, status="running", attempts=1, run_after=_now(), locked_at=_now() - timedelta(minutes=20))
    session.add(job)
    await session.flush()
    claimed = await claim_next(session)
    assert claimed is not None and claimed.id == job.id
    assert claimed.attempts == 2


async def test_recent_running_job_is_not_reclaimed(session):
    session.add(Job(kind="x", payload={}, status="running", attempts=1, run_after=_now(), locked_at=_now() - timedelta(minutes=2)))
    await session.flush()
    assert await claim_next(session) is None


async def test_finish_marks_done(session):
    await enqueue(session, "x", {})
    job = await claim_next(session)
    await finish(session, job)
    assert job.status == "done" and job.locked_at is None


async def test_fail_backs_off_then_marks_failed(session):
    await enqueue(session, "x", {})
    job = await claim_next(session)
    await fail(session, job, "boom")
    assert job.status == "queued"
    assert job.error == "boom"
    assert job.run_after > _now() + timedelta(seconds=90)  # 2^1 minutes
    job.run_after = _now()
    await session.flush()
    for _ in range(get_settings().job_max_attempts - 1):
        job = await claim_next(session)
        await fail(session, job, "boom")
        job.run_after = _now()
        await session.flush()
    assert job.status == "failed"


# --- crawl -------------------------------------------------------------------------------------


async def test_run_crawl_success_records_counts(session, company, fake_fetcher):
    fake_fetcher(FakeFetcher(FetchResult(records=_records("A", "B"), warnings=["w1"])))
    run = await run_crawl(session, company.id, "jharkhand")
    assert (run.status, run.mode, run.found, run.created, run.updated) == ("succeeded", "hosted", 2, 2, 0)
    assert run.warnings == ["w1"]
    assert run.finished_at is not None
    refs = (await session.execute(select(Tender.portal_ref).where(Tender.portal == "jharkhand"))).scalars().all()
    assert sorted(refs) == ["A", "B"]


async def test_run_crawl_passes_known_closing_dates(session, company, fake_fetcher):
    closing = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
    await upsert_tenders(session, company.id, [TenderIn(portal="jharkhand", portal_ref="K", title="k", closing_at=closing)])
    fetcher = fake_fetcher(FakeFetcher(FetchResult()))
    await run_crawl(session, company.id, "jharkhand")
    assert fetcher.seen_known == {"K": closing}


async def test_rerun_creates_no_duplicates(session, company, fake_fetcher):
    fake_fetcher(FakeFetcher(FetchResult(records=_records("A", "B"))))
    await run_crawl(session, company.id, "jharkhand")
    second = await run_crawl(session, company.id, "jharkhand")
    assert (second.created, second.updated) == (0, 2)
    count = len((await session.execute(select(Tender).where(Tender.portal == "jharkhand"))).scalars().all())
    assert count == 2


async def test_captcha_marks_run_failed_and_leaves_tenders(session, company, fake_fetcher):
    await upsert_tenders(session, company.id, [TenderIn(portal="cppp", portal_ref="X", title="original", value_inr=Decimal("5"))])
    fake_fetcher(FakeFetcher(error=CaptchaError("cppp: the portal showed a captcha instead of the organisation list")))
    run = await run_crawl(session, company.id, "cppp")
    assert run.status == "failed"
    assert "captcha" in run.error
    t = (await session.execute(select(Tender).where(Tender.portal_ref == "X"))).scalar_one()
    assert t.title == "original" and t.value_inr == Decimal("5")


async def test_unexpected_error_marks_run_failed(session, company, fake_fetcher):
    fake_fetcher(FakeFetcher(error=RuntimeError("parser exploded")))
    run = await run_crawl(session, company.id, "gem")
    assert run.status == "failed"
    assert "RuntimeError" in run.error


async def test_runner_mode_source_skipped(session, company, fake_fetcher, monkeypatch):
    fetcher = fake_fetcher(FakeFetcher(FetchResult(records=_records("A"))))
    monkeypatch.setattr(get_settings(), "crawl_mode_jharkhand", "runner")
    run = await run_crawl(session, company.id, "jharkhand")
    assert run.status == "skipped"
    assert "local runner" in run.error
    assert fetcher.seen_known is None


# --- runner ------------------------------------------------------------------------------------


async def test_runner_processes_a_crawl_job(session, company, fake_fetcher):
    fake_fetcher(FakeFetcher(FetchResult(records=_records("R1"))))
    job = await enqueue(session, JOB_KIND_CRAWL, {"source": "jharkhand", "company_id": str(company.id)})

    class SessionFactory:
        def __call__(self):
            return _Borrowed(session)

    processed = await JobRunner(SessionFactory()).run_once()
    assert processed is True
    await session.refresh(job)
    assert job.status == "done"
    runs = (await session.execute(select(CrawlRun))).scalars().all()
    assert len(runs) == 1 and runs[0].created == 1


async def test_runner_marks_unknown_job_kind_failed_attempt(session):
    job = await enqueue(session, "nope", {})

    class SessionFactory:
        def __call__(self):
            return _Borrowed(session)

    assert await JobRunner(SessionFactory()).run_once() is True
    await session.refresh(job)
    assert job.status == "queued" and "unknown job kind" in job.error


class _Borrowed:
    """Async context manager handing out the test session without closing it."""

    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


# --- routes ------------------------------------------------------------------------------------


async def test_cron_endpoint_requires_token(client):
    assert (await client.post("/jobs/crawl")).status_code == 401
    assert (await client.post("/jobs/crawl", headers={"X-Cron-Token": "wrong"})).status_code == 401


async def test_cron_enqueues_three_jobs(client, session, company):
    resp = await client.post("/jobs/crawl", headers={"X-Cron-Token": "test-cron-token"})
    assert resp.status_code == 202
    assert len(resp.json()["job_ids"]) == 3
    jobs = (await session.execute(select(Job).where(Job.kind == JOB_KIND_CRAWL))).scalars().all()
    assert sorted(j.payload["source"] for j in jobs) == ["cppp", "gem", "jharkhand"]
    assert all(j.payload["company_id"] == str(company.id) for j in jobs)


async def test_cron_accepts_subset_and_rejects_unknown(client):
    h = {"X-Cron-Token": "test-cron-token"}
    resp = await client.post("/jobs/crawl", headers=h, json={"sources": ["gem"]})
    assert resp.status_code == 202 and len(resp.json()["job_ids"]) == 1
    assert (await client.post("/jobs/crawl", headers=h, json={"sources": ["tender247"]})).status_code == 422


async def test_run_now_requires_login_and_enqueues(client, member_user, auth_headers):
    assert (await client.post("/crawl-runs")).status_code == 401
    resp = await client.post("/crawl-runs", headers=auth_headers(member_user), json={"sources": ["cppp"]})
    assert resp.status_code == 202 and len(resp.json()["job_ids"]) == 1


async def test_list_crawl_runs_newest_first(client, session, company, member_user, auth_headers):
    session.add(CrawlRun(company_id=company.id, source="gem", mode="hosted", status="succeeded", started_at=_now() - timedelta(hours=2)))
    session.add(CrawlRun(company_id=company.id, source="cppp", mode="hosted", status="failed", error="x", started_at=_now()))
    await session.flush()
    resp = await client.get("/crawl-runs?limit=10", headers=auth_headers(member_user))
    assert resp.status_code == 200
    assert [r["source"] for r in resp.json()] == ["cppp", "gem"]
