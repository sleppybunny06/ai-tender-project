import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select, update

from app.library.routes import STARTER_DOC_TYPES
from app.models import ActivityLog, LibraryDocument
from app.tenders.schemas import IST

PDF = b"%PDF-1.7\n" + b"g" * 100


def today() -> date:
    return datetime.now(IST).date()


async def add(c, headers, name="GST Certificate.pdf", content=PDF, **form):
    data = {"doc_type": "GST certificate", **{k: str(v) for k, v in form.items()}}
    return await c.post("/library", headers=headers, files={"file": (name, content, "application/pdf")}, data=data)


async def test_add_list_document(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    r = await add(fclient, h, valid_from="2026-04-01", valid_until="2031-03-31", year="2026-27", notes="original")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "GST certificate"
    assert doc["title"] == "GST Certificate"  # defaults to the filename stem
    assert doc["filename"] == "GST Certificate.pdf"
    assert doc["size"] == len(PDF)
    assert doc["valid_from"] == "2026-04-01" and doc["valid_until"] == "2031-03-31"
    assert doc["year"] == "2026-27" and doc["notes"] == "original"
    assert doc["expired"] is False and doc["expires_soon"] is False

    # The test session is one transaction, where now() never moves: backdate the first document
    # so "newest first" is decided by created_at, as it is across real requests.
    await session.execute(
        update(LibraryDocument).where(LibraryDocument.id == uuid.UUID(doc["id"])).values(created_at=datetime.now(IST) - timedelta(minutes=5))
    )
    second = (await add(fclient, h, name="PAN.pdf", content=PDF + b"2", doc_type="PAN card", title="Company PAN")).json()
    listed = (await fclient.get("/library", headers=h)).json()
    assert [d["id"] for d in listed] == [second["id"], doc["id"]]  # newest first
    only_pan = (await fclient.get("/library", params={"doc_type": "PAN card"}, headers=h)).json()
    assert [d["title"] for d in only_pan] == ["Company PAN"]
    assert (await session.execute(select(ActivityLog).where(ActivityLog.action == "library.added"))).scalars().all()

    # the stored file can be downloaded through the signed-URL endpoint
    url = await fclient.get(f"/files/{doc['stored_file_id']}/url", headers=h)
    assert url.status_code == 200


async def test_types_include_starter_and_custom(fclient, admin_user, auth_headers):
    h = auth_headers(admin_user)
    await add(fclient, h, doc_type="  Solvency certificate ")
    await add(fclient, h, content=PDF + b"b", doc_type="Bank guarantee format")
    types = (await fclient.get("/library/types", headers=h)).json()
    assert types[:3] == ["GST certificate", "PAN card", "Incorporation certificate"]
    starters = len(STARTER_DOC_TYPES)
    assert types[starters - 1] == "Other"
    assert {"Letterhead", "Signature", "Company seal"} <= set(types[:starters])  # images for bid documents
    assert types[starters:] == ["Bank guarantee format", "Solvency certificate"]
    assert len(types) == len(set(types))


async def test_validity_flags_expired_and_soon(fclient, admin_user, auth_headers):
    h = auth_headers(admin_user)
    cases = [
        (today() - timedelta(days=1), True, False),
        (today(), False, True),
        (today() + timedelta(days=30), False, True),
        (today() + timedelta(days=31), False, False),
    ]
    for i, (until, expired, soon) in enumerate(cases):
        doc = (await add(fclient, h, content=PDF + bytes([i]), valid_until=until.isoformat())).json()
        assert (doc["expired"], doc["expires_soon"]) == (expired, soon), until
    undated = (await add(fclient, h, content=PDF + b"u")).json()
    assert (undated["expired"], undated["expires_soon"]) == (False, False)


async def test_valid_until_before_from_422(fclient, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await add(fclient, h, valid_from="2026-05-01", valid_until="2026-04-30")
    assert r.status_code == 422
    assert (await add(fclient, h, valid_until="31/03/2027")).status_code == 422
    assert (await add(fclient, h, doc_type="   ")).status_code == 422
    assert (await add(fclient, h, doc_type="x" * 101)).status_code == 422
    ok = await add(fclient, h, valid_from="", valid_until="")  # empty form fields mean "no date"
    assert ok.status_code == 201 and ok.json()["valid_from"] is None


async def test_zip_rejected_in_library(fclient, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await add(fclient, h, name="certs.zip", content=b"PK\x03\x04")
    assert r.status_code == 415
    assert "one at a time" in r.json()["detail"]
    assert (await add(fclient, h, name="tool.exe", content=b"MZ")).status_code == 415


async def test_patch_updates_fields(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    doc = (await add(fclient, h, valid_from="2026-04-01")).json()
    r = await fclient.patch(
        f"/library/{doc['id']}", headers=h,
        json={"title": "GSTIN certificate", "valid_until": "2027-03-31", "notes": "renewed", "doc_type": "Other"},
    )
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["title"], got["valid_until"], got["notes"], got["doc_type"]) == ("GSTIN certificate", "2027-03-31", "renewed", "Other")
    assert got["valid_from"] == "2026-04-01"  # untouched
    bad = await fclient.patch(f"/library/{doc['id']}", headers=h, json={"valid_until": "2026-01-01"})
    assert bad.status_code == 422
    cleared = await fclient.patch(f"/library/{doc['id']}", headers=h, json={"valid_until": None})
    assert cleared.json()["valid_until"] is None
    # what the edit form sends for empty optional fields
    blanks = await fclient.patch(f"/library/{doc['id']}", headers=h, json={"year": None, "notes": None, "valid_from": None})
    assert blanks.status_code == 200, blanks.text
    assert (blanks.json()["year"], blanks.json()["notes"]) == (None, None)
    assert (await fclient.patch(f"/library/{doc['id']}", headers=h, json={"year": "y" * 21})).status_code == 422
    assert (await session.execute(select(ActivityLog).where(ActivityLog.action == "library.updated"))).scalars().all()


async def test_delete_is_soft(fclient, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    doc = (await add(fclient, h)).json()
    assert (await fclient.delete(f"/library/{doc['id']}", headers=h)).status_code == 204
    assert (await fclient.get("/library", headers=h)).json() == []
    row = await session.get(LibraryDocument, uuid.UUID(doc["id"]))
    await session.refresh(row)
    assert row.removed_at is not None
    assert (await fclient.delete(f"/library/{doc['id']}", headers=h)).status_code == 404
    assert (await fclient.patch(f"/library/{doc['id']}", headers=h, json={"title": "x"})).status_code == 404
    assert (await session.execute(select(ActivityLog).where(ActivityLog.action == "library.removed"))).scalars().all()


async def test_other_company_document_404(fclient, admin_user, auth_headers, outsider):
    doc = (await add(fclient, auth_headers(admin_user))).json()
    h = auth_headers(outsider)
    assert (await fclient.get("/library", headers=h)).json() == []
    assert (await fclient.patch(f"/library/{doc['id']}", headers=h, json={"title": "x"})).status_code == 404
    assert (await fclient.delete(f"/library/{doc['id']}", headers=h)).status_code == 404
    assert (await fclient.get(f"/files/{doc['stored_file_id']}/url", headers=h)).status_code == 404
