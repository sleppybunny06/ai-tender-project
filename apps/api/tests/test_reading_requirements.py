import re

import pytest

from app.library.routes import STARTER_DOC_TYPES
from app.reading.convert import PageText
from app.reading.requirements import DOC_TYPE_KEYWORDS, doc_type_for, extract_requirements, years_required
from app.reading.sections import list_items_under
from tests.reading_fixtures import pages_from_fixture


def test_gem_document_list():
    reqs = [r for r in extract_requirements(pages_from_fixture("gem_bid.txt")) if r.from_list]
    assert [r.text for r in reqs] == [
        "Experience Criteria", "Past Performance", "Bidder Turnover", "Certificate (Requested in ATC)",
        "OEM Authorization Certificate", "Additional Doc 1 (Requested in ATC)",
    ]
    assert [r.doc_type for r in reqs] == [
        "Experience certificate", "Experience certificate", "CA turnover certificate", "Other", "Other", "Other",
    ]
    assert all(r.page == 1 for r in reqs)
    assert all("Document required from seller" in r.snippet for r in reqs)
    assert not any("In case any bidder" in r.text for r in extract_requirements(pages_from_fixture("gem_bid.txt")))


def test_nic_document_section():
    reqs = extract_requirements(pages_from_fixture("nic_nit.txt"))
    listed = [r for r in reqs if r.from_list]
    assert [r.doc_type for r in listed] == [
        "GST certificate", "PAN card", "EPF registration", "CA turnover certificate", "Experience certificate",
        "No-blacklisting declaration", "Labour licence",
    ]
    assert listed[3].years_required == 3
    assert "Executive Engineer" in listed[4].text
    assert listed[4].text.startswith("Experience certificate of similar work")
    assert listed[4].years_required == 5
    assert all(r.page == 2 for r in listed)
    assert listed[0].text == "Scanned copy of GST registration certificate."
    assert listed[0].snippet == "1. Scanned copy of GST registration certificate."
    assert len(reqs) == 8  # the 7 listed and the Udyam mention on page 3


def test_mention_outside_list_is_marked():
    mentions = [r for r in extract_requirements(pages_from_fixture("nic_nit.txt")) if not r.from_list]
    assert len(mentions) == 1
    assert mentions[0].doc_type == "MSME/Udyam certificate"
    assert mentions[0].page == 3
    assert mentions[0].text == "The bidder shall also submit a copy of the Udyam registration, if claiming MSE benefits."


def test_unplaceable_requirement_is_other_not_dropped():
    assert doc_type_for("OEM Authorization Certificate") == "Other"
    reqs = extract_requirements(pages_from_fixture("gem_bid.txt"))
    assert any(r.text == "OEM Authorization Certificate" and r.doc_type == "Other" for r in reqs)


@pytest.mark.parametrize(
    ("text", "doc_type"),
    [
        ("Affidavit of non-blacklisting", "No-blacklisting declaration"),
        ("Self declaration that the firm is not debarred", "No-blacklisting declaration"),
        ("Power of Attorney in favour of the signatory", "Power of attorney"),
        ("Labour licence under CLRA", "Labour licence"),
        ("EPF registration certificate", "EPF registration"),
        ("ESIC registration", "ESI registration"),
        ("GSTIN certificate", "GST certificate"),
        ("Copy of PAN", "PAN card"),
        ("Udyam registration certificate", "MSME/Udyam certificate"),
        ("ISO 9001:2015 certificate", "ISO certificate"),
        ("Audited balance sheet for 3 years", "Audited balance sheet"),
        ("Turnover certificate from CA", "CA turnover certificate"),
        ("Completion certificate of similar works", "Experience certificate"),
        ("Copies of work orders", "Work order"),
        ("Certificate of incorporation", "Incorporation certificate"),
        ("OEM Authorization Certificate", "Other"),
        ("Company profile", "Other"),
    ],
)
def test_doc_type_for_table(text, doc_type):
    assert doc_type_for(text) == doc_type


def test_doc_types_are_library_types():
    assert {t for t, _ in DOC_TYPE_KEYWORDS} <= set(STARTER_DOC_TYPES)


def test_keyword_without_submit_verb_is_not_a_mention():
    assert extract_requirements([PageText(1, "All rates are inclusive of GST and other taxes.", "text")]) == []


def test_years_required_forms():
    assert years_required("for the last 3 years") == 3
    assert years_required("during the preceding five financial years") == 5
    assert years_required("turnover of 3 (three) years") == 3
    assert years_required("work done three years ago") is None


def test_list_continues_across_page_break_and_skips_page_numbers():
    pages = [
        PageText(1, "LIST OF DOCUMENTS\n1. GST certificate.\n2. Experience certificate of similar work", "text"),
        PageText(2, "Page 3 of 9\nissued by the client.\n3. PAN card.\nGENERAL TERMS\n4. Not an item.", "text"),
    ]
    items = list_items_under(pages, re.compile(r"list of documents", re.IGNORECASE))
    assert [(i.text, i.page) for i in items] == [
        ("GST certificate.", 1),
        ("Experience certificate of similar work issued by the client.", 1),
        ("PAN card.", 2),
    ]


def test_heading_in_contents_falls_through_to_the_real_section():
    pages = [
        PageText(1, "CONTENTS\nList of documents ........ 3\nINSTRUCTIONS TO BIDDERS", "text"),
        PageText(2, "LIST OF DOCUMENTS\n(a) Copy of PAN card\n(b) GST certificate", "text"),
    ]
    items = list_items_under(pages, re.compile(r"list of documents", re.IGNORECASE))
    assert [i.text for i in items] == ["Copy of PAN card", "GST certificate"]


def test_wrapped_items_from_pdf_text_stay_whole():
    page = PageText(
        1,
        "DOCUMENTS TO BE SUBMITTED\n"
        "1. Average annual turnover of the last three financial years shall be at least\n"
        "Rs. 50 Lakh.\n"
        "2. Affidavit that the firm has not been blacklisted by any department\n"
        "(Annexure-B).\n"
        "3. Copy of PAN card\n"
        "The tender shall be opened in public.\n",
        "text",
    )
    items = list_items_under([page], re.compile(r"documents to be submitted", re.IGNORECASE))
    assert [i.text for i in items] == [
        "Average annual turnover of the last three financial years shall be at least Rs. 50 Lakh.",
        "Affidavit that the firm has not been blacklisted by any department (Annexure-B).",
        "Copy of PAN card",
    ]


def test_bilingual_list_keeps_going_past_hindi_lines():
    page = PageText(
        1,
        "DOCUMENTS TO BE SUBMITTED\n1. Copy of PAN card.\nपैन कार्ड की प्रति।\n2. GST registration certificate.\n"
        "जीएसटी पंजीकरण प्रमाण पत्र।\n3. Valid labour licence.",
        "text",
    )
    items = list_items_under([page], re.compile(r"documents to be submitted", re.IGNORECASE))
    assert [i.text for i in items] == ["Copy of PAN card.", "GST registration certificate.", "Valid labour licence."]


def test_note_line_between_items_does_not_end_the_list():
    page = PageText(
        1,
        "ELIGIBILITY CRITERIA\n1. Valid GST registration.\nNote: JV is not allowed.\n"
        "2. Turnover of Rs. 50 Lakh in the last 3 years.\nThe tender shall be opened online.",
        "text",
    )
    items = list_items_under([page], re.compile(r"eligibility criteria", re.IGNORECASE))
    assert [i.text for i in items] == ["Valid GST registration.", "Turnover of Rs. 50 Lakh in the last 3 years."]
