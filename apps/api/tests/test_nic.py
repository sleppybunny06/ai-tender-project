"""NIC portals (CPPP, Jharkhand): the JSON service behind their pages since December 2026.

Fixtures are the live Jharkhand answers of 10 Dec 2026 (officials' signature names removed): the home page's latest
tenders, BCD EinC's active tenders (17) and the details of the first of them.
"""

import copy
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from sources.base import CaptchaError, PortalDownError, SourceError, WatchSpec
from sources.nic import (
    NIC_PORTALS,
    SEED_ORGS,
    NicFetcher,
    is_maintenance_page,
    parse_detail,
    parse_home_latest,
    parse_org_rows,
    top_org,
)

FIX = Path(__file__).parent / "fixtures"
IST = ZoneInfo("Asia/Kolkata")
JH = NIC_PORTALS["jharkhand"]
ORGWISE = "/nggepnic_home_service/home/front-end-latest-active-tenders-orgwise"
DETAILS = "/nggepnic_home_service/home/tender-details"


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def fj(name: str) -> dict:
    return json.loads(fx(name))


HOME = fj("nic_api_home.json")
ORG_TENDERS = fj("nic_api_org_tenders.json")
DETAIL = fj("nic_api_detail.json")
ROWS = parse_org_rows(ORG_TENDERS)
EMPTY_HOME = {"latestTenders": {"latestTendersList": []}, "latestCorregendum": {"latestCorregendumList": []}}


def detail_for(tender_id: str, chain: str = "BCD EinC||BCD CE") -> dict:
    data = copy.deepcopy(DETAIL)
    data["tenderDetails"]["tenderId"] = tender_id
    data["tenderDetails"]["orgChain"] = chain
    return data


class Portal:
    """respx side effect answering like the portal's JSON service. `org_lists` maps an organisation's exact name to
    its rows; any other name gets the portal's empty answer. Details: a work item from `org_lists` gets its row's
    tender ID; a home-page work item gets HOME_<id> and the organisation in `home_orgs` (default BCD EinC)."""

    def __init__(self, home=None, org_lists=None, details=None, home_orgs=None, token="Server is up"):
        self.home = EMPTY_HOME if home is None else home
        self.org_lists = {"BCD EinC": ORG_TENDERS["frontEndLatestActiveTendersList"]} if org_lists is None else org_lists
        self.details = details or {}
        self.home_orgs = home_orgs or {}
        self.token = token
        self.calls: list[tuple[str, dict]] = []
        self.ids = {r["workItemId"]: (r["tenderId"], r["orgDept"]) for rows in self.org_lists.values() for r in rows}

    def bodies(self, path: str) -> list[dict]:
        return [body for p, body in self.calls if p == path]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.calls.append((path, body))
        if path.endswith("/home/getToken"):
            return httpx.Response(200, text=self.token)
        if path.endswith("/home/get-home-page-content-by-portal-url"):
            return httpx.Response(200, json={"code": "jhr"})
        if path.endswith("/home/get-home-page-active-tenders"):
            return httpx.Response(200, json=self.home)
        if path == ORGWISE:
            rows = self.org_lists.get(body["org"])
            if rows is None:
                return httpx.Response(200, text="")
            start = body["offset"]
            answer = {"frontEndLatestActiveTendersList": rows[start : start + body["limit"]]}
            answer["tendersCount"] = len(rows) if body["isCountRequest"] else 0
            return httpx.Response(200, json=answer)
        if path == DETAILS:
            wid = body["workItemId"]
            if wid in self.details:
                answer = self.details[wid]
                return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
            tender_id, chain = self.ids.get(wid, (f"HOME_{wid}", self.home_orgs.get(wid, "BCD EinC||BCD CE")))
            return httpx.Response(200, json=detail_for(tender_id, chain))
        return httpx.Response(404, text="not mocked")


async def run(portal, watch, known=None, name="jharkhand", follow_redirects=False):
    handler = portal if callable(portal) else Portal(**portal)
    host = urlhost(NIC_PORTALS[name])
    with respx.mock(assert_all_called=False) as router:
        router.route(host=host).mock(side_effect=handler)
        async with httpx.AsyncClient(follow_redirects=follow_redirects) as client:
            result = await NicFetcher(name, client, delay=0).fetch(watch, known or {})
    return result, handler


