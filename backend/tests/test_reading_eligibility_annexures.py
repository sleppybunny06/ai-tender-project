from app.reading.annexures import extract_annexures
from app.reading.convert import PageText
from app.reading.eligibility import extract_eligibility
from tests.reading_fixtures import pages_from_fixture


def test_gem_eligibility():
    criteria = extract_eligibility(pages_from_fixture("gem_bid.txt"))
    assert [c.text for c in criteria] == [
        "Minimum average annual turnover (3 years): 50 Lakh (s)",
        "Past experience required: 3 Year (s)",
        "MSE exemption from experience and turnover: Yes",
    ]
    assert all(c.page == 1 for c in criteria)
    assert "Minimum Average Annual Turnover" in criteria[0].snippet and "50 Lakh (s)" in criteria[0].snippet


def test_nic_eligibility_items():
    criteria = extract_eligibility(pages_from_fixture("nic_nit.txt"))
    assert [c.text for c in criteria] == [
        "The bidder must have a valid GST registration.",
        "Average annual turnover of the last three financial years shall be at least Rs. 50 Lakh.",
        "The bidder must have completed at least one similar work of value 40% of the estimated cost in the last five years.",
    ]
    assert all(c.page == 2 for c in criteria)


def test_annexures_prefer_format_page_over_contents():
    annexures = extract_annexures(pages_from_fixture("nic_nit.txt"))
    assert [(a.title, a.page) for a in annexures] == [
        ("Annexure-A: Format of Bid Covering Letter", 4),
        ("Annexure-B: Affidavit regarding non-blacklisting", 5),
    ]
    assert annexures[0].snippet == "Annexure-A\nFormat of Bid Covering Letter"


def test_form_part_of_is_not_an_annexure():
    page = PageText(1, "Form a part of the bid documents.\nForms 1 to 3 shall be signed.\nThese forms form part of the contract.", "text")
    assert extract_annexures([page]) == []


def test_annexure_numbering_styles():
    pages = [
        PageText(1, "ANNEXURE – I\nUndertaking on letter head", "text"),
        PageText(2, "Appendix 2: Bank guarantee format", "text"),
        PageText(3, "Annexure No. 3 - Price bid", "text"),
    ]
    assert [a.title for a in extract_annexures(pages)] == [
        "Annexure-I: Undertaking on letter head",
        "Appendix-2: Bank guarantee format",
        "Annexure-3: Price bid",
    ]


def test_annexure_mentioned_later_in_body_takes_the_last_occurrence():
    pages = [
        PageText(1, "\n".join(["General terms"] * 8 + ["Proforma-C bank details of the bidder"]), "text"),
        PageText(2, "\n".join(["Special terms"] * 8 + ["Proforma-C: Bank details (to be filled)"]), "text"),
    ]
    assert [(a.title, a.page) for a in extract_annexures(pages)] == [("Proforma-C: Bank details (to be filled)", 2)]
