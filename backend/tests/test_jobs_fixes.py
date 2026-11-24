"""Review fixes: no duplicate queued crawls; no open DB transaction while the portal is fetched."""

from sqlalchemy import select

from app.jobs import crawl as crawl_module
from app.jobs.crawl import JOB_KIND_CRAWL, run_crawl
from app.models import Job
from sources.base import FetchResult


async def test_run_now_skips_sources_already_queued_or_running(client, session, company, member_user, auth_headers):
    h = auth_headers(member_user)
    first = await client.post("/crawl-runs", headers=h)
    assert len(first.json()["job_ids"]) == 3
    again = await client.post("/crawl-runs", headers=h)
    assert again.status_code == 202
    assert again.json()["job_ids"] == []
    assert sorted(again.json()["skipped"]) == ["cppp", "gem", "jharkhand"]
    jobs = (await session.execute(select(Job).where(Job.kind == JOB_KIND_CRAWL))).scalars().all()
    assert len(jobs) == 3


async def test_cron_also_skips_duplicates_but_queues_after_done(client, session):
    h = {"X-Cron-Token": "test-cron-token"}
    await client.post("/jobs/crawl", headers=h, json={"sources": ["gem"]})
    job = (await session.execute(select(Job).where(Job.kind == JOB_KIND_CRAWL))).scalars().one()
    assert (await client.post("/jobs/crawl", headers=h, json={"sources": ["gem"]})).json()["job_ids"] == []
    job.status = "done"
    await session.flush()
    assert len((await client.post("/jobs/crawl", headers=h, json={"sources": ["gem"]})).json()["job_ids"]) == 1


async def test_no_transaction_open_during_portal_fetch(session, company, monkeypatch):
    seen = {}

    class Fetcher:
        async def fetch(self, watch, known):
            seen["in_transaction"] = session.in_transaction()
            return FetchResult()

    monkeypatch.setattr(crawl_module, "make_fetcher", lambda source, client, delay: Fetcher())
    run = await run_crawl(session, company.id, "gem")
    assert run.status == "succeeded"
    assert seen["in_transaction"] is False
