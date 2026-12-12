"""Directors and past works read from Library documents become suggestions for the profile's lists."""

import uuid

from sqlalchemy import select

from app.library import reading as library_reading
from app.library.lists import director_merge_key, experience_merge_key, store_list_suggestions
from app.library.reading import run_library_reading
from app.models import LibraryDocument, ProfileListSuggestion
from tests.reading_fixtures import make_pdf

WORK_ORDER = """WORK ORDER
Order No. JUIDCO/2023/17 dated 10.04.2023
To: M/s Demo IT Solutions Pvt Ltd
Client: Jharkhand Urban Infrastructure Ltd
Work: Supply and installation of CCTV cameras at 40 junctions in Ranchi
Order value: Rs. 1,20,00,000/-
"""
COMPLETION = """COMPLETION CERTIFICATE
This is to certify that M/s Demo IT Solutions Pvt Ltd has completed the work under Order No. JUIDCO/2023/17
Supply and installation of CCTV cameras at 40 junctions in Ranchi, completed on 31.03.2024 to our satisfaction.
Value of work done: Rs. 1,18,50,000/-
"""


async def upload(fclient, headers, text: str, name: str, doc_type: str) -> dict:
    files = {"file": (name, make_pdf(text), "application/pdf")}
    r = await fclient.post("/library", headers=headers, files=files, data={"doc_type": doc_type})
    assert r.status_code == 201, r.text
    return r.json()


def work(**overrides) -> dict:
    entry = {
        "client": "Jharkhand Urban Infrastructure Ltd", "work": "Supply and installation of CCTV cameras",
        "order_no": "JUIDCO/2023/17", "order_date": "2023-04-10", "completion_date": None,
        "order_value_inr": "12000000", "completed_value_inr": None, "status": None, "page": 1, "quote": "JUIDCO/2023/17",
    }
    return {**entry, **overrides}


def test_merge_key_prefers_order_number():
    assert experience_merge_key({"order_no": "JUIDCO/2023/17", "client": "A"}) == experience_merge_key(
        {"order_no": " juidco / 2023 / 17 ", "client": "B"}
    )
    a = experience_merge_key({"client": "Ranchi  Municipal Corp", "work": "Road repair", "order_value_inr": "500000"})
    b = experience_merge_key({"client": "ranchi municipal corp", "work": "road repair", "order_value_inr": "500000"})
    assert a == b
    assert director_merge_key({"name": "A. Kumar", "din": "01234567"}) == director_merge_key({"name": "Anil Kumar", "din": "01234567"})
    assert director_merge_key({"name": "A.  Kumar"}) == director_merge_key({"name": "a. kumar"})


