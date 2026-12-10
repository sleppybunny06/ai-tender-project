import asyncio
import json
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from sqlalchemy import select

from app.models import CrawlRun
from app.tenders.schemas import TenderIn
from app.tenders.service import upsert_tenders
from sources import runner_cli
from sources.base import FetchResult, SourceError, TenderRecord

API = "https://api.example.test"
IST = ZoneInfo("Asia/Kolkata")


class FakeFetcher:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    async def fetch(self, watch, known):
        self.calls.append((watch, known))
        if self.error:
            raise self.error
        return self.result


def _records(n, portal="cppp"):
    return [TenderRecord(portal=portal, portal_ref=f"2026_X_{i}", title=f"T{i}", value_inr=Decimal("1")) for i in range(n)]


def _mock_api(router, known=None):
    router.get(f"{API}/ingest/watchlist").respond(
        200, json={"keywords": ["laptop"], "gem_categories": [], "nic_orgs": {"cppp": ["AIIMS New Delhi"]}, "added_later": 1}
    )
    router.get(f"{API}/ingest/known-refs").respond(200, json=known or {})
    return router.post(f"{API}/ingest/tenders").respond(200, json={"created": 1, "updated": 0})


async def test_runner_posts_batches_of_100(monkeypatch):
    fetcher = FakeFetcher(FetchResult(records=_records(250), warnings=["w"]))
    monkeypatch.setattr(runner_cli, "make_fetcher", lambda source, client, delay: fetcher)
    with respx.mock(assert_all_called=False) as router:
        ingest = _mock_api(router, known={"2026_X_1": "2026-12-01T11:00:00+05:30"})
        code = await runner_cli.run(API, "tok", ["cppp"], delay=0)
    assert code == 0
    assert ingest.call_count == 3
    bodies = [json.loads(c.request.content) for c in ingest.calls]
    assert [len(b["records"]) for b in bodies] == [100, 100, 50]
    assert all(b["source"] == "cppp" for b in bodies)
    assert bodies[0]["warnings"] == ["w"] and bodies[1]["warnings"] == []
    assert all(c.request.headers["X-Runner-Token"] == "tok" for c in ingest.calls)
    watch, known = fetcher.calls[0]
    assert watch.nic_orgs == {"cppp": ["AIIMS New Delhi"]}
    # A field this runner doesn't know ("added_later") is ignored rather than crashing an older runner.
    assert known == {"2026_X_1": datetime(2026, 12, 1, 11, 0, tzinfo=IST)}


async def test_runner_exit_code_on_failure_and_reports_error(monkeypatch):
    monkeypatch.setattr(
        runner_cli, "make_fetcher", lambda source, client, delay: FakeFetcher(error=SourceError("cppp: request failed"))
    )
    with respx.mock(assert_all_called=False) as router:
        ingest = _mock_api(router)
        code = await runner_cli.run(API, "tok", ["cppp"], delay=0)
    assert code == 1
    body = json.loads(ingest.calls[0].request.content)
    assert body["records"] == [] and body["error"] == "cppp: request failed"


async def test_runner_empty_result_still_reports(monkeypatch):
    monkeypatch.setattr(runner_cli, "make_fetcher", lambda source, client, delay: FakeFetcher(FetchResult()))
    with respx.mock(assert_all_called=False) as router:
        ingest = _mock_api(router)
        code = await runner_cli.run(API, "tok", ["cppp"], delay=0)
    assert code == 0
    assert ingest.call_count == 1


class StuckFetcher:
    async def fetch(self, watch, known):
        await asyncio.sleep(3600)


