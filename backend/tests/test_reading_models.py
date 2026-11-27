import pytest
from sqlalchemy.exc import IntegrityError

from app.models import FIELD_KEYS, DocumentText, ExtractedItem, StoredFile, Tender, TenderAnalysis

SHA = "c" * 64


def stored(company, sha=SHA):
    return StoredFile(company_id=company.id, sha256=sha, size=10, content_type="application/pdf", storage_key=f"blobs/{sha[:2]}/{sha}", original_name="NIT.pdf")


def tender(company, ref="m-read-1"):
    return Tender(company_id=company.id, portal="manual", portal_ref=ref, title="T", expected_documents=[], raw={})


async def test_document_text_unique_per_file(session, company):
    f = stored(company)
    session.add(f)
    await session.flush()
    session.add(DocumentText(company_id=company.id, stored_file_id=f.id, status="done"))
    await session.flush()
    session.add(DocumentText(company_id=company.id, stored_file_id=f.id, status="done"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_item_defaults(session, company):
    t = tender(company)
    session.add(t)
    await session.flush()
    item = ExtractedItem(company_id=company.id, tender_id=t.id, kind="eligibility", text="Valid GST registration", source="rule")
    session.add(item)
    await session.flush()
    await session.refresh(item)
    assert item.needs_review is False
    assert item.user_edited is False
    assert item.checklist_choice == "auto"
    assert item.removed_at is None
    assert item.superseded_at is None


async def test_analysis_defaults_queued(session, company):
    t = tender(company, "m-read-2")
    session.add(t)
    await session.flush()
    a = TenderAnalysis(company_id=company.id, tender_id=t.id, trigger="auto")
    session.add(a)
    await session.flush()
    await session.refresh(a)
    assert a.status == "queued"
    assert a.step is None
    assert a.started_at is None


def test_field_keys_are_tender_columns():
    for key in FIELD_KEYS:
        assert key in Tender.__table__.columns
