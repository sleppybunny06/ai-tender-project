"""Review fixes: a broken fetcher is visible, one bad tender doesn't sink a run, watched tenders are rechecked.
The NIC cases are in test_nic.py."""

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app.models import Tender
from app.tenders.service import upsert_tenders
from app.watchlist.routes import load_watchlist
from sources.base import CaptchaError, SourceError, WatchSpec
from sources.gem import GEM_DATA, GEM_PAGE, GemFetcher
from tests.test_gem import PAGE_HTML, _doc, _page_of, _resp
from tests.test_tenders import _get, rec

IST = ZoneInfo("Asia/Kolkata")


# --- GeM ---------------------------------------------------------------------------------------


async def test_gem_recheck_bid_number_is_searched_directly():
    seen = []

    def data(request):
        kw, page = _page_of(request)
        seen.append((kw, page))
        if kw == "GEM/2026/B/99":
            doc = _doc(99)
            doc["final_end_date_sort"] = ["2026-12-15T18:00:00Z"]  # extended
            return httpx.Response(200, json=_resp([doc, _doc(98)]))
        return httpx.Response(200, json=_resp([_doc(1)]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(
                WatchSpec(keywords=["laptop"], recheck={"gem": ["GEM/2026/B/99"]}), {"GEM/2026/B/1": None}
            )
    assert ("GEM/2026/B/99", 1) in seen
    refs = {r.portal_ref: r for r in result.records}
    assert refs["GEM/2026/B/99"].closing_at == datetime(2026, 12, 15, 18, 0, tzinfo=IST)
    assert "GEM/2026/B/98" not in refs  # only the exact bid number is taken from a recheck search


async def test_gem_recheck_without_keywords_still_runs():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(200, json=_resp([_doc(5)]))
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(recheck={"gem": ["GEM/2026/B/5"]}), {})
    assert [r.portal_ref for r in result.records] == ["GEM/2026/B/5"]
    assert result.warnings == ["no GeM keywords in watch list"]


async def test_gem_transient_error_is_retried():
    state = {"n": 0}

    def data(request):
        state["n"] += 1
        return httpx.Response(503) if state["n"] == 1 else httpx.Response(200, json=_resp([]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["x"]), {})
    assert state["n"] == 2 and result.records == []


async def test_gem_hyphenated_keyword_is_searched_with_spaces():
    # GeM's search answers 404 to a hyphen in searchBid (seen live 2026-11-24 with "audio-visual").
    seen = []

    def data(request):
        kw, _ = _page_of(request)
        seen.append(kw)
        return httpx.Response(404) if "-" in kw else httpx.Response(200, json=_resp([_doc(7)] if _ == 1 else []))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0, require_title_match=False).fetch(WatchSpec(keywords=["audio-visual"]), {})
    assert seen and set(seen) == {"audio visual"}
    assert result.warnings == []


async def test_gem_404_means_no_results_not_an_error():
    # GeM answers 404 when a search matches nothing (seen live 2026-11-24 with "photographer").
    def data(request):
        kw, page = _page_of(request)
        if kw == "photographer":
            return httpx.Response(404)
        return httpx.Response(200, json=_resp([_doc(1)] if page == 1 else []))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["photographer", "laptop"]), {})
    assert [r.portal_ref for r in result.records] == ["GEM/2026/B/1"]
    assert result.warnings == []


async def test_gem_keeps_only_bids_whose_title_has_a_keyword():
    # Seen live 2026-11-24: GeM's search matched groceries and cement for IT keywords (146 of 285 bids).
    def data(request):
        _, page = _page_of(request)
        docs = [_doc(1, "High End Desktop Computer"), _doc(2, "Channa,Green Peas,Edible Oil"), _doc(3, "Antivirus Software")]
        return httpx.Response(200, json=_resp(docs if page == 1 else []))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            strict = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["desktop", "software"]), {})
            loose = await GemFetcher(client, delay=0, require_title_match=False).fetch(WatchSpec(keywords=["desktop", "software"]), {})
    assert sorted(r.portal_ref for r in strict.records) == ["GEM/2026/B/1", "GEM/2026/B/3"]
    assert len(loose.records) == 3


