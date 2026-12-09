"""Real public tender documents, read end to end by the rules.

The expected values are what a person reads off each document. GeM PDFs wrap their bilingual
labels over two or three lines, and their Hindi comes out with stray Latin letters.
"""

from datetime import datetime
from decimal import Decimal
from functools import cache

import pytest

from app.reading.annexures import extract_annexures
from app.reading.convert import PageText, convert
from app.reading.eligibility import extract_eligibility
from app.reading.fields import extract_fields
from app.reading.numbers import IST
from app.reading.requirements import extract_requirements
from tests.reading_fixtures import FIXTURES


@cache
def pages(name: str) -> tuple[PageText, ...]:
    converted = convert((FIXTURES / name).read_bytes(), name)
    assert converted.unsupported is None
    return tuple(p for p in converted.pages if p.method == "text")


def fields(name: str) -> dict:
    return {h.key: h.value for h in extract_fields(list(pages(name)))}


SERVICE = "gem_10020063_service.pdf"  # GEM/2026/B/8147472, Department of Posts, social media agency
GOODS = "gem_10137874_goods.pdf"  # GEM/2026/B/8249960, Eastern Coalfields, HT bolts


def test_gem_service_values():
    assert fields(SERVICE) == {
        "closing_at": datetime(2026, 11, 12, 18, 0, tzinfo=IST),
        "opening_at": datetime(2026, 11, 13, 18, 0, tzinfo=IST),
        "bid_validity_days": 180,
        "value_inr": Decimal("750000"),
        "emd_inr": Decimal("22500"),
        "work_period_days": 365,
    }


def test_gem_goods_values():
    assert fields(GOODS) == {
        "closing_at": datetime(2026, 11, 28, 9, 0, tzinfo=IST),
        "opening_at": datetime(2026, 11, 29, 9, 0, tzinfo=IST),
        "bid_validity_days": 120,
        "value_inr": Decimal("474932"),
    }


def test_gem_service_required_documents():
    reqs = extract_requirements(list(pages(SERVICE)))
    listed = [(r.text, r.doc_type) for r in reqs if r.from_list]
    assert listed == [
        ("Experience Criteria", "Experience certificate"),
        ("Bidder Turnover", "CA turnover certificate"),
        ("Certificate (Requested in ATC)", "Other"),
    ]
    assert all(r.page == 2 for r in reqs if r.from_list)
    assert not any(r.text.startswith("Estimated Bid Value") for r in reqs)


def test_gem_goods_required_documents_include_the_atc_list():
    reqs = extract_requirements(list(pages(GOODS)))
    listed = [(r.text, r.doc_type) for r in reqs if r.from_list]
    assert listed == [
        ("Experience Criteria", "Experience certificate"),
        ("Certificate (Requested in ATC)", "Other"),
        ("OEM Authorization Certificate", "Other"),
        ("Additional Doc 1 (Requested in ATC)", "Other"),
        ("Compliance of BoQ specification and supporting document", "Other"),
        ("Copy of PAN Card.", "PAN card"),
        ("Copy of GSTIN.", "GST certificate"),
        ("Copy of Cancelled Cheque.", "Other"),
        ("Copy of EFT Mandate duly certified by Bank.", "Other"),
    ]
    pan = next(r for r in reqs if r.doc_type == "PAN card")
    assert pan.page == 19 and "Vendor Code Creation" not in pan.text


def test_gem_service_eligibility_from_labels_not_boilerplate():
    criteria = [c.text for c in extract_eligibility(list(pages(SERVICE)))]
    assert criteria == [
        "Minimum average annual turnover (3 years): 3 Lakh (s)",
        "Past experience required: 3 Year (s)",
        "Past experience of similar services required: Yes",
        "MSE exemption from experience and turnover: Yes | Complete",
        "Startup exemption from experience and turnover: Yes | Complete",
    ]


def test_gem_goods_eligibility():
    criteria = [c.text for c in extract_eligibility(list(pages(GOODS)))]
    assert criteria == [
        "MSE exemption from experience and turnover: Yes | Complete",
        "Startup exemption from experience and turnover: Yes | Complete",
    ]


@pytest.mark.parametrize("name", [SERVICE, GOODS])
def test_gem_bids_have_no_annexures(name):
    assert extract_annexures(list(pages(name))) == []


NOTICE_PDF = "jh_121588_notice_scanned.pdf"  # Jharkhand 2026_RDSPL_121588_1, a scanned Hindi NIT
NOTICE_OCR = "jh_121588_notice_ocr.txt"  # what Tesseract (eng+hin, in the image) reads from it


def test_scanned_notice_with_signature_stamp_goes_to_ocr():
    converted = convert((FIXTURES / NOTICE_PDF).read_bytes(), NOTICE_PDF)
    assert [p.method for p in converted.pages] == ["pending", "pending"]


def test_hindi_notice_dates_from_ocr_text():
    from tests.reading_fixtures import pages_from_fixture

    hits = {h.key: h.value for h in extract_fields(pages_from_fixture(NOTICE_OCR))}
    assert hits == {
        "closing_at": datetime(2026, 12, 9, 17, 0, tzinfo=IST),
        "opening_at": datetime(2026, 12, 11, 14, 0, tzinfo=IST),
    }
