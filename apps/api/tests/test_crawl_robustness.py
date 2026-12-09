"""Review fixes: a broken fetcher is visible, one bad tender doesn't sink a run, watched tenders are rechecked."""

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
from sources.nic import NicFetcher, parse_org_tenders
from tests.test_gem import PAGE_HTML, _doc, _page_of, _resp
from tests.test_nic import EMPTY_HOME, _portal, fx
from tests.test_tenders import _get, rec

IST = ZoneInfo("Asia/Kolkata")
BCD = WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]})
ROWS = parse_org_tenders(fx("nic_org_tenders.html"))


async def _nic(pages_or_handler, watch, known=None):
    handler = pages_or_handler if callable(pages_or_handler) else _portal(pages_or_handler)
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=handler)
        async with httpx.AsyncClient() as client:
            result = await NicFetcher("jharkhand", client, delay=0).fetch(watch, known or {})
    return result, route


def _org_pages(org_tenders=None, detail=None, org_list=None):
    return {
        "Home": EMPTY_HOME,
        "FrontEndTendersByOrganisation": org_list or fx("nic_org_list.html"),
        "direct:FrontEndTendersByOrganisation": org_tenders if org_tenders is not None else fx("nic_org_tenders.html"),
        "direct:FrontEndViewTender": detail or fx("nic_detail.html"),
    }


# --- NIC: visibility ---------------------------------------------------------------------------


async def test_org_list_error_page_raises_source_error():
    pages = {"Home": EMPTY_HOME, "FrontEndTendersByOrganisation": "<html><h1>Site under maintenance</h1></html>"}
    with pytest.raises(SourceError, match="organisation list") as exc:
        await _nic(pages, BCD)
    assert not isinstance(exc.value, CaptchaError)


async def test_org_row_count_mismatch_warns():
    original = fx("nic_org_list.html")
    org_list = re.sub(r"(BCD EinC.*?<td[^>]*>\s*(?:<a[^>]*>)?\s*)17\b", r"\g<1>20", original, count=1, flags=re.S)
    assert org_list != original
    known = {r.tender_id: r.closing_at for r in ROWS}
    result, _ = await _nic(_org_pages(org_list=org_list), BCD, known)
    assert result.warnings == ["jharkhand: BCD EinC lists 20 tenders but only 17 could be read"]


async def test_org_with_tenders_but_unreadable_list_warns():
    result, _ = await _nic(_org_pages(org_tenders="<html>error</html>"), BCD)
    assert result.warnings == ["jharkhand: BCD EinC lists 17 tenders but only 0 could be read"]


async def test_detail_without_tender_id_warns():
    known = {r.tender_id: r.closing_at for r in ROWS[1:]}
    result, _ = await _nic(_org_pages(detail="<html>Your session has timed out</html>"), BCD, known)
    assert result.records == []
    assert any("no tender ID" in w for w in result.warnings)


# --- NIC: robustness ---------------------------------------------------------------------------


async def test_detail_failure_is_warning_and_other_tenders_kept():
    base = _portal(_org_pages())
    calls = {"n": 0}

    def handler(request):
        if request.url.params.get("page") == "FrontEndViewTender":
            calls["n"] += 1
            if calls["n"] <= 3:  # the first detail fails on every attempt (1 + 2 retries)
                return httpx.Response(503)
        return base(request)

    known = {r.tender_id: r.closing_at for r in ROWS[2:]}  # two details to open
    result, _ = await _nic(handler, BCD, known)
    assert len(result.records) == 1
    assert any("could not read tender" in w for w in result.warnings)


async def test_nic_transient_error_is_retried():
    base = _portal(_org_pages())
    state = {"home": 0}

    def handler(request):
        if "page" not in request.url.params:
            state["home"] += 1
            if state["home"] == 1:
                return httpx.Response(502)
        return base(request)

    result, _ = await _nic(handler, WatchSpec(nic_orgs={"jharkhand": []}))
    assert state["home"] == 2
    assert result.records == []


async def test_nic_persistent_list_failure_is_fatal():
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").respond(503)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError):
                await NicFetcher("jharkhand", client, delay=0).fetch(BCD, {})
    assert route.call_count == 3


async def test_one_org_list_failing_is_warning_and_other_orgs_continue():
    # Seen live 2026-11-24: a network blip 10 minutes into a 250-organisation CPPP walk lost the whole run.
    base = _portal(_org_pages())
    state = {"lists": 0}

    def handler(request):
        if request.url.params.get("component") == "$DirectLink" and request.url.params.get("page") == "FrontEndTendersByOrganisation":
            state["lists"] += 1
            if state["lists"] <= 3:  # the first organisation's list fails on every attempt
                raise httpx.ConnectError("getaddrinfo failed")
        return base(request)

    result, _ = await _nic(handler, WatchSpec(keywords=["hostel"]))
    assert result.records  # later organisations were still read
    assert any("could not read the tender list" in w for w in result.warnings)


async def test_every_org_list_failing_is_fatal():
    base = _portal(_org_pages())

    def handler(request):
        if request.url.params.get("component") == "$DirectLink":
            raise httpx.ConnectError("getaddrinfo failed")
        return base(request)

    with pytest.raises(SourceError, match="no organisation"):
        await _nic(handler, BCD)


# --- NIC: corrigenda on watched tenders --------------------------------------------------------


async def test_recheck_ref_reopens_detail_even_if_closing_unchanged():
    known = {r.tender_id: r.closing_at for r in ROWS}  # nothing new, nothing changed
    watch = WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}, recheck={"jharkhand": [ROWS[0].tender_id]})
    result, route = await _nic(_org_pages(), watch, known)
    details = [c for c in route.calls if c.request.url.params.get("page") == "FrontEndViewTender"]
    assert len(details) == 1
    assert result.records[0].expected_documents == ["Tendernotice_1.pdf", "F-2-51.pdf", "BOQ_164278.xls", "Corrigendum.pdf"]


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
