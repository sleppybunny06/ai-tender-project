import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Tender, WatchItem


async def test_seeded_company_exists(company):
    assert company is not None
    assert company.name


async def test_tender_unique_per_portal_ref(session, company):
    session.add(Tender(company_id=company.id, portal="gem", portal_ref="GEM/2026/R/1", title="A"))
    await session.flush()
    session.add(Tender(company_id=company.id, portal="gem", portal_ref="GEM/2026/R/1", title="B"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_expected_documents_defaults_empty_list(session, company):
    t = Tender(company_id=company.id, portal="cppp", portal_ref="2026_X_1", title="T")
    session.add(t)
    await session.flush()
    await session.refresh(t)
    assert t.expected_documents == []
    assert t.status == "new"
    assert t.documents_changed is False


async def test_watch_item_unique(session, company):
    session.add(WatchItem(company_id=company.id, kind="keyword", portal=None, value="laptop"))
    await session.flush()
    session.add(WatchItem(company_id=company.id, kind="keyword", portal=None, value="laptop"))
    with pytest.raises(IntegrityError):
        await session.flush()