def urlhost(url: str) -> str:
    return httpx.URL(url).host


def opened(portal: Portal) -> list[str]:
    return [b["workItemId"] for b in portal.bodies(DETAILS)]


def walked(portal: Portal) -> list[str]:
    return [b["org"] for b in portal.bodies(ORGWISE) if b["offset"] == 0]


# --- parsing -----------------------------------------------------------------------------------


def test_parse_org_rows():
    assert len(ROWS) == 17
    first = ROWS[0]
    assert first.tender_id == "2026_BCD_121638_1"
    assert first.reference_no == "06/BCD/EE/KODERMA/2026-27 (GR-1)"
    assert first.title.startswith("Construction of RCC Drain")
    assert first.published_at == datetime(2026, 12, 10, 9, 0, tzinfo=IST)
    assert first.closing_at == datetime(2026, 12, 15, 15, 0, tzinfo=IST)
    assert first.opening_at == datetime(2026, 12, 16, 15, 0, tzinfo=IST)
    assert first.organisation_chain == "BCD EinC||BCD CE||BCD SE HAZARIBAGH||BCD EE, KODERMA"
    assert first.work_item_id == "PknmMMzxtgq7Uww6GJDpZw"


def test_parse_detail():
    d = parse_detail(DETAIL)
    assert d["tender_id"] == "2026_BCD_121638_1"
    assert d["reference_no"] == "06/BCD/EE/KODERMA/2026-27 (GR-1)"
    assert d["title"].startswith("Construction of RCC Drain")
    assert d["value_inr"] == Decimal("5457626")
    assert d["emd_inr"] == Decimal("109200")
    assert d["tender_fee_inr"] == Decimal("10000")
    assert d["emd_exempt"] is False
    assert d["covers"] == 2
    assert d["bid_validity_days"] == 180
    assert d["work_period_days"] == 120
    assert d["location"] == "JAINAGAR"
    assert d["pincode"] == "825318"
    assert d["category"] == "Civil Works"
    assert d["contract_type"] == "Item Rate"
    assert d["authority"] == "EXECUTIVE ENGINEER"
    assert d["organisation_chain"] == "BCD EinC||BCD CE||BCD SE HAZARIBAGH||BCD EE, KODERMA"
    assert d["published_at"] == datetime(2026, 12, 10, 9, 0, tzinfo=IST)
    assert d["closing_at"] == datetime(2026, 12, 15, 15, 0, tzinfo=IST)
    assert d["opening_at"] == datetime(2026, 12, 16, 15, 0, tzinfo=IST)
    assert d["expected_documents"] == ["Tendernotice_1.pdf", "BOQ_164647.xls", "F2RCCDRAIN.pdf"]
    assert d["extra"]["tender_type"] == "Open Tender"
    assert d["extra"]["bid_opening_place"] == "SE BCD CIRCLE HAZARIBAG"
    assert "pre_bid_meeting" not in d["extra"]  # "NA" on the portal


def test_a_hidden_tender_value_is_not_given_rather_than_zero():
    zero = copy.deepcopy(DETAIL)
    zero["tenderOtherInfo"]["tenderWorkItemDetails"]["tenderValue"] = "0"
    assert parse_detail(zero)["value_inr"] is None
    hidden = copy.deepcopy(DETAIL)
    hidden["tenderOtherInfo"]["tenderWorkItemDetails"]["showTenderValue"] = "false"
    assert parse_detail(hidden)["value_inr"] is None


def test_parse_detail_tolerates_missing_parts():
    d = parse_detail({"tenderDetails": {"tenderId": "2026_X_1"}})
    assert d["tender_id"] == "2026_X_1"
    assert d["value_inr"] is None
    assert d["expected_documents"] == []
    assert parse_detail({})["tender_id"] is None


def test_parse_home_latest():
    rows = parse_home_latest(HOME)
    assert len(rows) == 10  # latest tenders only, not corrigenda
    assert rows[0].title.startswith("Construction of RCC Drain")
    assert rows[0].reference_no == "06/BCD/EE/KODERMA/2026-27 (GR-1)"
    assert rows[0].closing_at == datetime(2026, 12, 15, 15, 0, tzinfo=IST)
    assert rows[0].work_item_id == "PknmMMzxtgq7Uww6GJDpZw"


