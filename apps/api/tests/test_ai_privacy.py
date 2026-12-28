"""The company's PAN, GSTIN and bank account numbers never reach Claude (app/ai/privacy.py), while drafting keeps
working and final documents still print them. Every value here is fictional; Claude is a fake that records exactly
what would have been sent."""

import json
from types import SimpleNamespace

import pytest

from app.ai import client
from app.ai.privacy import ACCOUNT_TOKEN, OTHER_ACCOUNT, OTHER_PAN, PAN_TOKEN, Redactor, sanitize_content
from app.config import get_settings
from app.drafting.ai_blanks import AiBlank, AiBlanks
from app.drafting.ai_draft import AiFilledForm, AiFormAnalysis, AiFormField, fill_form_with_ai
from app.drafting.fill import BLANK, build_context, fill_template
from app.models import CompanyProfile
from tests.reading_fixtures import attach, make_pdf, make_tender
from tests.test_reading_checklist import library_doc
from tests.test_reading_pipeline import NIC_PAGES, read

PAN = "AAACZ9999Q"  # fictional
GSTIN = "20AAACZ9999Q1Z5"  # fictional, carries the PAN
ACCOUNT = "112233445566"  # fictional
DIRECTOR_PAN = "BBBPY8888R"  # fictional
OTHER = "CCCPX7777S"  # fictional, someone else's
PROFILE = dict(legal_name="Zeta Builders Pvt Ltd", registered_address="12 Main Road, Ranchi, Jharkhand", pan=PAN,
               gstin=GSTIN, bank_account_number=ACCOUNT, bank_ifsc="ZETA0123456", phone="9800000000")
SECRETS = (PAN, GSTIN, ACCOUNT, DIRECTOR_PAN, OTHER)


def squash(text: str) -> str:
    return "".join(c for c in text if c.isalnum()).upper()


def assert_clean(request: dict) -> str:
    """The whole serialised request: no protected value in any form (spaces and separators ignored)."""
    sent = json.dumps({k: v for k, v in request.items() if k in ("system", "messages")}, ensure_ascii=False, default=str)
    flat = squash(sent)
    for secret in SECRETS:
        assert squash(secret) not in flat, f"{secret} reached Claude"
    return sent


