import pytest
from sqlalchemy.exc import IntegrityError

from app.models import CompanyProfile, StoredFile, Tender, TenderFile

SHA = "a" * 64


def stored(company, sha=SHA):
    return StoredFile(company_id=company.id, sha256=sha, size=10, content_type="application/pdf", storage_key=f"blobs/{sha[:2]}/{sha}", original_name="NIT.pdf")


async def test_stored_file_unique_per_company_sha(session, company):
    session.add(stored(company))
    await session.flush()
    session.add(stored(company))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_tender_file_defaults_not_removed(session, company):
    t = Tender(company_id=company.id, portal="manual", portal_ref="m-1", title="T", expected_documents=[], raw={})
    f = stored(company, "b" * 64)
    session.add_all([t, f])
    await session.flush()
    tf = TenderFile(company_id=company.id, tender_id=t.id, stored_file_id=f.id, filename="NIT.pdf", kind="tender_document")
    session.add(tf)
    await session.flush()
    await session.refresh(tf)
    assert tf.removed_at is None
    assert tf.kind == "tender_document"


async def test_company_profile_one_per_company(session, company):
    session.add(CompanyProfile(company_id=company.id))
    await session.flush()
    session.add(CompanyProfile(company_id=company.id))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_profile_turnover_defaults_empty_list(session, company):
    p = CompanyProfile(company_id=company.id)
    session.add(p)
    await session.flush()
    await session.refresh(p)
    assert p.turnover == []
    assert p.extras == {}
