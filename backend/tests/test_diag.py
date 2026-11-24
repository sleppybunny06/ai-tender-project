import httpx
import pytest
import respx

from app.main import create_app

GEM_PAGE = "https://bidplus.gem.gov.in/all-bids"
GEM_DATA = "https://bidplus.gem.gov.in/all-bids-data"
CPPP_ORG = "https://eprocure.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page"
JH_ORG = "https://jharkhandtenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page"

GEM_HTML = "<script>data: {'payload': x, 'csrf_bd_gem_nk': 'abc123'}; url: 'all-bids-data'</script>"
NIC_HTML = "<a href='?page=FrontEndTendersByOrganisation&service=page'>Tenders by Organisation</a>"


@pytest.fixture
def diag_client(monkeypatch):
    monkeypatch.setenv("DIAG_TOKEN", "secret-diag")
    from app.config import get_settings

    get_settings.cache_clear()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    yield httpx.AsyncClient(transport=transport, base_url="http://test")
    get_settings.cache_clear()


def _mock_all_ok(router):
    router.get(GEM_PAGE).respond(200, text=GEM_HTML)
    router.post(GEM_DATA).respond(200, json={"code": 200, "response": {"response": {"numFound": 5, "docs": []}}})
    router.get(CPPP_ORG).respond(200, text=NIC_HTML)
    router.get(JH_ORG).respond(200, text=NIC_HTML)


async def test_health_ok(diag_client):
    resp = await diag_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_diag_requires_token(diag_client):
    resp = await diag_client.get("/diag/portals")
    assert resp.status_code == 401
    resp = await diag_client.get("/diag/portals", headers={"X-Diag-Token": "wrong"})
    assert resp.status_code == 401


async def test_diag_reports_each_portal(diag_client):
    with respx.mock(assert_all_called=False) as router:
        router.route(host="test").pass_through()
        _mock_all_ok(router)
        resp = await diag_client.get("/diag/portals", headers={"X-Diag-Token": "secret-diag"})
    assert resp.status_code == 200
    results = {r["portal"]: r for r in resp.json()}
    assert set(results) == {"gem", "gem_data", "cppp", "jharkhand"}
    for name in ("gem", "cppp", "jharkhand"):
        assert results[name]["ok"] is True
        assert results[name]["marker_found"] is True
        assert results[name]["status"] == 200
        assert results[name]["error"] is None
    assert results["gem_data"]["ok"] is True
    assert results["gem_data"]["marker_found"] is True


async def test_diag_reports_timeout(diag_client):
    with respx.mock(assert_all_called=False) as router:
        router.route(host="test").pass_through()
        router.get(GEM_PAGE).mock(side_effect=httpx.ConnectTimeout("timed out"))
        router.get(CPPP_ORG).respond(200, text=NIC_HTML)
        router.get(JH_ORG).respond(200, text=NIC_HTML)
        resp = await diag_client.get("/diag/portals", headers={"X-Diag-Token": "secret-diag"})
    results = {r["portal"]: r for r in resp.json()}
    assert results["gem"]["ok"] is False
    assert results["gem"]["error"]
    assert results["cppp"]["ok"] is True
    assert results["jharkhand"]["ok"] is True
