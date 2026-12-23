"""Claude completes a draft's blanks; only values traced to the tender's pages or the company's records are kept."""

import pytest

from app.config import get_settings
from app.drafting import ai_blanks
from app.drafting.ai_blanks import AiBlank, AiBlanks, apply_answers, blank_contexts, live_fills, numbered
from app.drafting.fill import BLANK
from app.models import CompanyProfile
from app.reading.convert import PageText
from tests.reading_fixtures import attach, make_pdf, make_tender
from tests.test_reading_pipeline import NIC_PAGES, read

PAGES = [PageText(page=3, text="The bid shall remain valid for 120 days from the date of opening.", method="text")]
FILES = [("NIT.pdf", PAGES)]
CTX = {"company.legal_name": "Acme Infra Pvt Ltd", "place": "Ranchi"}
BODY = f"Our bid is valid for {BLANK} days. Signed at {BLANK} by {BLANK}."


def test_blanks_are_numbered_and_shown_in_context():
    assert numbered(BODY) == "Our bid is valid for [[BLANK 1]] days. Signed at [[BLANK 2]] by [[BLANK 3]]."
    assert blank_contexts(BODY)[0].startswith("Our bid is valid for ____ days.")


def test_only_traceable_answers_are_kept():
    answers = [
        AiBlank(n=1, value="120", source="tender", document_index=0, page=3, quote="remain valid for 120 days"),
        AiBlank(n=2, value="Ranchi", source="company", ref="ctx.place"),
        AiBlank(n=3, value="R. Kumar", source="none"),
    ]
    body, fills = apply_answers(BODY, answers, FILES, CTX, {})
    assert body == f"Our bid is valid for 120 days. Signed at Ranchi by {BLANK}."
    assert [f["value"] for f in fills] == ["120", "Ranchi"]
    assert fills[0]["source"] == {"kind": "tender", "file_name": "NIT.pdf", "page": 3, "quote": "remain valid for 120 days"}
    assert fills[1]["source"]["kind"] == "company" and fills[1]["source"]["ref"] == "ctx.place"
    assert "valid for ____ days" in fills[0]["context"]


@pytest.mark.parametrize("answer", [
    AiBlank(n=1, value="120", source="tender", document_index=0, page=4, quote="remain valid for 120 days"),  # wrong page
    AiBlank(n=1, value="120", source="tender", document_index=0, page=3, quote="valid for 180 days"),  # not on the page
    AiBlank(n=1, value="180", source="tender", document_index=0, page=3, quote="remain valid for 120 days"),  # invented figure
    AiBlank(n=1, value="120", source="tender", document_index=5, page=3, quote="remain valid for 120 days"),  # no such file
    AiBlank(n=1, value="120", source="company", ref="ctx.tender.bid_validity_days"),  # a record that isn't there
    AiBlank(n=1, value="  ", source="tender", document_index=0, page=3, quote="remain valid for 120 days"),  # empty
])
def test_untraceable_answers_leave_the_blank(answer):
    body, fills = apply_answers(BODY, [answer], FILES, CTX, {})
    assert body == BODY and fills == []


def test_a_fill_edited_away_is_no_longer_the_ais():
    fills = [{"value": "120"}, {"value": "Ranchi"}]
    assert live_fills("valid for 90 days, signed at Ranchi", fills) == [{"value": "Ranchi"}]


async def test_fill_blanks_route_fills_from_the_tender_and_edits_clear_the_mark(fclient, session, store, company, admin_user,
                                                                                outsider, auth_headers, monkeypatch):
    tender = await make_tender(session, company, ref="blanks-1")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    tender.bid_validity_days = None  # the reading missed it: the template leaves a blank
    session.add(CompanyProfile(company_id=company.id, legal_name="Acme Infra Pvt Ltd"))
    await session.commit()
    headers = auth_headers(admin_user)
    r = await fclient.post(f"/tenders/{tender.id}/bid-documents", headers=headers, json={"template_key": "bid_validity"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["blanks"] >= 1 and doc["ai_fills"] == []
    url = f"/bid-documents/{doc['id']}/fill-blanks"

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    assert (await fclient.post(url, headers=headers)).status_code == 503  # no AI: say so
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")

    page = next(n for n, text in enumerate(NIC_PAGES, start=1) if "Bid Validity(Days) : 90" in text)
    marked = numbered(doc["body"])
    n = marked[: marked.index("days from the last date")].count("[[BLANK")  # the validity blank's number
    seen = {}

    async def structured(system, content, schema, effort=None):
        seen["content"] = content
        return AiBlanks(blanks=[AiBlank(n=n, value="90", source="tender", document_index=0, page=page, quote="Bid Validity(Days) : 90")])

    monkeypatch.setattr(ai_blanks, "structured", structured)
    assert (await fclient.post(url, headers=auth_headers(outsider))).status_code == 404
    r = await fclient.post(url, headers=headers)
    assert r.status_code == 200, r.text
    filled = r.json()
    assert "valid for acceptance for 90 days" in filled["body"]
    assert filled["blanks"] == doc["blanks"] - 1
    (fill,) = filled["ai_fills"]
    assert fill["value"] == "90" and fill["source"]["file_name"] == "NIT.pdf" and fill["source"]["page"] == page
    assert "Bid Validity(Days) : 90" in seen["content"][1]["text"]  # Claude was given the tender's own pages

    r = await fclient.patch(f"/bid-documents/{doc['id']}", headers=headers,
                            json={"body": filled["body"].replace("for 90 days", "for 120 days")})
    assert r.json()["ai_fills"] == []  # the person changed it: no longer marked as the AI's