def test_top_org():
    assert top_org("BCD EinC||BCD CE||BCD EE, KODERMA") == "BCD EinC"
    assert top_org("Employees State Insurance Corporation") == "Employees State Insurance Corporation"
    assert top_org(None) is None
    assert top_org("") is None


def test_bundled_organisations_cover_both_portals():
    assert "BCD EinC" in SEED_ORGS["jharkhand"]
    assert len(SEED_ORGS["jharkhand"]) >= 40
    assert len(SEED_ORGS["cppp"]) >= 70


# --- one crawl ---------------------------------------------------------------------------------


async def test_watched_org_opens_only_new_or_changed_tenders():
    # Everything known with the same closing date except: first row unknown, second row's closing changed.
    known = {r.tender_id: r.closing_at for r in ROWS[2:]}
    known[ROWS[1].tender_id] = datetime(2026, 11, 1, tzinfo=IST)
    result, portal = await run({}, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), known)
    assert opened(portal) == [ROWS[0].work_item_id, ROWS[1].work_item_id]
    rec = next(r for r in result.records if r.portal_ref == ROWS[0].tender_id)
    assert rec.portal == "jharkhand"
    assert rec.value_inr == Decimal("5457626")
    assert rec.raw["work_item_id"] == ROWS[0].work_item_id
    # Jharkhand refuses direct tender links: the tender's organisation list is the link.
    assert rec.portal_url == f"{JH}/#/FrontEndLatestActiveTendersOrgwise?org=BCD%20EinC"
    assert result.warnings == []


async def test_session_is_started_like_the_portal_page_does():
    _, portal = await run({}, WatchSpec())
    paths = [p for p, _ in portal.calls]
    assert paths[:3] == [
        "/nggepnic_home_service/home/getToken",
        "/nggepnic_home_service/home/get-home-page-content-by-portal-url",
        "/nggepnic_home_service/home/get-home-page-active-tenders",
    ]


async def test_watched_name_in_another_case_takes_the_portal_spelling():
    _, portal = await run({}, WatchSpec(nic_orgs={"jharkhand": ["bcd einc"]}), {r.tender_id: r.closing_at for r in ROWS})
    assert walked(portal) == ["BCD EinC"]


async def test_unknown_watched_org_is_a_warning_not_an_error():
    result, _ = await run({}, WatchSpec(nic_orgs={"jharkhand": ["No Such Org"]}))
    assert result.records == []
    assert result.warnings == [
        "jharkhand: organisation 'No Such Org' not found on the portal (the name must match the portal's exactly)"
    ]


async def test_without_keywords_only_watched_orgs_are_walked():
    _, portal = await run({}, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}))
    assert walked(portal) == ["BCD EinC"]


async def test_keywords_walk_every_known_org_and_open_only_matching_tenders():
    watch = WatchSpec(keywords=["stadium"], nic_known_orgs={"jharkhand": ["Some New Department"]})
    result, portal = await run({}, watch)
    orgs = walked(portal)
    assert set(SEED_ORGS["jharkhand"]) <= set(orgs)
    assert "Some New Department" in orgs  # stored tenders' organisations are read too
    assert len(orgs) == len(set(o.lower() for o in orgs))  # each once
    stadiums = [r.work_item_id for r in ROWS if "stadium" in r.title.lower()]
    assert len(stadiums) == 2
    assert opened(portal) == stadiums
    assert sorted(r.portal_ref for r in result.records) == sorted(r.tender_id for r in ROWS if "stadium" in r.title.lower())


async def test_keyword_walk_skips_known_unchanged_tenders():
    known = {r.tender_id: r.closing_at for r in ROWS}
    result, portal = await run({}, WatchSpec(keywords=["stadium"]), known)
    assert opened(portal) == []
    assert result.records == []


async def test_watched_org_still_takes_all_its_tenders_with_keywords():
    _, portal = await run({}, WatchSpec(keywords=["stadium"], nic_orgs={"jharkhand": ["BCD EinC"]}))
    assert len(opened(portal)) == len(ROWS)


