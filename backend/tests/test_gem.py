import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from sources.base import CaptchaError, SourceError, WatchSpec
from sources.gem import GEM_DATA, GEM_PAGE, GemFetcher, parse_gem_response

FIX = Path(__file__).parent / "fixtures"
IST = ZoneInfo("Asia/Kolkata")
PAGE_HTML = (FIX / "gem_page.html").read_text(encoding="utf-8")


def _doc(n: int, category: str = "Laptop") -> dict:
    return {
        "b_bid_number": [f"GEM/2026/B/{n}"],
        "b_id": [1000 + n],
        "b_category_name": [category],
        "ba_official_details_minName": ["Ministry X"],
        "ba_official_details_deptName": ["Dept Y"],
        "final_start_date_sort": ["2026-11-20T10:00:00Z"],
        "final_end_date_sort": ["2026-12-01T18:00:00Z"],
        "ba_is_single_packet": [0],
        "b_total_quantity": [5],
    }


def _resp(docs: list[dict]) -> dict:
    return {"code": 200, "response": {"response": {"numFound": len(docs), "start": 0, "docs": docs}}}


def _page_of(request: httpx.Request) -> tuple[str, int]:
    form = parse_qs(request.content.decode())
    payload = json.loads(form["payload"][0])
    return payload["param"]["searchBid"], payload["page"]


def test_parse_fixture():
    data = json.loads((FIX / "gem_ongoing.json").read_text(encoding="utf-8"))
    records = parse_gem_response(data)
    assert len(records) == 10
    first = records[0]
    assert first.portal == "gem"
    assert first.portal_ref == "GEM/2026/R/776140"
    assert first.title == "M5 CHIP BASED LAPTOP,A19 PRO CHIP SMARTPHONE"
    assert first.ministry == "Ministry of Defence"
    assert first.department == "Department of Military Affairs"
    assert first.closing_at == datetime(2026, 11, 26, 18, 0, tzinfo=IST)
    # A reverse auction: the main document is the original bid's (specifications, terms, annexure
    # links); the auction's own document is kept alongside.
    assert first.portal_url == "https://bidplus.gem.gov.in/showbidDocument/9827827"
    assert first.raw["parent_bid_number"] == "GEM/2026/B/7979668"
    assert first.raw["ra_url"] == "https://bidplus.gem.gov.in/showradocumentPdf/10209429"
    assert first.raw["b_id"] == 10209429
    assert first.raw["quantity"] == 2


def _links(**fields) -> tuple[str | None, dict]:
    [record] = parse_gem_response(_resp([{**_doc(1), **{k: [v] for k, v in fields.items()}}]))
    return record.portal_url, {k: record.raw[k] for k in ("ra_url", "parent_bid_number") if k in record.raw}


def test_document_links_follow_gems_own_list():
    base = "https://bidplus.gem.gov.in"
    # an ordinary bid: its own document
    assert _links(b_bid_type=1) == (f"{base}/showbidDocument/1001", {})
    # a reverse auction: the original bid's document, plus the auction's
    parent = {"b_bid_number_parent": "GEM/2026/B/77", "b_id_parent": 77}
    assert _links(b_bid_type=2, b_eval_type=0, **parent) == (
        f"{base}/showbidDocument/77",
        {"ra_url": f"{base}/showradocumentPdf/1001", "parent_bid_number": "GEM/2026/B/77"},
    )
    # schedule-wise evaluation: GeM links the auction to its schedules page instead
    assert _links(b_bid_type=2, b_eval_type=1, **parent)[1]["ra_url"] == f"{base}/list-ra-schedules/1001"
    # an auction GeM shows without its original bid: the auction's own document
    assert _links(b_bid_type=2, b_eval_type=0) == (f"{base}/showradocumentPdf/1001", {})
    # a direct reverse auction (no earlier bid)
    assert _links(b_bid_type=5) == (f"{base}/showdirectradocumentPdf/1001", {})


def test_parse_tolerates_missing_fields():
    records = parse_gem_response(_resp([{"b_bid_number": ["GEM/2026/B/1"]}, {"no_number": True}]))
    assert len(records) == 1
    assert records[0].portal_ref == "GEM/2026/B/1"
    assert records[0].title == "GEM/2026/B/1"
    assert records[0].closing_at is None


async def test_fetch_stops_at_known_refs():
    calls = []

    def data(request):
        kw, page = _page_of(request)
        calls.append((kw, page))
        if page == 1:
            return httpx.Response(200, json=_resp([_doc(1), _doc(2)]))
        return httpx.Response(200, json=_resp([_doc(3), _doc(4)]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(
                WatchSpec(keywords=["laptop"]), {"GEM/2026/B/3": None, "GEM/2026/B/4": None}
            )
    # Stops after the first all-known page; known bids on fetched pages are still returned so
    # date extensions reach the database at no extra request cost.
    assert calls == [("laptop", 1), ("laptop", 2)]
    assert sorted(r.portal_ref for r in result.records) == [f"GEM/2026/B/{n}" for n in (1, 2, 3, 4)]


async def test_fetch_stops_on_empty_page_and_max_pages():
    def data(request):
        _, page = _page_of(request)
        return httpx.Response(200, json=_resp([_doc(page * 10 + i) for i in range(2)]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        route = router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0, max_pages=3, require_title_match=False).fetch(WatchSpec(keywords=["x"]), {})
    assert route.call_count == 3
    assert len(result.records) == 6


async def test_fetch_dedupes_across_keywords():
    def data(request):
        kw, page = _page_of(request)
        if page > 1:
            return httpx.Response(200, json=_resp([]))
        return httpx.Response(200, json=_resp([_doc(1), _doc(2 if kw == "laptop" else 3)]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["laptop", "printer"]), {})
    assert sorted(r.portal_ref for r in result.records) == ["GEM/2026/B/1", "GEM/2026/B/2", "GEM/2026/B/3"]


async def test_category_filter():
    def data(request):
        _, page = _page_of(request)
        if page > 1:
            return httpx.Response(200, json=_resp([]))
        return httpx.Response(200, json=_resp([_doc(1, "Desktop Computers"), _doc(2, "Office Chair")]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(
                WatchSpec(keywords=["computer"], gem_categories=["desktop"]), {}
            )
    assert [r.portal_ref for r in result.records] == ["GEM/2026/B/1"]


async def test_no_keywords_returns_warning_without_requests():
    with respx.mock(assert_all_called=False) as router:
        page = router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(), {})
    assert result.records == []
    assert result.warnings == ["no GeM keywords in watch list"]
    assert page.call_count == 0


async def test_missing_csrf_raises_source_error():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text="<html>maintenance</html>")
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError, match="CSRF"):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["x"]), {})


async def test_captcha_page_raises_captcha_error():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(200, text="<html><form><img id='captcha'> Enter captcha</form></html>")
        async with httpx.AsyncClient() as client:
            with pytest.raises(CaptchaError):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["x"]), {})


async def test_non_json_or_bad_code_raises_source_error():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(200, json={"code": 500, "message": "error"})
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["x"]), {})


async def test_http_error_raises_source_error():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(503)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["x"]), {})