async def test_gem_rechecked_bid_kept_even_without_keyword_in_title():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(200, json=_resp([_doc(9, "Office Chair")]))
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["desktop"], recheck={"gem": ["GEM/2026/B/9"]}), {})
    assert [r.portal_ref for r in result.records] == ["GEM/2026/B/9"]


async def test_gem_all_keywords_empty_warns():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=lambda req: httpx.Response(404) if _page_of(req)[0] == "a" else httpx.Response(200, json=_resp([])))
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["a", "b"]), {})
    assert result.records == []
    assert result.warnings == ["GeM: no open bids matched any keyword"]


async def test_gem_every_search_404_is_fatal():
    # A real search answers 404 only when nothing matches; every search 404-ing means the endpoint moved.
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(404)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError, match="not found"):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["a", "b"]), {})


async def test_gem_results_dropped_by_title_filter_say_so():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=lambda req: httpx.Response(200, json=_resp([_doc(1, "Office Chair")] if _page_of(req)[1] == 1 else [])))
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["desktop"]), {})
    assert result.records == []
    assert result.warnings == ["GeM: 1 bid found, but none had a keyword in its item title"]


async def test_gem_stops_paging_once_it_reaches_known_bids_even_with_filtered_ones():
    pages = []

    def data(request):
        _, page = _page_of(request)
        pages.append(page)
        return httpx.Response(200, json=_resp([_doc(1, "Desktop Computer"), _doc(2, "Office Chair")]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["desktop"]), {"GEM/2026/B/1": None})
    assert pages == [1]


async def test_gem_stops_after_two_pages_with_nothing_new_to_keep():
    pages = []

    def data(request):
        _, page = _page_of(request)
        pages.append(page)
        return httpx.Response(200, json=_resp([_doc(100 + page, "Office Chair")]))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            await GemFetcher(client, delay=0, max_pages=20).fetch(WatchSpec(keywords=["desktop"]), {})
    assert pages == [1, 2]


async def test_gem_keyword_search_error_is_warning_and_others_continue():
    def data(request):
        kw, page = _page_of(request)
        if kw == "broken":
            return httpx.Response(500)
        return httpx.Response(200, json=_resp([_doc(1)] if page == 1 else []))

    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).mock(side_effect=data)
        async with httpx.AsyncClient() as client:
            result = await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["broken", "laptop"]), {})
    assert [r.portal_ref for r in result.records] == ["GEM/2026/B/1"]
    assert len(result.warnings) == 1 and "broken" in result.warnings[0]


async def test_gem_every_keyword_failing_is_fatal():
    with respx.mock(assert_all_called=False) as router:
        router.get(GEM_PAGE).respond(200, text=PAGE_HTML)
        router.post(GEM_DATA).respond(500)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError, match="every"):
                await GemFetcher(client, delay=0).fetch(WatchSpec(keywords=["a", "b"]), {})


# --- which tenders get rechecked ---------------------------------------------------------------


async def test_load_watchlist_recheck_lists_open_tenders_in_progress(session, company):
    future, past = datetime.now(UTC) + timedelta(days=3), datetime.now(UTC) - timedelta(days=1)
    for ref, portal, status, closing in [
        ("S-open", "jharkhand", "shortlisted", future),
        ("S-closed", "jharkhand", "shortlisted", past),
        ("A-open", "gem", "analysed", None),
        ("N-open", "jharkhand", "new", future),
        ("D-open", "cppp", "dropped", future),
    ]:
        session.add(
            Tender(company_id=company.id, portal=portal, portal_ref=ref, title=ref, status=status, closing_at=closing, expected_documents=[], raw={})
        )
    await session.flush()
    spec = await load_watchlist(session, company.id)
    assert spec.recheck == {"jharkhand": ["S-open"], "gem": ["A-open"]}


async def test_first_documents_on_shortlisted_tender_flag_change(session, company):
    await upsert_tenders(session, company.id, [rec("F1")])
    (t,) = await _get(session, company, "F1")
    t.status = "shortlisted"
    await session.flush()
    await upsert_tenders(session, company.id, [rec("F1", expected_documents=["NIT.pdf"])])
    await session.refresh(t)
    assert t.documents_changed is True
