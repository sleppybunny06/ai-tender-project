"""Keyword matching: NIC portals are searched by topic across every organisation, not only watched ones."""

import httpx
import respx
from sqlalchemy import select

from app.models import WatchItem
from sources.base import WatchSpec
from sources.matching import DEFAULT_KEYWORDS, matches_any
from sources.nic import NicFetcher, parse_org_list, parse_org_tenders
from tests.test_nic import _portal, fx

ORGS = parse_org_list(fx("nic_org_list.html"))
ROWS = parse_org_tenders(fx("nic_org_tenders.html"))
HOSTEL_IDS = {r.tender_id for r in ROWS if "hostel" in r.title.lower()}


# --- matcher -----------------------------------------------------------------------------------


def test_matches_substring_case_insensitive():
    assert matches_any("Supply and Installation of LED Video Wall", ["video wall"])
    assert matches_any("SITC of Audio-Visual system", ["audio-visual"])
    assert not matches_any("Construction of boundary wall", ["video wall"])


def test_short_keywords_match_whole_words_only():
    assert matches_any("Supply of UPS 10 KVA", ["UPS"])
    assert not matches_any("Self help groups training", ["UPS"])
    assert matches_any("AMC of computers", ["AMC"])
    assert not matches_any("Dhamcha village road", ["AMC"])
    assert matches_any("Bulk SMS service", ["SMS"])


def test_hyphens_and_spaces_are_interchangeable():
    assert matches_any("Multi Function Printer A4", ["multi-function"])
    assert matches_any("Multi-function printer", ["multi function"])
    assert matches_any("Semi  skilled manpower", ["semi-skilled"])


def test_empty_keywords_match_nothing():
    assert not matches_any("anything", [])
    assert not matches_any("", ["software"])


def test_default_keywords_avoid_upgraded_primary_school_noise():
    title = "CONSTRUCTION OF BOUNDRY WALL AT UPS BARIYATU (Length-800 ft)"
    assert not matches_any(title, DEFAULT_KEYWORDS)
    assert matches_any("Supply of 10 KVA Online UPS for district office", DEFAULT_KEYWORDS)


def test_default_keywords_cover_the_company_categories():
    lowered = {k.lower() for k in DEFAULT_KEYWORDS}
    for expected in ("software", "website", "manpower", "erp", "empanelment", "sms", "photography", "computer", "audio visual"):
        assert expected in lowered


# --- NIC: walk every organisation when keywords are set ---------------------------------------


def _pages(home=None):
    return {
        "Home": home or "<html><table id='activeTenders'></table></html>",
        "FrontEndTendersByOrganisation": fx("nic_org_list.html"),
        "direct:FrontEndTendersByOrganisation": fx("nic_org_tenders.html"),
        "direct:FrontEndViewTender": fx("nic_detail.html"),
        "direct:Home": fx("nic_detail.html"),
    }


async def _run(watch, known=None, home=None):
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="jharkhandtenders.gov.in").mock(side_effect=_portal(_pages(home)))
        async with httpx.AsyncClient() as client:
            result = await NicFetcher("jharkhand", client, delay=0).fetch(watch, known or {})
    return result, route


def _calls(route, page, direct=True):
    return [
        c
        for c in route.calls
        if c.request.url.params.get("page") == page
        and (c.request.url.params.get("component") == "$DirectLink") == direct
    ]


async def test_keywords_walk_all_orgs_and_open_only_matching_tenders():
    result, route = await _run(WatchSpec(keywords=["hostel"]))
    assert len(_calls(route, "FrontEndTendersByOrganisation")) == len(ORGS)  # every organisation's list
    # Every org returns the same fixture list; the two hostel tenders are opened once each.
    assert len(_calls(route, "FrontEndViewTender")) == len(HOSTEL_IDS) == 2
    assert result.records  # detail fixture parsed into records


async def test_keyword_walk_skips_known_unchanged_tenders():
    known = {r.tender_id: r.closing_at for r in ROWS}
    result, route = await _run(WatchSpec(keywords=["hostel"]), known)
    assert _calls(route, "FrontEndViewTender") == []
    assert result.records == []


async def test_without_keywords_only_watched_orgs_are_walked():
    _, route = await _run(WatchSpec(nic_orgs={"jharkhand": ["BCD EinC"]}))
    assert len(_calls(route, "FrontEndTendersByOrganisation")) == 1


async def test_watched_org_still_takes_all_its_tenders_with_keywords():
    _, route = await _run(WatchSpec(keywords=["hostel"], nic_orgs={"jharkhand": ["BCD EinC"]}))
    assert len(_calls(route, "FrontEndViewTender")) == len(ROWS)


async def test_home_rows_filtered_by_keywords_when_present():
    _, route = await _run(WatchSpec(keywords=["public toilet"]), home=fx("nic_home.html"))
    assert len(_calls(route, "Home")) == 6  # six "Public Toilet" rows of ten
    _, route = await _run(WatchSpec(keywords=["software"]), home=fx("nic_home.html"))
    assert len(_calls(route, "Home")) == 0


async def test_recheck_reaches_tenders_in_unwatched_orgs_when_walking():
    target = ROWS[0]
    known = {r.tender_id: r.closing_at for r in ROWS}
    _, route = await _run(WatchSpec(keywords=["hostel"], recheck={"jharkhand": [target.tender_id]}), known)
    assert len(_calls(route, "FrontEndViewTender")) == 1


# --- seeding the company's keywords -----------------------------------------------------------


async def test_seed_keywords_is_idempotent(session, company):
    from app.cli import seed_keywords

    first = await seed_keywords(session, company.id)
    second = await seed_keywords(session, company.id)
    assert first == len(DEFAULT_KEYWORDS)
    assert second == 0
    stored = (await session.execute(select(WatchItem.value).where(WatchItem.kind == "keyword"))).scalars().all()
    assert sorted(stored) == sorted(DEFAULT_KEYWORDS)


def test_cli_has_seed_keywords_command():
    from app import cli

    assert "seed-keywords" in cli.build_parser().format_help()


def test_create_admin_prompts_for_hidden_password_when_not_given(monkeypatch):
    from app import cli

    answers = iter(["Strong-pass-123", "Strong-pass-123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    created = {}

    async def fake_create(email, name, password):
        created.update(email=email, name=name, password=password)
        return email

    monkeypatch.setattr(cli, "create_admin", fake_create)
    cli.main(["create-admin", "--email", "me@company.in", "--name", "Me"])
    assert created == {"email": "me@company.in", "name": "Me", "password": "Strong-pass-123"}


def test_create_admin_prompt_rejects_mismatch(monkeypatch):
    import pytest

    from app import cli

    answers = iter(["Strong-pass-123", "Other-pass-456"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit, match="did not match"):
        cli.main(["create-admin", "--email", "me@company.in", "--name", "Me"])