async def test_a_stuck_portal_is_stopped_and_the_next_one_still_runs(monkeypatch, capsys):
    fetchers = {"cppp": StuckFetcher(), "jharkhand": FakeFetcher(FetchResult(records=_records(2, "jharkhand")))}
    monkeypatch.setattr(runner_cli, "make_fetcher", lambda source, client, delay: fetchers[source])
    with respx.mock(assert_all_called=False) as router:
        ingest = _mock_api(router)
        code = await runner_cli.run(API, "tok", ["cppp", "jharkhand"], delay=0, source_time_limit=0.05)
    assert code == 1
    stuck, done = (json.loads(c.request.content) for c in ingest.calls)
    assert stuck["source"] == "cppp" and stuck["records"] == []
    assert stuck["error"] == "cppp: stopped after 0.05 seconds without finishing; the next crawl will try again"
    assert done["source"] == "jharkhand" and len(done["records"]) == 2
    # Each portal says when it starts, so a log that stops shows which portal it stopped in.
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "cppp: started"
    assert lines[1].startswith("cppp: FAILED: cppp: stopped after")
    assert lines[2] == "jharkhand: started"


def test_time_limits_are_described_in_minutes():
    assert runner_cli._duration(45 * 60) == "45 minutes"
    assert runner_cli._duration(90) == "2 minutes"
    assert runner_cli._duration(0.05) == "0.05 seconds"


def test_main_arms_a_watchdog_for_the_whole_run(monkeypatch):
    armed = []
    monkeypatch.setattr(runner_cli.faulthandler, "dump_traceback_later", lambda seconds, **kw: armed.append((seconds, kw)))
    monkeypatch.setattr(runner_cli.asyncio, "set_event_loop_policy", lambda policy: None)

    async def fake_run(api, token, sources, delay):
        return 0

    monkeypatch.setattr(runner_cli, "run", fake_run)
    assert runner_cli.main(["--api", API, "--token", "t", "--sources", "gem"]) == 0
    # Fires before the scheduled task's 3-hour limit kills the process, so the stack dump reaches the log.
    assert armed == [(runner_cli.RUN_TIME_LIMIT, {"exit": True})]
    assert runner_cli.RUN_TIME_LIMIT < 3 * 3600
    assert runner_cli.SOURCE_TIME_LIMIT * len(runner_cli.SOURCES) < runner_cli.RUN_TIME_LIMIT


def test_main_requires_token(monkeypatch):
    monkeypatch.delenv("RUNNER_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        runner_cli.main(["--api", API, "--sources", "cppp"])


# --- server side ---------------------------------------------------------------------------


async def test_known_refs_endpoint_requires_token(client):
    assert (await client.get("/ingest/known-refs?portal=cppp")).status_code == 401


async def test_known_refs_returns_closing_dates(client, session, company):
    closing = datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    await upsert_tenders(session, company.id, [TenderIn(portal="cppp", portal_ref="R1", title="t", closing_at=closing)])
    await upsert_tenders(session, company.id, [TenderIn(portal="gem", portal_ref="G1", title="g")])
    resp = await client.get("/ingest/known-refs?portal=cppp", headers={"X-Runner-Token": "test-runner-token"})
    assert resp.status_code == 200
    body = resp.json()
    assert list(body) == ["R1"]
    assert datetime.fromisoformat(body["R1"]) == closing


async def test_ingest_watchlist_endpoint(client, member_user, auth_headers):
    await client.post("/watchlist", headers=auth_headers(member_user), json={"kind": "keyword", "value": "laptop"})
    assert (await client.get("/ingest/watchlist")).status_code == 401
    resp = await client.get("/ingest/watchlist", headers={"X-Runner-Token": "test-runner-token"})
    assert resp.json() == {"keywords": ["laptop"], "gem_categories": [], "nic_orgs": {}, "nic_known_orgs": {}, "recheck": {}}


async def test_ingest_error_records_failed_run(client, session):
    body = {"source": "jharkhand", "records": [], "error": "jharkhand: captcha"}
    resp = await client.post("/ingest/tenders", json=body, headers={"X-Runner-Token": "test-runner-token"})
    assert resp.status_code == 200
    run = (await session.execute(select(CrawlRun))).scalars().one()
    assert (run.status, run.mode, run.error) == ("failed", "runner", "jharkhand: captcha")