class FakeClaude:
    """Records each request; answers with the next prepared parsed answer."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kwargs):
        self.requests.append(kwargs)
        parsed = self.answers.pop(0)
        message = SimpleNamespace(stop_reason="end_turn", parsed_output=parsed, model="claude-opus-5-5", content=[],
                                  usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                                        cache_creation_input_tokens=0))

        class Stream:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get_final_message(self):
                return message

        return Stream()


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")


@pytest.fixture
async def profile(session, company):
    row = CompanyProfile(company_id=company.id, **PROFILE, directors=[{"name": "Y. Rao", "pan": DIRECTOR_PAN}])
    session.add(row)
    doc = await library_doc(session, company, "Cancelled cheque or bank letter", "Cheque")
    doc.facts = {"items": [{"key": "bank_account_number", "value": "1122 3344 5566", "page": 1, "quote": "A/c 1122 3344 5566"}]}
    await session.flush()
    return row


# --- the redactor -------------------------------------------------------------------------------


def test_known_numbers_are_replaced_in_any_spacing_and_others_are_redacted():
    r = Redactor(pans=[PAN], gstins=[GSTIN], accounts=[ACCOUNT])
    text = (f"PAN {PAN.lower()}, PAN: AAACZ 9999 Q, GSTIN {GSTIN}, A/c No. 1122-3344-5566, acct 112233445566, "
            f"other party {OTHER}, A/c No.: 9988 7766 5544 33")
    safe = r.redact(text)
    assert r.leaks(safe) == []
    for secret in SECRETS:
        assert squash(secret) not in squash(safe)
    assert safe.count(PAN_TOKEN) == 2 and "[[COMPANY_GSTIN]]" in safe and safe.count(ACCOUNT_TOKEN) == 2
    assert OTHER_PAN in safe and OTHER_ACCOUNT in safe
    assert r.resolve(f"PAN {PAN_TOKEN}, A/c {ACCOUNT_TOKEN}, theirs {OTHER_PAN}", BLANK) == f"PAN {PAN}, A/c {ACCOUNT}, theirs {BLANK}"


def test_ordinary_text_is_left_alone():
    r = Redactor(pans=[PAN], accounts=[ACCOUNT])
    text = "Tender No. 12/EE/2026-27, EMD Rs. 2,50,000, phone 9800000000, valid 90 days, IFSC ZETA0123456."
    assert r.redact(text) == text


def test_content_that_cannot_be_checked_is_refused():
    from app.ai.privacy import PrivacyError

    r = Redactor(pans=[PAN])
    with pytest.raises(PrivacyError):
        sanitize_content(r, [{"type": "image", "source": {"type": "base64", "data": "..."}}])
    with pytest.raises(PrivacyError):  # an underscore-separated copy the redactor can't match is still caught
        sanitize_content(r, [{"type": "text", "text": "PAN A_A_A_C_Z_9_9_9_9_Q"}])


# --- the shared request boundary ----------------------------------------------------------------


async def test_every_structured_request_is_sanitised_and_answers_resolved_locally(session, company, profile, ai_on, monkeypatch):
    fake = FakeClaude(AiFilledForm(title="Form", body=f"PAN: {PAN_TOKEN}\nA/c: {ACCOUNT_TOKEN}\nOther: {OTHER_PAN}", missing=[]))
    monkeypatch.setattr(client, "get_client", lambda: fake)
    async with client.ai_operation(session, "form_fill", company_id=company.id):
        answer = await client.structured(f"Company PAN is {PAN}.", [{"type": "text", "text": f"Account {ACCOUNT}, director {DIRECTOR_PAN}"}],
                                         AiFilledForm)
    assert_clean(fake.requests[0])
    assert answer.body == f"PAN: {PAN}\nA/c: {ACCOUNT}\nOther: {BLANK}"  # only the company's own tokens resolve


async def test_an_unsafe_request_is_never_sent(session, company, profile, ai_on, monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(client, "get_client", lambda: fake)
    async with client.ai_operation(session, "blank_fill", company_id=company.id):
        with pytest.raises(client.AiError, match="not sent"):
            await client.structured("x", [{"type": "document", "source": {"type": "base64", "data": "JVBER"}}], AiBlanks)
    assert fake.requests == []


# --- drafting -----------------------------------------------------------------------------------


async def _tender_with_secrets(session, store, company):
    """A read tender whose own text quotes the company's PAN and account number (as a filled form might)."""
    pages = [*NIC_PAGES[:-1], NIC_PAGES[-1] + f"\nBidder PAN: {PAN}  Bank A/c No. 1122 3344 5566  Other: {OTHER}"]
    tender = await make_tender(session, company, ref="privacy-1")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*pages))
    await read(session, store, tender)
    tender.bid_validity_days = None
    await session.commit()
    return tender


async def test_manual_blank_fill_sends_no_protected_number_and_fills_from_the_tender(
        fclient, session, store, company, profile, admin_user, auth_headers, ai_on, monkeypatch):
    tender = await _tender_with_secrets(session, store, company)
    headers = auth_headers(admin_user)
    body = f"# Mandate\n\nPAN {PAN}. Account {ACCOUNT}. Bid valid for {BLANK} days.\n\n[[signature]]"
    r = await fclient.post(f"/tenders/{tender.id}/bid-documents", headers=headers, json={"template_key": "bid_validity"})
    doc_id = r.json()["id"]
    await fclient.patch(f"/bid-documents/{doc_id}", headers=headers, json={"body": body})
    page = next(n for n, text in enumerate(NIC_PAGES, start=1) if "Bid Validity(Days) : 90" in text)
    fake = FakeClaude(AiBlanks(blanks=[AiBlank(n=1, value="90", source="tender", document_index=0, page=page, quote="Bid Validity(Days) : 90")]))
    monkeypatch.setattr(client, "get_client", lambda: fake)
    r = await fclient.post(f"/bid-documents/{doc_id}/fill-blanks", headers=headers)
    assert r.status_code == 200, r.text
    sent = assert_clean(fake.requests[0])
    assert "Zeta Builders Pvt Ltd" in sent and "Bid Validity(Days) : 90" in sent  # permitted facts and tender text go
    assert PAN_TOKEN in sent and ACCOUNT_TOKEN in sent
    filled = r.json()["body"]
    assert f"PAN {PAN}. Account {ACCOUNT}. Bid valid for 90 days." in filled  # the document keeps the real values


