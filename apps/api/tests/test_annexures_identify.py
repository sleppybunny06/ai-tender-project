"""Reading an annexure and identifying its fields, tables, declarations, attachments and signature spots."""

import uuid

from sqlalchemy import select

from app.annexures import identify, steps
from app.annexures.identify import carry_over_edits, identify_with_rules, keep_grounded, run_identify
from app.annexures.read import annexure_pages, run_read
from app.models import Annexure, Job
from app.reading.convert import PageText
from tests.reading_fixtures import make_pdf

FORM = """ANNEXURE-C
FORMAT OF BIDDER'S PARTICULARS
1. Name of the Bidder : ____________
2. GST No. : ____________
3. Details of similar works completed in the last 7 years, each above Rs 50 lakh:
| S.No | Name of client | Name of work | Order value | Date of completion |
4. I/We hereby declare that the information given above is true and correct.
Enclose self-attested copy of GST registration certificate.
Signature of authorised signatory with seal
Date: ________ Place: ________
"""


def page(text: str, n: int = 1) -> PageText:
    return PageText(page=n, text=text, method="text")


async def new_annexure(fclient, headers, session, data: bytes, name="annexure.pdf") -> Annexure:
    r = await fclient.post("/annexures", headers=headers, files={"file": (name, data, "application/pdf")})
    assert r.status_code == 201, r.text
    return await session.get(Annexure, uuid.UUID(r.json()["id"]))


def test_rules_find_each_kind():
    items = identify_with_rules([page(FORM)])
    kinds = {i["kind"] for i in items}
    assert kinds == {"field", "table", "declaration", "attachment", "signature"}
    fields = [i["label"] for i in items if i["kind"] == "field"]
    assert "Name of the Bidder" in fields and "GST No." in fields
    table = next(i for i in items if i["kind"] == "table")
    assert table["columns"] == ["S.No", "Name of client", "Name of work", "Order value", "Date of completion"]
    assert table["asks_for"] == "experience"
    attachment = next(i for i in items if i["kind"] == "attachment")
    assert attachment["doc_type"] == "GST certificate"
    signature = next(i for i in items if i["kind"] == "signature")
    assert {"sign", "seal", "date", "place"} <= set(signature["parts"])
    assert all(i["quote"] and i["page"] == 1 and i["id"] for i in items)


def test_hallucinated_item_is_dropped():
    items = identify_with_rules([page(FORM)])
    fake = {**items[0], "id": "fake", "quote": "Name of the authorised dealer : ____"}
    kept, dropped = keep_grounded(items + [fake], [page(FORM)])
    assert dropped == 1 and "fake" not in {i["id"] for i in kept} and len(kept) == len(items)


async def test_ai_items_used_when_enabled(fclient, admin_user, auth_headers, session, store, monkeypatch):
    async def fake_structured(system, content, schema, effort=None):
        return schema(items=[
            {"kind": "field", "label": "Name of the Bidder", "quote": "Name of the Bidder : ____________", "page": 1},
            {"kind": "table", "label": "Similar works", "quote": "| S.No | Name of client | Name of work | Order value | Date of completion |",
             "page": 1, "columns": ["S.No", "Name of client", "Name of work", "Order value", "Date of completion"],
             "asks_for": "experience", "conditions": "completed in the last 7 years, each above Rs 50 lakh"},
            {"kind": "field", "label": "PAN", "quote": "PAN of the bidder : ____", "page": 1},  # not on the page
        ])

    monkeypatch.setattr(identify, "ai_enabled", lambda: True)
    monkeypatch.setattr(identify, "structured", fake_structured)
    a = await new_annexure(fclient, auth_headers(admin_user), session, make_pdf(FORM))
    await run_read(session, store, a)
    message = await run_identify(session, store, a)
    assert a.reading_mode == "ai"
    assert [i["label"] for i in a.items] == ["Name of the Bidder", "Similar works"]
    assert a.items[1]["conditions"].startswith("completed in the last 7 years")
    assert a.steps["identify"]["dropped"] == 1
    assert "1 field" in message and "1 table" in message


async def test_ai_off_uses_rules_and_marks_basic(fclient, admin_user, auth_headers, session, store, monkeypatch):
    monkeypatch.setattr(identify, "ai_enabled", lambda: False)
    a = await new_annexure(fclient, auth_headers(admin_user), session, make_pdf(FORM))
    await run_read(session, store, a)
    await run_identify(session, store, a)
    assert a.reading_mode == "basic" and {i["kind"] for i in a.items} >= {"field", "table", "signature"}
    assert all(i["state"] == "pending" for i in a.items)


