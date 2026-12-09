from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sources.parsing import parse_gem_datetime, parse_inr, parse_nic_datetime

IST = ZoneInfo("Asia/Kolkata")


def test_parse_inr_indian_grouping():
    assert parse_inr("97,54,441") == Decimal("9754441")


def test_parse_inr_rupee_sign_and_decimals():
    assert parse_inr("₹ 1,95,100.00") == Decimal("195100.00")
    assert parse_inr("Rs. 10,000") == Decimal("10000")


def test_parse_inr_blank_and_na():
    for value in ("NA", "N.A.", "", "-", "  ", None, "Nil"):
        assert parse_inr(value) is None, value


def test_parse_inr_zero():
    assert parse_inr("0.00") == Decimal("0.00")


def test_parse_inr_garbage_is_none():
    assert parse_inr("see document") is None


def test_parse_nic_datetime():
    assert parse_nic_datetime("01-Dec-2026 11:00 AM") == datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    assert parse_nic_datetime("30-Nov-2026 04:00 PM") == datetime(2026, 11, 30, 16, 0, tzinfo=IST)


def test_parse_nic_datetime_blank():
    assert parse_nic_datetime("NA") is None
    assert parse_nic_datetime("") is None
    assert parse_nic_datetime(None) is None
    assert parse_nic_datetime("not a date") is None


def test_parse_gem_datetime_z_is_ist_wall_clock():
    assert parse_gem_datetime("2026-11-26T18:00:00Z") == datetime(2026, 11, 26, 18, 0, tzinfo=IST)


def test_parse_gem_datetime_blank():
    assert parse_gem_datetime(None) is None
    assert parse_gem_datetime("") is None
    assert parse_gem_datetime("garbage") is None
