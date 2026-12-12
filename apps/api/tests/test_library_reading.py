"""Reading the company's own documents and filling the company profile from them."""

import uuid
from datetime import date

from sqlalchemy import select

from app.jobs.runner import HANDLERS
from app.library import reading as library_reading
from app.library.facts import Fact, gstin_checksum_ok, read_facts, turnover_years
from app.library.reading import JOB_KIND_LIBRARY_READ, merge_facts, run_library_reading
from app.models import CompanyProfile, Job, LibraryDocument
from app.reading.convert import PageText
from tests.reading_fixtures import make_pdf

GSTIN = "27AAPFU0939F1ZV"  # a valid GSTIN (check character included)
GST_CERT = f"""Government of India
Form GST REG-06
[See Rule 10(1)]
Registration Certificate
Registration Number : {GSTIN}
1. Legal Name : M/S JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED
2. Trade Name, if any : JIS
3. Constitution of Business : One Person Company
4. Address of Principal Place of Business : 2nd Floor, Plot 14, Main Road
Ranchi, Jharkhand, 834001
5. Date of Liability : 01/04/2024
6. Period of Validity From 01/04/2024 To NA
7. Type of Registration : Regular
"""
UDYAM_CERT = """UDYAM REGISTRATION CERTIFICATE
UDYAM REGISTRATION NUMBER UDYAM-JH-20-0012345
NAME OF ENTERPRISE M/S JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED
TYPE OF ENTERPRISE Micro
DATE OF UDYAM REGISTRATION 12/05/2024
"""
INCORPORATION = """Certificate of Incorporation
I hereby certify that JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED is incorporated on this Twelfth day of
March Two thousand twenty-one under the Companies Act, 2013.
The Corporate Identity Number of the company is U72900JH2021OPC012345.
Registrar of Companies, Ranchi
"""
CHEQUE = """STATE BANK OF INDIA
Branch: Main Branch, Ranchi    IFSC: SBIN0001234
A/c No. 12345678901234
Account Holder Name: JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED
"""
CA_CERT = """TO WHOMSOEVER IT MAY CONCERN
We certify that the turnover of M/s Jharkhand IT Solutions (OPC) Private Limited as per audited accounts is:
Financial Year 2021-22 Rs. 45,20,000.00
Financial Year 2022-23 Rs. 1,12,50,000.00
FY 2023-2024 2.35 Crore
For ABC & Co., Chartered Accountants (FRN 012345C)
UDIN: 24123456BKABCD1234
"""
ISO = """CERTIFICATE OF REGISTRATION
This is to certify that the Quality Management System of Jharkhand IT Solutions conforms to ISO 9001:2015
Date of Issue: 15th August, 2024
Valid until: 14/08/2027
"""


def pages(*texts: str) -> list[PageText]:
    return [PageText(page=i, text=t, method="text") for i, t in enumerate(texts, start=1)]


def facts_of(*texts: str) -> dict[str, str]:
    return {f.key: f.value for f in read_facts(pages(*texts))}


# --- rules -------------------------------------------------------------------------------------


def test_gstin_check_character():
    assert gstin_checksum_ok(GSTIN)
    assert not gstin_checksum_ok(GSTIN[:-1] + "W")