async def test_recheck_reopens_a_known_tender_even_if_its_closing_is_unchanged():
    known = {r.tender_id: r.closing_at for r in ROWS}
    watch = WatchSpec(keywords=["stadium"], recheck={"jharkhand": [ROWS[0].tender_id]})
    result, portal = await run({}, watch, known)
    assert opened(portal) == [ROWS[0].work_item_id]
    assert result.records[0].expected_documents == ["Tendernotice_1.pdf", "BOQ_164647.xls", "F2RCCDRAIN.pdf"]


async def test_long_lists_are_read_page_by_page():
    rows = [dict(r, tenderId=f"2026_X_{i}", workItemId=f"W{i}") for i, r in enumerate(ORG_TENDERS["frontEndLatestActiveTendersList"] * 4)]
    assert len(rows) == 68
    _, portal = await run({"org_lists": {"BCD EinC": rows}}, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}))
    pages = [(b["offset"], b["isCountRequest"]) for b in portal.bodies(ORGWISE)]
    assert pages == [(0, True), (50, False)]
    assert len(opened(portal)) == 68


async def test_home_rows_are_opened_and_kept_when_they_match():
    result, portal = await run({"home": HOME, "org_lists": {}}, WatchSpec(keywords=["jal minar"]))
    assert len(opened(portal)) == 10  # every latest tender is opened to learn its tender ID and organisation
    titles = [r.title for r in parse_home_latest(HOME)]
    matching = [t for t in titles if "jal minar" in t.lower()]
    assert matching and len(result.records) == len(matching)


async def test_without_keywords_every_home_row_is_kept():
    result, _ = await run({"home": HOME, "org_lists": {}}, WatchSpec())
    assert len(result.records) == 10


async def test_a_home_rows_organisation_is_walked_the_same_run():
    home = copy.deepcopy(HOME)
    first = home["latestTenders"]["latestTendersList"][0]["id"]
    portal = Portal(home=home, org_lists={"Brand New Board": []}, home_orgs={first: "Brand New Board||Division"})
    await run(portal, WatchSpec(keywords=["anything at all"]))
    assert "Brand New Board" in walked(portal)


async def test_cppp_tenders_link_straight_to_their_details():
    rows = [dict(ORG_TENDERS["frontEndLatestActiveTendersList"][0], orgDept="Employees State Insurance Corporation||ESIC")]
    portal = Portal(org_lists={"Employees State Insurance Corporation": rows})
    result, _ = await run(portal, WatchSpec(nic_orgs={"cppp": ["Employees State Insurance Corporation"]}), name="cppp")
    assert result.records[0].portal_url == (
        f"{NIC_PORTALS['cppp']}/#/FrontEndTenderDetailsExternal?tnid={ROWS[0].work_item_id}"
    )


# --- robustness ----------------------------------------------------------------------------------


async def test_detail_failure_is_a_warning_and_other_tenders_are_kept():
    portal = Portal(details={ROWS[0].work_item_id: httpx.Response(400, json={"error": "Validation Failed"})})
    known = {r.tender_id: r.closing_at for r in ROWS[2:]}  # two details to open
    result, _ = await run(portal, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), known)
    assert [r.portal_ref for r in result.records] == [ROWS[1].tender_id]
    assert any("could not read tender" in w for w in result.warnings)


async def test_detail_without_tender_id_is_a_warning():
    portal = Portal(details={ROWS[0].work_item_id: {"tenderDetails": {}, "tenderOtherInfo": {}}})
    known = {r.tender_id: r.closing_at for r in ROWS[1:]}
    result, _ = await run(portal, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), known)
    assert result.records == []
    assert any("no tender ID" in w for w in result.warnings)


async def test_transient_error_is_retried():
    portal = Portal()
    state = {"n": 0}

    def handler(request):
        if request.url.path.endswith("/getToken"):
            state["n"] += 1
            if state["n"] == 1:
                return httpx.Response(502)
        return portal(request)

    result, _ = await run(handler, WatchSpec())
    assert state["n"] == 2
    assert result.records == []


async def test_persistent_http_error_raises_source_error():
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").respond(503)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError):
                await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), {})
    assert route.call_count == 3


