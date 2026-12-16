"""The Docker runner: GeM document fetching and the crawl schedule (sources/documents.py, sources/schedule.py)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import respx

from sources import documents, schedule

API = "https://api.example.test"
IST = ZoneInfo("Asia/Kolkata")
DOC = "https://bidplus.gem.gov.in/showbidDocument/111"
PDF = b"%PDF-1.4 bid document"


def _wanted(router, rows):
    router.get(f"{API}/ingest/wanted-documents").respond(200, json=rows)


async def test_documents_downloads_each_wanted_pdf_and_sends_it():
    with respx.mock(assert_all_called=False) as router:
        _wanted(router, [{"tender_id": "t1", "portal_ref": "GEM/2026/B/111", "url": DOC}])
        router.get(DOC).respond(200, content=PDF, headers={"content-type": "application/pdf"})
        sent = router.post(f"{API}/ingest/tenders/t1/documents").respond(200, json={"attached": [{"id": "f"}], "rejected": []})
        attached, failed = await documents.run(API, "tok", delay=0)
    assert (attached, failed) == (1, 0)
    request = sent.calls[0].request
    assert request.headers["X-Runner-Token"] == "tok"
    assert b'filename="GeM-GEM-2026-B-111.pdf"' in request.content and PDF in request.content


async def test_documents_skips_a_page_that_is_not_a_pdf_and_carries_on():
    other = "https://bidplus.gem.gov.in/showbidDocument/222"
    with respx.mock(assert_all_called=False) as router:
        _wanted(router, [
            {"tender_id": "t1", "portal_ref": "A/1", "url": DOC},
            {"tender_id": "t2", "portal_ref": "B/2", "url": other},
        ])
        router.get(DOC).respond(200, text="<html>captcha</html>", headers={"content-type": "text/html"})
        router.get(other).respond(200, content=PDF)
        first = router.post(f"{API}/ingest/tenders/t1/documents")
        second = router.post(f"{API}/ingest/tenders/t2/documents").respond(200, json={"attached": [{"id": "f"}], "rejected": []})
        attached, failed = await documents.run(API, "tok", delay=0)
    assert (attached, failed) == (1, 1)
    assert not first.called and second.called


async def test_documents_counts_a_download_error_or_a_rejected_upload_as_failed():
    other = "https://bidplus.gem.gov.in/showbidDocument/222"
    with respx.mock(assert_all_called=False) as router:
        _wanted(router, [
            {"tender_id": "t1", "portal_ref": "A/1", "url": DOC},
            {"tender_id": "t2", "portal_ref": "B/2", "url": other},
        ])
        router.get(DOC).mock(side_effect=httpx.ConnectError("refused"))
        router.get(other).respond(200, content=PDF)
        router.post(f"{API}/ingest/tenders/t2/documents").respond(
            200, json={"attached": [], "rejected": [{"filename": "x", "status": 413, "message": "too big"}]}
        )
        assert await documents.run(API, "tok", delay=0) == (0, 2)


async def test_documents_with_nothing_wanted_does_nothing():
    with respx.mock(assert_all_called=False) as router:
        _wanted(router, [])
        assert await documents.run(API, "tok", delay=0) == (0, 0)


def test_next_crawl_is_the_next_listed_time_in_india():
    times = schedule.parse_times("07:00,16:00")
    at = lambda *a: datetime(*a, tzinfo=IST)  # noqa: E731
    assert schedule.next_crawl(at(2026, 12, 16, 6, 59), times) == at(2026, 12, 16, 7, 0)
    assert schedule.next_crawl(at(2026, 12, 16, 7, 0), times) == at(2026, 12, 16, 16, 0)
    assert schedule.next_crawl(at(2026, 12, 16, 18, 30), times) == at(2026, 12, 17, 7, 0)
    # A clock in another zone gives the same moment.
    utc = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("UTC"))  # 17:30 IST
    assert schedule.next_crawl(utc, times) == at(2026, 12, 17, 7, 0)


def test_parse_times_rejects_a_bad_time():
    import pytest

    with pytest.raises(ValueError):
        schedule.parse_times("7am")


async def test_once_crawls_then_fetches_documents(monkeypatch):
    calls = []

    async def crawl(api, token, sources, delay):
        calls.append(("crawl", tuple(sources)))
        return 0

    async def docs(api, token, delay):
        calls.append(("documents",))
        return (2, 0)

    monkeypatch.setattr(schedule, "crawl", crawl)
    monkeypatch.setattr(schedule, "fetch_documents", docs)
    code = await schedule.run_once(API, "tok", ["gem", "cppp"], delay=0)
    assert code == 0
    assert calls == [("crawl", ("gem",)), ("crawl", ("cppp",)), ("documents",)]


async def test_once_reports_failure_but_still_fetches_documents(monkeypatch):
    async def crawl(api, token, sources, delay):
        return 1

    async def docs(api, token, delay):
        return (0, 1)

    monkeypatch.setattr(schedule, "crawl", crawl)
    monkeypatch.setattr(schedule, "fetch_documents", docs)
    assert await schedule.run_once(API, "tok", ["gem"], delay=0) == 1


async def test_crawl_returns_the_portals_that_failed(monkeypatch):
    async def crawl(api, token, sources, delay):
        return 1 if sources == ["gem"] else 0

    monkeypatch.setattr(schedule, "crawl", crawl)
    assert await schedule.crawl_sources(API, "tok", ["gem", "jharkhand", "cppp"], delay=0) == ["gem"]


def test_a_failed_portal_is_tried_again_later_twice_at_most():
    from datetime import timedelta

    start = datetime(2026, 12, 16, 7, 40, tzinfo=IST)
    retry = schedule.Retry()
    retry.failed(["gem"], start)
    assert retry.due(start + timedelta(minutes=29)) == []
    assert retry.due(start + timedelta(minutes=30)) == ["gem"]
    retry.failed(["gem"], start + timedelta(minutes=30))
    assert retry.due(start + timedelta(minutes=60)) == ["gem"]
    retry.failed(["gem"], start + timedelta(minutes=60))  # third failure: wait for the next scheduled crawl
    assert retry.due(start + timedelta(hours=5)) == []


def test_a_retry_that_works_or_a_scheduled_crawl_clears_it():
    from datetime import timedelta

    start = datetime(2026, 12, 16, 7, 40, tzinfo=IST)
    retry = schedule.Retry()
    retry.failed(["gem", "cppp"], start)
    retry.failed([], start + timedelta(minutes=30), tried=["gem"])  # gem worked; cppp still waiting
    assert retry.due(start + timedelta(minutes=30)) == ["cppp"]
    retry.clear()
    assert retry.due(start + timedelta(hours=1)) == []


async def test_documents_retries_a_dropped_download():
    with respx.mock(assert_all_called=False) as router:
        _wanted(router, [{"tender_id": "t1", "portal_ref": "A/1", "url": DOC}])
        router.get(DOC).mock(side_effect=[httpx.RemoteProtocolError("Server disconnected"), httpx.Response(200, content=PDF)])
        router.post(f"{API}/ingest/tenders/t1/documents").respond(200, json={"attached": [{"id": "f"}], "rejected": []})
        assert await documents.run(API, "tok", delay=0) == (1, 0)