async def test_annexure_without_text_needs_attention(fclient, admin_user, auth_headers, session, store):
    a = await new_annexure(fclient, auth_headers(admin_user), session, make_pdf(""))
    await run_read(session, store, a)
    assert a.steps["read"]["state"] == "attention"
    assert a.steps["read"]["message"] == "No text could be read from this file."


async def test_upload_with_three_annexures_splits(fclient, admin_user, auth_headers, session, store):
    pdf = make_pdf(
        "ANNEXURE-A\nCOVERING LETTER\nName of the Bidder : ______",
        "ANNEXURE-B\nUNDERTAKING\nI/We hereby undertake that we are not blacklisted.",
        "ANNEXURE-C\nBIDDER'S PARTICULARS\nGST No. : ______",
    )
    a = await new_annexure(fclient, auth_headers(admin_user), session, pdf, name="annexures.pdf")
    message = await run_read(session, store, a)
    await session.commit()
    children = (await session.scalars(select(Annexure).where(Annexure.parent_id == a.id).order_by(Annexure.page_from))).all()
    assert [(c.title, c.page_from, c.page_to) for c in children] == [
        ("Annexure-A: COVERING LETTER", 1, 1), ("Annexure-B: UNDERTAKING", 2, 2), ("Annexure-C: BIDDER'S PARTICULARS", 3, 3),
    ]
    assert message == "Split into 3 annexures."
    assert all(steps.state(a, s) == "done" for s in steps.STEPS[1:])
    jobs = (await session.scalars(select(Job).where(Job.kind == "annexure_process"))).all()
    assert {j.payload["annexure_id"] for j in jobs} >= {str(c.id) for c in children}
    pages_b = await annexure_pages(session, store, children[1])
    assert [p.page for p in pages_b] == [2] and "UNDERTAKING" in pages_b[0].text


def test_edits_survive_reidentify():
    old = identify_with_rules([page(FORM)])
    gst = next(i for i in old if i["label"] == "GST No.")
    gst.update(value="27AAPFU0939F1ZV", state="matched", source={"type": "person"}, edited_by_person=True)
    new = identify_with_rules([page(FORM)])
    merged, orphans = carry_over_edits(old, new)
    again = next(i for i in merged if i["label"] == "GST No.")
    assert again["value"] == "27AAPFU0939F1ZV" and again["edited_by_person"] and orphans == []


def test_unmatched_edit_becomes_orphan():
    old = identify_with_rules([page(FORM)])
    gst = next(i for i in old if i["label"] == "GST No.")
    gst.update(value="27AAPFU0939F1ZV", edited_by_person=True)
    new = identify_with_rules([page(FORM.replace("2. GST No. : ____________\n", ""))])
    merged, orphans = carry_over_edits(old, new)
    assert all(i["label"] != "GST No." for i in merged)
    assert orphans == [{"label": "GST No.", "kind": "field", "value": "27AAPFU0939F1ZV", "quote": gst["quote"]}]


def test_job_loads_every_step_module():
    from app.annexures.jobs import AFTER_STEP, STEP_RUNNERS, load_step_modules
    from app.annexures.steps import STEPS

    load_step_modules()
    assert set(STEPS) <= set(STEP_RUNNERS)  # every step has its runner
    assert AFTER_STEP  # and the checker runs after each


def test_form_pages_stop_at_the_next_form():
    from app.annexures.read import form_pages

    pages = [page(f"p{n}", n) for n in range(1, 8)]
    assert [p.page for p in form_pages(pages, 2, 4)] == [2, 3]
    assert [p.page for p in form_pages(pages, 2, None)] == [2, 3, 4]


def test_caption_before_table_is_not_a_field():
    items = identify_with_rules([page("3. Details of similar works:\n| S.No | Name of client |\nGST No. : ____")])
    assert [(i["kind"], i["label"]) for i in items] == [("table", "3. Details of similar works"), ("field", "GST No.")]


def test_wrapped_table_caption_is_joined():
    text = "2. GSTIN : ____\nGeneral note for bidders\n3. Details of similar works completed in the last 7 years, each above Rs 50\nlakh:\n| S.No | Name of client |"
    table = next(i for i in identify_with_rules([page(text)]) if i["kind"] == "table")
    assert table["label"] == "3. Details of similar works completed in the last 7 years, each above Rs 50 lakh"
    assert table["conditions"].endswith("above Rs 50 lakh:")