async def test_one_org_list_failing_is_a_warning_and_other_orgs_continue():
    # Seen live 2026-11-24: a network blip 10 minutes into a 250-organisation CPPP walk lost the whole run.
    portal = Portal()

    def handler(request):
        if request.url.path == ORGWISE and json.loads(request.content)["org"] == SEED_ORGS["jharkhand"][1]:
            raise httpx.ConnectError("getaddrinfo failed")
        return portal(request)

    result, _ = await run(handler, WatchSpec(keywords=["stadium"]))
    assert result.records  # BCD EinC was still read
    assert any("could not read the tender list" in w for w in result.warnings)


async def test_every_org_list_failing_is_fatal():
    portal = Portal()

    def handler(request):
        if request.url.path == ORGWISE:
            raise httpx.ConnectError("getaddrinfo failed")
        return portal(request)

    with pytest.raises(SourceError, match="no organisation"):
        await run(handler, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}))


async def test_lapsed_session_is_started_again_once():
    portal = Portal()
    state = {"lapsed": False}

    def handler(request):
        if request.url.path == ORGWISE and not state["lapsed"]:
            state["lapsed"] = True
            portal.calls.append((request.url.path, {}))
            return httpx.Response(401, json={"status-code": 401, "error": "Session expired"})
        return portal(request)

    known = {r.tender_id: r.closing_at for r in ROWS}
    result, _ = await run(handler, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), known)
    starts = [p for p, _ in portal.calls if p.endswith("/getToken")]
    assert len(starts) == 2
    assert result.warnings == []


async def test_a_captcha_demand_stops_the_run():
    portal = Portal()

    def handler(request):
        if request.url.path == ORGWISE:
            return httpx.Response(400, json={"error": "Validation Failed", "error-details": "Invalid Captcha"})
        return portal(request)

    with pytest.raises(CaptchaError):
        await run(handler, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}))


async def test_server_not_up_stops_the_run():
    with pytest.raises(PortalDownError, match="not up"):
        await run({"token": "Server is down"}, WatchSpec())


def test_unknown_portal_rejected():
    with pytest.raises(ValueError):
        NicFetcher("gem", httpx.AsyncClient(), delay=0)


# --- maintenance -------------------------------------------------------------------------------


def test_maintenance_page_is_recognised_by_its_title():
    # NIC takes the portals down by redirecting every page to this notice (captured 2026-11-29).
    assert is_maintenance_page(fx("nic_maintenance.html"))
    # A working page that merely announces maintenance (home-page news) is not the notice.
    news = "<html><title>eProcurement System</title><marquee>Portal will be under maintenance on Sunday</marquee></html>"
    assert not is_maintenance_page(news)
    assert not is_maintenance_page('{"latestTenders": {}}', f"{JH}/nggepnic_home_service/home/get-home-page-active-tenders")


def test_notice_page_is_recognised_by_its_address_whatever_its_title():
    # Since 4 Dec 2026 the notice is titled "Important Notice": the redirect to /Announcement.html is what's stable.
    notice = fx("nic_notice_important.html")
    assert not is_maintenance_page(notice)
    assert is_maintenance_page(notice, "https://jharkhandtenders.gov.in/Announcement.html")
    assert is_maintenance_page(notice, "https://eprocure.gov.in/announcement.html?x=1")


async def test_redirect_to_the_notice_page_stops_the_run():
    # What the live portals do: every page answers with a redirect to the notice.
    def portal(request: httpx.Request) -> httpx.Response:
        if request.url.path.lower() == "/announcement.html":
            return httpx.Response(200, text=fx("nic_notice_important.html"))
        return httpx.Response(302, headers={"location": "/Announcement.html"})

    with pytest.raises(PortalDownError, match="^jharkhand: the portal is down for maintenance"):
        await run(portal, WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), follow_redirects=True)


async def test_maintenance_during_details_stops_the_run():
    # A detail that fails normally only skips that tender; maintenance means every request will fail.
    portal = Portal(home=HOME, org_lists={})

    def handler(request):
        if request.url.path == DETAILS:
            return httpx.Response(200, text=fx("nic_maintenance.html"))
        return portal(request)

    with pytest.raises(PortalDownError):
        await run(handler, WatchSpec())
