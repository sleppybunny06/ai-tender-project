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
    NicFetcher,
    is_maintenance_page,
    parse_detail,
    parse_home_latest,
    parse_org_list,
    parse_org_tenders,
)

FIX = Path(__file__).parent / "fixtures"
IST = ZoneInfo("Asia/Kolkata")
JH = NIC_PORTALS["jharkhand"]


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_parse_org_list():
    orgs = parse_org_list(fx("nic_org_list.html"))
    assert len(orgs) == 43
    assert orgs[0].name == "BCD EinC"
    assert orgs[0].count == 17
    assert "FrontEndTendersByOrganisation" in orgs[0].href


def test_parse_org_tenders():
    rows = parse_org_tenders(fx("nic_org_tenders.html"))
    assert len(rows) == 17
    first = rows[0]
    assert first.tender_id == "2026_BCD_121399_1"
    assert first.reference_no == "BCD/Div.No.-1, Ranchi/51/ 2026-27"
    assert first.title.startswith("Renovation of Boundary Wall")
    assert first.published_at == datetime(2026, 11, 24, 11, 0, tzinfo=IST)
    assert first.closing_at == datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    assert first.opening_at == datetime(2026, 12, 2, 11, 0, tzinfo=IST)
    assert first.organisation_chain == "BCD EinC||BCD CE||BCD SE CHOTANAGPUR||BCD EE, RANCHI-1"
    assert "FrontEndViewTender" in first.detail_href


def test_parse_detail():
    d = parse_detail(fx("nic_detail.html"))
    assert d["tender_id"] == "2026_BCD_121399_1"
    assert d["reference_no"] == "BCD/Div.No.-1, Ranchi/51/ 2026-27"
    assert d["title"].startswith("Renovation of Boundary Wall")
    assert d["value_inr"] == Decimal("9754441")
    assert d["emd_inr"] == Decimal("195100")
    assert d["tender_fee_inr"] == Decimal("10000")
    assert d["emd_exempt"] is False
    assert d["covers"] == 2
    assert d["bid_validity_days"] == 30
    assert d["work_period_days"] == 30
    assert d["location"] == "Ranchi"
    assert d["pincode"] == "834001"
    assert d["category"] == "Civil Works - Buildings"
    assert d["contract_type"] == "Works"
    assert d["authority"] == "E.E. BCD, Building Division No.-1, Ranchi"
    assert d["organisation_chain"] == "BCD EinC||BCD CE||BCD SE CHOTANAGPUR||BCD EE, RANCHI-1"
    assert d["closing_at"] == datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    assert d["published_at"] == datetime(2026, 11, 24, 11, 0, tzinfo=IST)
    assert d["opening_at"] == datetime(2026, 12, 2, 11, 0, tzinfo=IST)
    assert d["expected_documents"] == ["Tendernotice_1.pdf", "F-2-51.pdf", "BOQ_164278.xls", "Corrigendum.pdf"]


def test_parse_detail_tolerates_missing_rows():
    d = parse_detail("<table><tr><td class='td_caption'>Tender ID</td><td class='td_field'>2026_X_1</td></tr></table>")
    assert d["tender_id"] == "2026_X_1"
    assert d["value_inr"] is None
    assert d["expected_documents"] == []


def test_parse_home_latest():
    rows = parse_home_latest(fx("nic_home.html"))
    assert len(rows) == 10  # active tenders table only, not corrigenda
    assert rows[0].title.startswith("Const of HYDT")
    assert rows[0].reference_no == "DWSD EE JAMTARA-05/DWSD/JMT/2026-27"
    assert rows[0].closing_at == datetime(2026, 11, 30, 16, 0, tzinfo=IST)
    assert rows[0].detail_href


def test_captcha_only_page_has_no_rows():
    assert parse_org_list(fx("nic_captcha.html")) == []


EMPTY_HOME = "<html><table id='activeTenders'></table></html>"


def _portal(handler_pages: dict[str, str]):
    """respx side effect dispatching on the NIC `page` query param (or DirectLink page)."""

    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params.get("page", "Home")
        if request.url.params.get("component") == "$DirectLink":
            page = f"direct:{page}"
        body = handler_pages.get(page)
        if body is None:
            return httpx.Response(404, text="not mocked")
        return httpx.Response(200, text=body)

    return handler


