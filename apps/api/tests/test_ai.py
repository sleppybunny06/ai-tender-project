"""AI features with Claude faked: reading, chat agent loop, assessment, ranking."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.ai import assist, chat, reading
from app.ai.assist import Assessment, Ranking, Relevance
from app.ai.reading import AiCriterion, AiField, AiItem, AiReading, AiRisk, documents_content, parse_field, quote_found
from app.config import get_settings
from app.models import Job, Tender
from app.reading.convert import PageText
from tests.reading_fixtures import attach, make_pdf, make_tender
from tests.test_reading_pipeline import NIC_PAGES, live_items, read


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")


def test_quote_check_ignores_spacing_and_case():
    pages = [PageText(1, "EMD  Amount :\nRs. 1,95,100/-", "text")]
    assert quote_found("emd amount : rs. 1,95,100", pages, 1)
    assert not quote_found("emd amount : rs. 1,95,100", pages, 2)
    assert not quote_found("Rs. 9,99,999", pages, 1)


def test_field_values_parse_or_drop():
    assert parse_field("emd_inr", "1,95,100") == Decimal("195100")
    assert parse_field("emd_inr", "exempted") is None
    assert parse_field("closing_at", "2026-12-12T15:00:00").utcoffset().total_seconds() == 19800
    assert parse_field("work_period_days", "180") == 180
    assert parse_field("work_period_days", "-3") is None


def test_documents_are_cut_at_the_limit():
    files = [("a.pdf", [PageText(1, "x" * 50, "text"), PageText(2, "y" * 50, "text")])]
    text, cut = documents_content(files, 80)
    assert cut and 'page n="1"' in text and 'page n="2"' not in text
    assert documents_content(files, 10_000)[1] is False


def fake_reading() -> AiReading:
    return AiReading(
        summary="Road repair for PWD, ₹97.5 lakh, closes 1 Dec.",
        fields=[
            AiField(key="emd_inr", value="195100", document=0, page=1, quote="EMD Amount"),
            AiField(key="tender_fee_inr", value="5000", document=0, page=1, quote="not in the document"),
            AiField(key="value_inr", value="123", document=7, page=1, quote="EMD"),  # no such document: dropped
        ],
        eligibility=[AiCriterion(text="Average annual turnover of ₹50 lakh in the last 3 years", category="average_turnover",
                                 hard=True, amount_inr="5000000", period_years=3, project_count=0, document=0, page=1,
                                 quote="nowhere")],
        required_documents=[AiItem(text="Copy of PAN card", document=0, page=1, quote="EMD Amount")],
        annexures=[AiItem(text="Annexure-A: Bid form", document=0, page=1, quote="EMD Amount")],
        exemptions=[], findings=[], amendments=[], conflicts=[], missing_information=[],
        risks=[AiRisk(text="Site visit required before bidding", severity="medium", kind="other", document=-1, page=0, quote="")],
    )


async def test_ai_reading_replaces_rules_and_cites_pages(session, store, company, ai_on, monkeypatch):
    async def structured(system, content, schema, effort=None):
        assert schema is AiReading and 'name="NIT.pdf"' in content[0]["text"]
        return fake_reading()

    monkeypatch.setattr(reading, "structured", structured)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    analysis = await read(session, store, tender)

    assert analysis.status == "done" and "Read with AI." in analysis.message
    assert tender.ai["reading"]["summary"].startswith("Road repair")
    assert tender.ai["reading"]["risks"] == ["Site visit required before bidding"]
    items = await live_items(session, tender)
    emd = next(i for i in items if i.field_key == "emd_inr")
    assert (emd.source, emd.needs_review, emd.page) == ("ai", False, 1)
    assert tender.emd_inr == Decimal("195100")
    fee = next(i for i in items if i.field_key == "tender_fee_inr")
    assert fee.source == "ai" and fee.needs_review is True  # quote not on the page
    value = next(i for i in items if i.field_key == "value_inr")
    assert value.source == "rule"  # Claude's was dropped; the rules' fills the gap
    assert [i.text for i in items if i.kind == "eligibility"] == ["Average annual turnover of ₹50 lakh in the last 3 years"]
    assert next(i for i in items if i.kind == "eligibility").needs_review is True
    pan = next(i for i in items if i.kind == "required_document")
    assert (pan.doc_type, pan.needs_review) == ("PAN card", False)

    # Reading again supersedes Claude's items like the rules' items.
    await read(session, store, tender)
    assert len([i for i in await live_items(session, tender) if i.kind == "annexure"]) == 1


async def test_ai_failure_falls_back_to_rules(session, store, company, ai_on, monkeypatch):
    from app.ai.client import AiError

    async def failing(*args, **kwargs):
        raise AiError("Claude API error 529: overloaded")

    monkeypatch.setattr(reading, "structured", failing)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    analysis = await read(session, store, tender)
    assert analysis.status == "done" and "AI reading failed (Claude API error 529" in analysis.message
    assert all(i.source == "rule" for i in await live_items(session, tender))
    assert "reading" not in tender.ai


async def test_assessment_route_stores_result(fclient, session, company, admin_user, auth_headers, ai_on, monkeypatch):
    seen = {}

    async def structured(system, content, schema, effort=None):
        seen["content"] = content
        return Assessment(
            recommendation="REVIEW", fit_score=62, summary="Turnover unclear.", criteria=[], strengths=["Udyam registered"],
            missing_documents=["Turnover certificate"], questions_for_authority=[], next_steps=["Upload CA certificate"],
        )

    monkeypatch.setattr(assist, "structured", structured)
    tender = await make_tender(session, company, ref="assess-1")
    r = await fclient.post(f"/ai/tenders/{tender.id}/assessment", headers=auth_headers(admin_user))
    assert r.status_code == 200, r.text
    assert r.json()["assessment"]["verdict"] == "review"
    assert '"title": "Road work"' in seen["content"] and "bank_account_number" not in seen["content"]
    await session.refresh(tender)
    assert tender.ai["assessment"]["fit_score"] == 62
    got = await fclient.get(f"/ai/tenders/{tender.id}/assessment", headers=auth_headers(admin_user))
    assert got.json()["assessment"]["fit_score"] == 62


async def test_ai_routes_say_when_ai_is_off(fclient, session, company, admin_user, auth_headers):
    tender = await make_tender(session, company, ref="off-1")
    r = await fclient.post(f"/ai/tenders/{tender.id}/assessment", headers=auth_headers(admin_user))
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]
    status = await fclient.get("/ai/status", headers=auth_headers(admin_user))
    assert status.json()["enabled"] is False


async def test_assessment_is_company_scoped(fclient, session, company, outsider, auth_headers, ai_on):
    tender = await make_tender(session, company, ref="scope-1")
    r = await fclient.post(f"/ai/tenders/{tender.id}/assessment", headers=auth_headers(outsider))
    assert r.status_code == 404


async def test_new_tenders_are_ranked(session, company, ai_on, monkeypatch):
    from app.tenders.schemas import TenderIn
    from app.tenders.service import upsert_tenders

    await upsert_tenders(session, company.id, [
        TenderIn(portal="gem", portal_ref="r1", title="Supply of laptops"),
        TenderIn(portal="gem", portal_ref="r2", title="Construction of culvert"),
    ])
    jobs = list(await session.scalars(select(Job).where(Job.kind == assist.JOB_KIND_RANK)))
    assert len(jobs) == 1
    await upsert_tenders(session, company.id, [TenderIn(portal="gem", portal_ref="r3", title="Printer toner")])
    assert len(list(await session.scalars(select(Job).where(Job.kind == assist.JOB_KIND_RANK)))) == 1  # one waiting job

    async def structured(system, content, schema, effort=None):
        ids = [t["id"] for t in json.loads(content.split("<tenders>\n")[1].split("\n</tenders>")[0])]
        return Ranking(tenders=[Relevance(tender_id=i, score=90 - n * 10, reason="IT hardware") for n, i in enumerate(ids)])

    monkeypatch.setattr(assist, "structured", structured)
    assert await assist.rank_new_tenders(session, company.id) == 3
    assert await assist.rank_new_tenders(session, company.id) == 0
    tenders = list(await session.scalars(select(Tender).where(Tender.company_id == company.id, Tender.portal == "gem")))
    assert all(t.ai["relevance"]["reason"] == "IT hardware" for t in tenders)


async def test_tender_list_sorts_by_relevance(client, session, company, admin_user, auth_headers):
    for ref, score in (("a", 20), ("b", 95), ("c", None)):
        session.add(Tender(company_id=company.id, portal="gem", portal_ref=ref, title=ref, raw={},
                           ai={"relevance": {"score": score}} if score is not None else {}))
    await session.flush()
    r = await client.get("/tenders?sort=relevance&portal=gem", headers=auth_headers(admin_user))
    assert [t["title"] for t in r.json()["items"]] == ["b", "a", "c"]


# --- Chat agent loop --------------------------------------------------------------------------------


class FakeStream:
    def __init__(self, message):
        self.message = message

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def events():
            for block in self.message.content:
                if block.type == "text":
                    yield SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text=block.text))
        return events()

    async def get_final_message(self):
        return self.message


class FakeClient:
    """Answers each stream() call with the next scripted message, recording the requests."""

    def __init__(self, *messages):
        self.messages, self.requests = list(messages), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs["messages"], default=lambda o: o.__dict__)))
        return FakeStream(self.messages.pop(0))


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(id_, name, input_):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


async def test_chat_runs_tools_and_streams_answer(fclient, session, store, company, admin_user, auth_headers, ai_on, monkeypatch):
    tender = await make_tender(session, company, ref="chat-1", authority="PWD Ranchi")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    fake = FakeClient(
        SimpleNamespace(stop_reason="tool_use", content=[
            text("Looking."),
            tool_use("t1", "search_tenders", {"query": "Ranchi", "status": "any", "closing_within_days": 0, "order": "closing"}),
            tool_use("t2", "search_documents", {"tender_id": str(tender.id), "query": "EMD amount"}),
            tool_use("t3", "get_tender", {"tender_id": "not-an-id"}),
        ]),
        SimpleNamespace(stop_reason="end_turn", content=[text("EMD is ₹ 1,95,100 (NIT.pdf, p. 1).")]),
    )
    monkeypatch.setattr(chat, "get_client", lambda: fake)

    r = await fclient.post(
        "/ai/chat", headers=auth_headers(admin_user),
        json={"messages": [{"role": "user", "content": "What is the EMD?"}], "tender_id": str(tender.id)},
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["text", "tool", "tool", "tool", "text", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "text").endswith("(NIT.pdf, p. 1).")

    results = {r["tool_use_id"]: r for r in fake.requests[1][-1]["content"]}
    assert "PWD Ranchi" in results["t1"]["content"]
    assert '"page": 1' in results["t2"]["content"] and "195100" in results["t2"]["content"].replace(",", "")
    assert results["t3"]["is_error"] is True


async def test_chat_tools_cannot_see_other_companies(session, store, company, outsider):
    tender = await make_tender(session, company, ref="chat-2")
    tools = chat.Tools(session, store, outsider)
    with pytest.raises(LookupError):
        await tools.get_tender(str(tender.id))
    assert (await tools.search_tenders("", "any", 0, "closing"))["tenders"] == []


def test_chat_input_must_end_with_user():
    with pytest.raises(ValueError):
        chat.ChatIn(messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}])