async def test_work_order_and_completion_certificate_merge(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    order = await session.get(LibraryDocument, uuid.UUID((await upload(fclient, h, WORK_ORDER, "wo.pdf", "Work order"))["id"]))
    done = await session.get(LibraryDocument, uuid.UUID((await upload(fclient, h, COMPLETION, "cc.pdf", "Experience certificate"))["id"]))
    assert await store_list_suggestions(session, order, [], [work()]) == 1
    await store_list_suggestions(session, done, [], [work(completion_date="2024-03-31", completed_value_inr="11850000", order_date=None)])
    await session.commit()
    rows = (await session.scalars(select(ProfileListSuggestion))).all()
    assert len(rows) == 1
    assert rows[0].data["completion_date"] == "2024-03-31" and rows[0].data["order_date"] == "2023-04-10"
    assert {s["library_document_id"] for s in rows[0].sources} == {str(order.id), str(done.id)}


async def test_dismissed_suggestion_stays_dismissed(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    order = await session.get(LibraryDocument, uuid.UUID((await upload(fclient, h, WORK_ORDER, "wo.pdf", "Work order"))["id"]))
    await store_list_suggestions(session, order, [], [work()])
    await session.commit()
    listed = (await fclient.get("/company/list-suggestions", headers=h)).json()
    assert len(listed) == 1 and listed[0]["kind"] == "experience"
    assert (await fclient.post(f"/company/list-suggestions/{listed[0]['id']}/dismiss", headers=h)).status_code == 204
    assert await store_list_suggestions(session, order, [], [work()]) == 0
    await session.commit()
    assert (await fclient.get("/company/list-suggestions", headers=h)).json() == []


async def test_accept_appends_to_profile(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    order = await session.get(LibraryDocument, uuid.UUID((await upload(fclient, h, WORK_ORDER, "wo.pdf", "Work order"))["id"]))
    await store_list_suggestions(session, order, [{"name": "A. Kumar", "designation": "Director", "din": "01234567", "page": 1, "quote": "x"}], [work()])
    await session.commit()
    listed = {s["kind"]: s for s in (await fclient.get("/company/list-suggestions", headers=h)).json()}
    r = await fclient.post(f"/company/list-suggestions/{listed['experience']['id']}/accept", headers=h)
    assert r.status_code == 200, r.text
    entry = r.json()["experience"][0]
    assert entry["order_no"] == "JUIDCO/2023/17" and entry["order_value_inr"] == "12000000"
    assert entry["sources"][0]["library_document_id"] == str(order.id)
    r = await fclient.post(f"/company/list-suggestions/{listed['director']['id']}/accept", headers=h)
    assert r.json()["directors"][0]["din"] == "01234567"
    # An accepted entry isn't offered again, and reading the document again doesn't re-offer it
    assert (await fclient.get("/company/list-suggestions", headers=h)).json() == []
    assert await store_list_suggestions(session, order, [], [work()]) == 0


async def test_other_company_cannot_accept(fclient, admin_user, outsider, auth_headers, session):
    order = await session.get(LibraryDocument, uuid.UUID((await upload(fclient, auth_headers(admin_user), WORK_ORDER, "wo.pdf", "Work order"))["id"]))
    await store_list_suggestions(session, order, [], [work()])
    await session.commit()
    row = (await session.scalars(select(ProfileListSuggestion))).one()
    assert (await fclient.post(f"/company/list-suggestions/{row.id}/accept", headers=auth_headers(outsider))).status_code == 404


async def test_ai_entry_without_quote_on_page_is_dropped(fclient, admin_user, auth_headers, session, store, monkeypatch):
    from app.library import ai_facts

    async def fake_structured(system, content, schema, effort=None):
        if schema is ai_facts.AiCompanyFacts:
            return schema(doc_type="Work order", values=[], turnover=[])
        return schema(
            directors=[],
            works=[
                {"client": "Jharkhand Urban Infrastructure Ltd", "work": "Supply and installation of CCTV cameras",
                 "order_no": "JUIDCO/2023/17", "order_date": "2023-04-10", "order_value_inr": "Rs. 1,20,00,000/-",
                 "page": 1, "quote": "Order No. JUIDCO/2023/17 dated 10.04.2023"},
                {"client": "Imaginary Client", "work": "Something never written", "order_no": "X/1",
                 "page": 1, "quote": "a sentence that is not in the document"},
            ],
        )

    monkeypatch.setattr(library_reading, "ai_enabled", lambda: True)
    monkeypatch.setattr(ai_facts, "structured", fake_structured)
    h = auth_headers(admin_user)
    doc = await upload(fclient, h, WORK_ORDER, "wo.pdf", "Work order")
    await run_library_reading(session, store, uuid.UUID(doc["id"]))
    listed = (await fclient.get("/company/list-suggestions", headers=h)).json()
    assert [s["data"]["order_no"] for s in listed] == ["JUIDCO/2023/17"]
    assert listed[0]["data"]["order_value_inr"] == "12000000"
    stored = await session.get(LibraryDocument, uuid.UUID(doc["id"]))
    assert "1 past work" in stored.read_message


async def test_new_doc_types_listed(client, admin_user, auth_headers):
    types = (await client.get("/library/types", headers=auth_headers(admin_user))).json()
    assert "Company profile" in types and "Director details" in types
    assert types.index("Director details") < types.index("Other")