def test_gst_certificate():
    f = facts_of(GST_CERT)
    assert f["doc_type"] == "GST certificate"
    assert f["gstin"] == GSTIN
    assert f["pan"] == "AAPFU0939F"  # characters 3-12 of the GSTIN
    assert f["legal_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"
    assert f["registered_address"] == "2nd Floor, Plot 14, Main Road, Ranchi, Jharkhand, 834001"
    assert f["valid_from"] == "2024-04-01"
    assert "valid_until" not in f  # "To NA": a GST registration doesn't expire


def test_a_misread_gstin_is_ignored():
    f = facts_of(GST_CERT.replace(GSTIN, GSTIN[:-1] + "W"))
    assert "gstin" not in f


def test_udyam_certificate():
    f = facts_of(UDYAM_CERT)
    assert f["doc_type"] == "MSME/Udyam certificate"
    assert f["udyam"] == "UDYAM-JH-20-0012345"
    assert f["legal_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"


def test_incorporation_certificate():
    f = facts_of(INCORPORATION)
    assert f["doc_type"] == "Incorporation certificate"
    assert f["cin"] == "U72900JH2021OPC012345"
    assert f["year_of_incorporation"] == "2021"
    assert f["legal_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"


def test_cancelled_cheque():
    f = facts_of(CHEQUE)
    assert f["bank_ifsc"] == "SBIN0001234"
    assert f["bank_account_number"] == "12345678901234"
    assert f["bank_account_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"


def test_ca_turnover_certificate():
    f = facts_of(CA_CERT)
    assert f["doc_type"] == "CA turnover certificate"
    assert f["turnover:2021-22"] == "4520000.00"
    assert f["turnover:2022-23"] == "11250000.00"
    assert f["turnover:2023-24"] == "23500000.00"


def test_turnover_lines_need_a_real_financial_year_and_amount():
    assert turnover_years("Serial 2021-23 Rs. 5,00,000") == []  # not consecutive years
    assert turnover_years("FY 2022-23 12%") == []  # not an amount


def test_iso_validity():
    f = facts_of(ISO)
    assert f["doc_type"] == "ISO certificate"
    assert f["valid_from"] == "2024-08-15"
    assert f["valid_until"] == "2027-08-14"


def test_rules_win_for_fixed_formats_and_claude_for_names():
    rules = [Fact("gstin", GSTIN, 1, "q"), Fact("legal_name", "JIS PVT LTD", 1, "q")]
    ai = [Fact("gstin", "27AAPFU0939F1ZX", 1, "q", "ai"), Fact("legal_name", "Jharkhand IT Solutions (OPC) Pvt Ltd", 1, "q", "ai")]
    merged = {f.key: f.value for f in merge_facts(rules, ai)}
    assert merged["gstin"] == GSTIN
    assert merged["legal_name"] == "Jharkhand IT Solutions (OPC) Pvt Ltd"


# --- the job and the profile -------------------------------------------------------------------


async def upload(fclient, headers, text: str, name: str, doc_type: str = "auto") -> dict:
    files = {"file": (name, make_pdf(text), "application/pdf")}
    r = await fclient.post("/library", headers=headers, files=files, data={"doc_type": doc_type})
    assert r.status_code == 201, r.text
    return r.json()


async def test_upload_queues_a_reading_and_detects_the_type(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    doc = await upload(fclient, h, GST_CERT, "gst.pdf")
    assert doc["doc_type"] == "Other" and doc["read_status"] == "queued"
    job = (await session.execute(select(Job).where(Job.kind == JOB_KIND_LIBRARY_READ))).scalars().one()
    assert job.payload == {"library_document_id": doc["id"]}
    assert JOB_KIND_LIBRARY_READ in HANDLERS

    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    listed = (await fclient.get("/library", headers=h)).json()[0]
    assert listed["read_status"] == "done"
    assert listed["doc_type"] == "GST certificate"
    assert listed["valid_from"] == "2024-04-01"
    assert "Filled" in listed["read_message"]
    assert {f["key"] for f in listed["facts"]} >= {"gstin", "pan", "legal_name"}

    profile = (await fclient.get("/company/profile", headers=h)).json()
    assert profile["gstin"] == GSTIN
    assert profile["pan"] == "AAPFU0939F"
    assert profile["legal_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"
    assert profile["filled_from"]["gstin"]["library_document_id"] == doc["id"]
    assert profile["filled_from"]["gstin"]["page"] == 1


async def test_profile_values_are_never_overwritten_but_offered(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    assert (await fclient.put("/company/profile", headers=h, json={"legal_name": "Typed By Hand Pvt Ltd"})).status_code == 200
    doc = await upload(fclient, h, GST_CERT, "gst.pdf", doc_type="GST certificate")
    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    profile = (await fclient.get("/company/profile", headers=h)).json()
    assert profile["legal_name"] == "Typed By Hand Pvt Ltd"
    assert profile["gstin"] == GSTIN  # empty fields are still filled

    suggestions = (await fclient.get("/company/profile/suggestions", headers=h)).json()
    name = next(s for s in suggestions if s["field"] == "legal_name")
    assert name["value"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"
    assert name["current"] == "Typed By Hand Pvt Ltd"
    assert not any(s["field"] == "gstin" for s in suggestions)  # already the same

    accepted = await fclient.post(
        "/company/profile/suggestions/accept", headers=h, json={"field": "legal_name", "library_document_id": doc["id"]}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["legal_name"] == "JHARKHAND IT SOLUTIONS (OPC) PRIVATE LIMITED"
    assert not any(s["field"] == "legal_name" for s in (await fclient.get("/company/profile/suggestions", headers=h)).json())


async def test_turnover_and_bank_details_fill_the_profile(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    for text, name in ((CA_CERT, "ca.pdf"), (CHEQUE, "cheque.pdf"), (INCORPORATION, "coi.pdf")):
        doc = await upload(fclient, h, text, name)
        await run_library_reading(session, store, uuid.UUID(doc["id"]))
    profile = (await fclient.get("/company/profile", headers=h)).json()
    assert [t["year"] for t in profile["turnover"]] == ["2023-24", "2022-23", "2021-22"]
    assert profile["turnover"][0]["amount_inr"] == "23500000.00"
    assert profile["bank_ifsc"] == "SBIN0001234"
    assert profile["bank_account_number"] == "12345678901234"
    assert profile["cin"] == "U72900JH2021OPC012345"
    assert profile["year_of_incorporation"] == 2021


async def test_claude_values_are_kept_only_with_a_quote_on_the_page(fclient, admin_user, auth_headers, session, store, monkeypatch):
    from app.library import ai_facts

    async def fake_structured(system, content, schema, effort=None):
        return schema(
            doc_type="GST certificate",
            values=[
                {"key": "signatory_name", "value": "Ramesh Kumar", "page": 1, "quote": "Legal Name : M/S JHARKHAND"},
                {"key": "phone", "value": "9876543210", "page": 1, "quote": "a sentence that is not in the document"},
            ],
            turnover=[],
        )

    monkeypatch.setattr(library_reading, "ai_enabled", lambda: True)
    monkeypatch.setattr(ai_facts, "structured", fake_structured)
    h = auth_headers(admin_user)
    doc = await upload(fclient, h, GST_CERT, "gst.pdf")
    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    profile = (await fclient.get("/company/profile", headers=h)).json()
    assert profile["signatory_name"] == "Ramesh Kumar"
    assert profile["phone"] is None  # its quote isn't on the page
    assert profile["filled_from"]["signatory_name"]["via"] == "ai"
    stored = await session.get(LibraryDocument, uuid.UUID(doc["id"]))
    assert stored.facts["ai"] is True


async def test_claude_failing_falls_back_to_the_rules(fclient, admin_user, auth_headers, session, store, monkeypatch):
    from app.ai.client import AiError
    from app.library import ai_facts

    async def broken(*args, **kwargs):
        raise AiError("Claude API could not be reached")

    monkeypatch.setattr(library_reading, "ai_enabled", lambda: True)
    monkeypatch.setattr(ai_facts, "structured", broken)
    h = auth_headers(admin_user)
    doc = await upload(fclient, h, GST_CERT, "gst.pdf")
    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    stored = await session.get(LibraryDocument, uuid.UUID(doc["id"]))
    assert stored.read_status == "done"
    assert "AI reading was skipped" in stored.read_message
    assert (await session.scalar(select(CompanyProfile.gstin))) == GSTIN


async def test_read_again_endpoint(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    doc = await upload(fclient, h, ISO, "iso.pdf", doc_type="ISO certificate")
    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    again = await fclient.post(f"/library/{doc['id']}/read", headers=h)
    assert again.status_code == 202
    assert again.json()["read_status"] == "queued"
    stored = await session.get(LibraryDocument, uuid.UUID(doc["id"]))
    assert stored.valid_until == date(2027, 8, 14)


async def test_a_file_that_cant_be_read_says_so(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    files = {"file": ("old.doc", b"\xd0\xcf\x11\xe0 old word file", "application/msword")}
    r = await fclient.post("/library", headers=h, files=files, data={"doc_type": "Other"})
    assert r.status_code == 201, r.text
    await run_library_reading(session, store, uuid.UUID(r.json()["id"]))
    stored = await session.get(LibraryDocument, uuid.UUID(r.json()["id"]))
    assert stored.read_status == "unsupported"
    assert stored.read_message


def test_the_first_mark_decides_the_type():
    epf = """EMPLOYEES' PROVIDENT FUND ORGANISATION
PROVIDENT FUND CODE NUMBER INTIMATION
Your establishment is registered. Copy to the Registrar of Companies.
Email: accounts@jis.example.in
"""
    f = facts_of(epf)
    assert f["doc_type"] == "EPF registration"
    assert f["email"] == "accounts@jis.example.in"


def test_a_certifiers_email_is_not_the_companys():
    f = facts_of(ISO + "Further clarification may be obtained from info@certifier.example.com\n")
    assert "email" not in f


async def test_a_better_document_replaces_what_the_app_filled_but_never_what_a_person_typed(fclient, admin_user, auth_headers, session, store):
    h = auth_headers(admin_user)
    epf = "EMPLOYEES' PROVIDENT FUND ORGANISATION\nEmail: director.personal@gmail.com\nName of Establishment: JIS PVT LTD\n"
    first = await upload(fclient, h, epf, "epf.pdf")
    await run_library_reading(session, store, uuid.UUID(first["id"]))
    assert (await fclient.get("/company/profile", headers=h)).json()["email"] == "director.personal@gmail.com"

    udyam = UDYAM_CERT + "EMAIL info@jis.example.in\n"
    second = await upload(fclient, h, udyam, "udyam.pdf")
    await run_library_reading(session, store, uuid.UUID(second["id"]))
    profile = (await fclient.get("/company/profile", headers=h)).json()
    assert profile["email"] == "info@jis.example.in"  # a company e-mail from a Udyam certificate wins
    assert profile["filled_from"]["email"]["doc_type"] == "MSME/Udyam certificate"

    # A person's own value stays, whatever document comes later.
    await fclient.put("/company/profile", headers=h, json={**{k: v for k, v in profile.items() if k in (
        "legal_name", "registered_address", "pan", "gstin", "cin", "udyam", "year_of_incorporation", "signatory_name",
        "signatory_designation", "phone", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name_branch")},
        "email": "tenders@jis.example.in"})
    third = await upload(fclient, h, GST_CERT + "Email: gst.contact@jis.example.in\n", "gst.pdf")
    await run_library_reading(session, store, uuid.UUID(third["id"]))
    assert (await fclient.get("/company/profile", headers=h)).json()["email"] == "tenders@jis.example.in"
