from sqlalchemy import select

from app.models import ActivityLog
from app.tenders.schemas import TenderIn
from app.tenders.service import upsert_tenders
from app.watchlist.routes import load_watchlist


async def test_add_list_delete_round_trip(client, session, member_user, auth_headers):
    h = auth_headers(member_user)
    resp = await client.post("/watchlist", headers=h, json={"kind": "keyword", "value": "  laptop  "})
    assert resp.status_code == 201
    item = resp.json()
    assert item["value"] == "laptop"
    assert [i["value"] for i in (await client.get("/watchlist", headers=h)).json()] == ["laptop"]
    assert (await client.delete(f"/watchlist/{item['id']}", headers=h)).status_code == 204
    assert (await client.get("/watchlist", headers=h)).json() == []
    actions = (await session.execute(select(ActivityLog.action))).scalars().all()
    assert "watchlist.added" in actions and "watchlist.removed" in actions


async def test_duplicate_409(client, member_user, auth_headers):
    h = auth_headers(member_user)
    assert (await client.post("/watchlist", headers=h, json={"kind": "keyword", "value": "laptop"})).status_code == 201
    assert (await client.post("/watchlist", headers=h, json={"kind": "keyword", "value": "laptop"})).status_code == 409


async def test_nic_org_requires_valid_portal_422(client, member_user, auth_headers):
    h = auth_headers(member_user)
    assert (await client.post("/watchlist", headers=h, json={"kind": "nic_org", "value": "BCD EinC"})).status_code == 422
    resp = await client.post("/watchlist", headers=h, json={"kind": "nic_org", "portal": "gem", "value": "BCD EinC"})
    assert resp.status_code == 422


async def test_empty_value_422(client, member_user, auth_headers):
    resp = await client.post("/watchlist", headers=auth_headers(member_user), json={"kind": "keyword", "value": "   "})
    assert resp.status_code == 422


async def test_watchlist_requires_login(client):
    assert (await client.get("/watchlist")).status_code == 401


async def test_load_watchlist_groups_by_kind_and_portal(client, session, company, member_user, auth_headers):
    h = auth_headers(member_user)
    for body in (
        {"kind": "keyword", "value": "laptop"},
        {"kind": "gem_category", "value": "Desktop Computers"},
        {"kind": "nic_org", "portal": "jharkhand", "value": "BCD EinC"},
        {"kind": "nic_org", "portal": "cppp", "value": "AIIMS New Delhi"},
        {"kind": "nic_org", "portal": "jharkhand", "value": "Birsa Agricultural University"},
    ):
        assert (await client.post("/watchlist", headers=h, json=body)).status_code == 201
    spec = await load_watchlist(session, company.id)
    assert spec.keywords == ["laptop"]
    assert spec.gem_categories == ["Desktop Computers"]
    assert sorted(spec.nic_orgs["jharkhand"]) == ["BCD EinC", "Birsa Agricultural University"]
    assert spec.nic_orgs["cppp"] == ["AIIMS New Delhi"]


async def test_load_watchlist_lists_organisations_of_stored_nic_tenders(session, company):
    # The portals' organisation list needs a captcha, so a keyword crawl reads the organisations seen before.
    await upsert_tenders(
        session,
        company.id,
        [
            TenderIn(portal="jharkhand", portal_ref="J1", title="a", organisation_chain="BCD EinC||BCD CE||BCD EE, KODERMA"),
            TenderIn(portal="jharkhand", portal_ref="J2", title="b", organisation_chain="BCD EinC||BCD CE"),
            TenderIn(portal="jharkhand", portal_ref="J3", title="c", organisation_chain="UDD Secretary"),
            TenderIn(portal="cppp", portal_ref="C1", title="d", organisation_chain="Food Corporation of India||Zone"),
            TenderIn(portal="gem", portal_ref="G1", title="e", organisation_chain="Ministry of Defence"),
            TenderIn(portal="jharkhand", portal_ref="J4", title="f"),
        ],
    )
    spec = await load_watchlist(session, company.id)
    assert spec.nic_known_orgs == {"cppp": ["Food Corporation of India"], "jharkhand": ["BCD EinC", "UDD Secretary"]}
