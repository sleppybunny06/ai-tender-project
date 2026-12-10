"""Keyword matching (the NIC walk by keyword is tested in test_nic.py)."""

from sqlalchemy import select

from app.models import WatchItem
from sources.matching import DEFAULT_KEYWORDS, matches_any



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
