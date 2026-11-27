from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.reading.convert import PageText
from app.reading.fields import extract_fields
from app.reading.numbers import parse_datetime_ist, parse_days, parse_inr
from tests.reading_fixtures import pages_from_fixture

IST = ZoneInfo("Asia/Kolkata")


def by_key(hits):
    return {h.key: h for h in hits}


def test_parse_inr_indian_formats():
    assert parse_inr("₹ 1,95,100") == Decimal("195100")
    assert parse_inr("Rs. 50,000/-") == Decimal("50000")
    assert parse_inr("2.5 Lakh") == Decimal("250000")
    assert parse_inr("50 Lakh (s)") == Decimal("5000000")
    assert parse_inr("1.2 Crore") == Decimal("12000000")
    assert parse_inr("97,54,441.00") == Decimal("9754441.00")
    assert parse_inr("INR 3 lacs") == Decimal("300000")
    assert parse_inr("1.5 Cr.") == Decimal("15000000")
    assert parse_inr("NIL") is None


def test_parse_datetime_ist_formats():
    assert parse_datetime_ist("05-12-2026 15:00:00") == datetime(2026, 12, 5, 15, 0, tzinfo=IST)
    assert parse_datetime_ist("05-12-2026 15:00") == datetime(2026, 12, 5, 15, 0, tzinfo=IST)
    assert parse_datetime_ist("05/12/2026 03:00 PM") == datetime(2026, 12, 5, 15, 0, tzinfo=IST)
    assert parse_datetime_ist("01-Dec-2026 11:00 AM") == datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    assert parse_datetime_ist("12-12-2026 12:30 AM") == datetime(2026, 12, 12, 0, 30, tzinfo=IST)
    assert parse_datetime_ist("05.12.2026") == datetime(2026, 12, 5, 0, 0, tzinfo=IST)
    assert parse_datetime_ist("31-02-2026") is None
    assert parse_datetime_ist("no date here") is None


def test_parse_days():
    assert parse_days("120 (Days)") == 120
    assert parse_days("90") == 90
    assert parse_days("6 months") == 180
    assert parse_days("1 year") == 365
    assert parse_days("(Days) : 180") == 180
    assert parse_days("as per schedule") is None


def test_gem_fields():
    hits = by_key(extract_fields(pages_from_fixture("gem_bid.txt")))
    assert hits["closing_at"].value == datetime(2026, 12, 5, 15, 0, tzinfo=IST)
    assert hits["opening_at"].value == datetime(2026, 12, 5, 15, 30, tzinfo=IST)
    assert hits["bid_validity_days"].value == 120
    assert (hits["emd_inr"].value, hits["emd_inr"].page) == (Decimal("120000"), 2)
    assert (hits["value_inr"].value, hits["value_inr"].page) == (Decimal("6000000"), 2)
    assert hits["closing_at"].page == 1
    assert "tender_fee_inr" not in hits
    assert "work_period_days" not in hits


def test_nic_fields():
    hits = by_key(extract_fields(pages_from_fixture("nic_nit.txt")))
    assert hits["value_inr"].value == Decimal("9754441.00")
    assert hits["emd_inr"].value == Decimal("195100")
    assert hits["tender_fee_inr"].value == Decimal("10000")
    assert hits["bid_validity_days"].value == 90
    assert hits["work_period_days"].value == 180
    assert hits["closing_at"].value == datetime(2026, 12, 1, 11, 0, tzinfo=IST)
    assert hits["opening_at"].value == datetime(2026, 12, 2, 11, 30, tzinfo=IST)
    assert {h.page for h in hits.values()} == {1}


def test_snippet_is_the_matched_line_and_capped():
    nic = by_key(extract_fields(pages_from_fixture("nic_nit.txt")))
    assert nic["emd_inr"].snippet == "EMD Amount in ₹ : 1,95,100"
    gem = by_key(extract_fields(pages_from_fixture("gem_bid.txt")))
    assert "EMD Amount" in gem["emd_inr"].snippet and "1,20,000" in gem["emd_inr"].snippet
    long_line = "EMD Amount : Rs. 25,000 " + "payable through the portal only " * 20
    hit = by_key(extract_fields([PageText(1, long_line, "text")]))["emd_inr"]
    assert len(hit.snippet) <= 300
    assert "EMD Amount" in hit.snippet


def test_label_mid_sentence_is_not_a_value():
    page = PageText(1, "Similar work of value 40% of the estimated cost in the last 5 years.", "text")
    assert extract_fields([page]) == []


def test_earliest_page_wins():
    pages = [PageText(1, "EMD Amount : 10,000", "text"), PageText(2, "EMD Amount : 99,000", "text")]
    assert by_key(extract_fields(pages))["emd_inr"].value == Decimal("10000")


def test_next_line_is_used_only_when_the_label_line_is_empty():
    page = PageText(1, "Tender Fee Exemption Allowed : No\n2 copies to be kept\nEMD Amount in ₹ : 1,95,100\nBid Validity\nas per ATC", "text")
    hits = by_key(extract_fields([page]))
    assert "tender_fee_inr" not in hits
    assert hits["emd_inr"].value == Decimal("195100")
    assert "bid_validity_days" not in hits


def test_values_that_cannot_be_stored_are_ignored():
    page = PageText(1, "Tender Value : 2026123456789012\nBid Validity : 99999999999 days\nEMD Amount : 5,000", "text")
    hits = by_key(extract_fields([page]))
    assert set(hits) == {"emd_inr"}


def test_parse_datetime_hindi_time_of_day():
    assert parse_datetime_ist("11.12.2026 अपराहून 02:00 बजे") == datetime(2026, 12, 11, 14, 0, tzinfo=IST)
    assert parse_datetime_ist("09.12.2026 को अपराह्न 5:00 बजे तक") == datetime(2026, 12, 9, 17, 0, tzinfo=IST)
    assert parse_datetime_ist("09.12.2026 को अपराहन 500 aH तक") == datetime(2026, 12, 9, 17, 0, tzinfo=IST)
    assert parse_datetime_ist("09.12.2026 पूर्वाह्न 11:30") == datetime(2026, 12, 9, 11, 30, tzinfo=IST)


def test_closing_takes_the_end_of_a_date_range():
    page = PageText(1, "ई-निविदा प्राप्ति की तिथि एवं समय -दिनांक 25.11.2026 से दिनांक 09.12.2026 को अपराहन 5:00 बजे तक", "text")
    assert by_key(extract_fields([page]))["closing_at"].value == datetime(2026, 12, 9, 17, 0, tzinfo=IST)


def test_amounts_and_periods_in_prose_are_not_values():
    page = PageText(
        1,
        "Bid Security shall be furnished as Bank Guarantee valid for 45 days\n"
        "Tender Fee : 2% of tender value\n"
        "Completion Period : 6 (Six) Months\n"
        "Estimated Cost : Rs. 50 Lakh",
        "text",
    )
    hits = by_key(extract_fields([page]))
    assert "emd_inr" not in hits and "tender_fee_inr" not in hits
    assert hits["work_period_days"].value == 180
    assert hits["value_inr"].value == Decimal("5000000")


def test_period_units_in_words_and_hindi():
    assert parse_days("6 (Six) Months") == 180
    assert parse_days("Within 6 months from the date of order") == 180
    assert parse_days("06 माह") == 180
    assert parse_days("15 दिन") == 15