async def test_automatic_blank_fill_after_drafting_is_protected(session, store, company, profile, ai_on, monkeypatch):
    from app.drafting.routes import prepare_bid_documents

    tender = await _tender_with_secrets(session, store, company)
    answers = [AiBlanks(blanks=[]) for _ in range(20)]
    fake = FakeClaude(*answers)
    monkeypatch.setattr(client, "get_client", lambda: fake)
    created = await prepare_bid_documents(session, store, tender, None, fill_with_ai=True)
    assert created and fake.requests  # drafts were made and their blanks were asked for
    for request in fake.requests:
        assert_clean(request)


async def test_annexure_analysis_is_protected_and_keeps_permitted_facts(
        fclient, session, store, company, profile, admin_user, auth_headers, ai_on, monkeypatch):
    tender = await make_tender(session, company, ref="privacy-form")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    await read(session, store, tender)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")
    from tests.test_ai_brain import live

    form = next(i for i in await live(session, tender) if i.kind == "annexure")
    analysis = AiFormAnalysis(title="Annexure", instructions=[], declarations=[], fields=[
        AiFormField(field_id="1", question="PAN of the bidder", kind="company_fact", fact_refs=["ctx.company.pan"],
                    suggested_response=PAN_TOKEN, needs_reasoning=False, missing="", critical=False)])
    fake = FakeClaude(analysis)
    monkeypatch.setattr(client, "get_client", lambda: fake)
    r = await fclient.post(f"/tenders/{tender.id}/forms/{form.id}/analysis", headers=auth_headers(admin_user))
    assert r.status_code == 200, r.text
    sent = assert_clean(fake.requests[0])
    assert "Zeta Builders Pvt Ltd" in sent and "ctx.company.pan" in sent  # Claude can still point at the PAN
    (field,) = r.json()["fields"]
    assert field["suggested_response"] == PAN  # resolved locally, from the record


async def test_form_fill_gets_tokens_and_the_final_form_prints_the_real_values(session, company, profile, ai_on, monkeypatch):
    ctx = build_context(profile, None)
    form = "Annexure-B\nName of the bidder : ____\nPAN No. : ____\nBank account number : ____\nSignature"
    fake = FakeClaude(AiFilledForm(title="Annexure-B", body=f"# Annexure-B\n\nName of the bidder : Zeta Builders Pvt Ltd\n\nPAN No. : {PAN_TOKEN}\n\n"
                                        f"Bank account number : {ACCOUNT_TOKEN}\n\n[[signature]]", missing=[]))
    monkeypatch.setattr(client, "get_client", lambda: fake)
    async with client.ai_operation(session, "form_fill", company_id=company.id):
        filled = await fill_form_with_ai("Annexure-B", form, ctx)
    sent = assert_clean(fake.requests[0])
    assert "Zeta Builders Pvt Ltd" in sent
    assert f"PAN No. : {PAN}" in filled.body and f"Bank account number : {ACCOUNT}" in filled.body


def test_local_deterministic_filling_still_prints_protected_values():
    profile = CompanyProfile(**PROFILE)
    body, missing = fill_template("PAN {company.pan}; A/c {company.bank_account_number}; GSTIN {company.gstin}", build_context(profile, None))
    assert body == f"PAN {PAN}; A/c {ACCOUNT}; GSTIN {GSTIN}" and missing == []


# --- the assistant ------------------------------------------------------------------------------


async def test_chat_requests_are_sanitised_including_tool_results(monkeypatch):
    from app.ai import chat

    seen = []

    class Stream:
        def __init__(self, kwargs):
            seen.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def __aiter__(self):
            async def empty():
                return
                yield
            return empty()

        async def get_final_message(self):
            return SimpleNamespace(stop_reason="end_turn", content=[], model="claude-opus-5-5", usage=None)

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream(kw))))
    monkeypatch.setattr(chat, "get_client", lambda: fake)
    messages = [{"role": "user", "content": f"What is our PAN {PAN}?"},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": f"Page 1: A/c No. {ACCOUNT}"}]}]
    events = [e async for e in chat._loop(SimpleNamespace(), [{"type": "text", "text": "You help."}], messages, [],
                                          Redactor(pans=[PAN], accounts=[ACCOUNT]))]
    assert not [e for e in events if e["type"] == "error"]
    assert_clean(seen[0])