async def test_fetch_only_opens_new_or_changed_details():
    org_rows = parse_org_tenders(fx("nic_org_tenders.html"))
    # Everything known with the same closing date except: first row unknown, second row's closing changed.
    known = {r.tender_id: r.closing_at for r in org_rows[2:]}
    known[org_rows[1].tender_id] = datetime(2026, 11, 1, tzinfo=IST)
    pages = {
        "Home": EMPTY_HOME,
        "FrontEndTendersByOrganisation": fx("nic_org_list.html"),
        "direct:FrontEndTendersByOrganisation": fx("nic_org_tenders.html"),
        "direct:FrontEndViewTender": fx("nic_detail.html"),
    }
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            result = await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": ["bcd einc"]}), known)
    detail_calls = [c for c in route.calls if c.request.url.params.get("page") == "FrontEndViewTender"]
    assert len(detail_calls) == 2
    rec = result.records[0]
    assert rec.portal == "jharkhand"
    assert rec.portal_ref == "2026_BCD_121399_1"
    assert rec.value_inr == Decimal("9754441")
    assert rec.portal_url == f"{JH}?page=FrontEndTendersByOrganisation&service=page"
    assert result.warnings == []


async def test_unmatched_org_is_warning_not_error():
    pages = {"Home": EMPTY_HOME, "FrontEndTendersByOrganisation": fx("nic_org_list.html")}
    with respx.mock(assert_all_called=False) as router:
        router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            result = await NicFetcher("jharkhand", client, delay=0).fetch(
                WatchSpec(nic_orgs={"jharkhand": ["No Such Org"]}), {}
            )
    assert result.records == []
    assert result.warnings == ["jharkhand: organisation 'No Such Org' not found on the portal"]


async def test_captcha_page_raises():
    pages = {"Home": EMPTY_HOME, "FrontEndTendersByOrganisation": fx("nic_captcha.html")}
    with respx.mock(assert_all_called=False) as router:
        router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            with pytest.raises(CaptchaError):
                await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), {})


def test_maintenance_page_is_recognised_by_its_title():
    # NIC takes the portals down by redirecting every page to this notice (captured 2026-11-29).
    assert is_maintenance_page(fx("nic_maintenance.html"))
    # A working page that merely announces maintenance (home-page news) is not the notice.
    news = fx("nic_home.html").replace("</body>", "<marquee>Portal will be under maintenance on Sunday</marquee></body>")
    assert not is_maintenance_page(news)
    assert not is_maintenance_page(fx("nic_org_list.html"))


async def test_maintenance_page_stops_the_run_with_a_plain_message():
    pages = {"Home": fx("nic_maintenance.html"), "FrontEndTendersByOrganisation": fx("nic_maintenance.html")}
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            with pytest.raises(PortalDownError, match="^jharkhand: the portal is down for maintenance"):
                await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), {})
    assert route.call_count == 1  # stops at the first page instead of reading on


async def test_maintenance_during_detail_pages_stops_the_run():
    # A detail page that fails normally only skips that tender; maintenance means every page will fail.
    pages = {"Home": fx("nic_home.html"), "direct:Home": fx("nic_maintenance.html")}
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            with pytest.raises(PortalDownError):
                await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": []}), {})
    assert route.call_count == 2


async def test_http_error_raises_source_error():
    with respx.mock(assert_all_called=False) as router:
        router.route(host="jharkhandtenders.gov.in").respond(503)
        async with httpx.AsyncClient() as client:
            with pytest.raises(SourceError):
                await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}), {})


async def test_home_rows_followed_to_detail():
    pages = {
        "Home": fx("nic_home.html"),
        "FrontEndTendersByOrganisation": fx("nic_org_list.html"),
        "direct:Home": fx("nic_detail.html"),
    }
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(pages))
        async with httpx.AsyncClient() as client:
            result = await NicFetcher("jharkhand", client, delay=0).fetch(WatchSpec(nic_orgs={"jharkhand": []}), {})
    home_detail_calls = [c for c in route.calls if c.request.url.params.get("component") == "$DirectLink"]
    assert len(home_detail_calls) == 10
    # All ten mocked details return the same tender, so it is de-duplicated to one record.
    assert [r.portal_ref for r in result.records] == ["2026_BCD_121399_1"]


def test_unknown_portal_rejected():
    with pytest.raises(ValueError):
        NicFetcher("gem", httpx.AsyncClient(), delay=0)
