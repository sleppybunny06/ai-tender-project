import json

import httpx
import pytest
import respx

from app.files.store import FileStoreError, LocalFileStore, SupabaseFileStore, blob_key, build_file_store

BASE = "https://ref.supabase.co"
KEY = "sb_secret_TESTKEY_should_never_appear"
SHA = "ab" + "c" * 62


def supa(client=None):
    return SupabaseFileStore(BASE, KEY, "tender-files", client=client)


async def test_local_put_get_exists_roundtrip(tmp_path):
    store = LocalFileStore(tmp_path)
    key = blob_key(SHA)
    assert await store.exists(key) is False
    await store.put(key, b"%PDF-1.7 data", "application/pdf")
    assert await store.exists(key) is True
    assert await store.get(key) == b"%PDF-1.7 data"
    await store.put(key, b"%PDF-1.7 data", "application/pdf")  # idempotent
    assert (await store.signed_url(key, "NIT.pdf", 300)).startswith("file://")


def test_blob_key_layout():
    assert blob_key(SHA) == f"blobs/ab/{SHA}"


async def test_supabase_put_sends_upsert_and_auth():
    with respx.mock() as router:
        route = router.post(f"{BASE}/storage/v1/object/tender-files/blobs/ab/{SHA}").respond(200, json={"Key": "x"})
        async with httpx.AsyncClient() as client:
            await supa(client).put(blob_key(SHA), b"bytes", "application/pdf")
    req = route.calls[0].request
    assert req.headers["x-upsert"] == "true"
    assert req.headers["apikey"] == KEY
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert req.headers["content-type"] == "application/pdf"
    assert req.content == b"bytes"


async def test_supabase_get_returns_bytes():
    with respx.mock() as router:
        router.get(f"{BASE}/storage/v1/object/tender-files/blobs/ab/{SHA}").respond(200, content=b"pdf")
        async with httpx.AsyncClient() as client:
            assert await supa(client).get(blob_key(SHA)) == b"pdf"


async def test_supabase_exists_false_on_404():
    with respx.mock() as router:
        router.head(f"{BASE}/storage/v1/object/tender-files/blobs/zz/zz").respond(404)
        async with httpx.AsyncClient() as client:
            assert await supa(client).exists("blobs/zz/zz") is False


async def test_supabase_signed_url_uses_download_name_and_expiry():
    with respx.mock() as router:
        route = router.post(f"{BASE}/storage/v1/object/sign/tender-files/blobs/ab/{SHA}").respond(
            200, json={"signedURL": f"/object/sign/tender-files/blobs/ab/{SHA}?token=t"}
        )
        async with httpx.AsyncClient() as client:
            url = await supa(client).signed_url(blob_key(SHA), "NIT.pdf", 300)
            spaced = await supa(client).signed_url(blob_key(SHA), "Tender Notice (1) निविदा.pdf", 300)
    assert json.loads(route.calls[0].request.content) == {"expiresIn": 300}
    assert url.startswith(f"{BASE}/storage/v1/object/sign/tender-files/")
    # Storage only sends Content-Disposition (the real file name) when `download` is on the URL;
    # without it a browser saves the file under its SHA-256 blob name, with no extension.
    assert url.endswith("?token=t&download=NIT.pdf")
    assert spaced.endswith("&download=Tender%20Notice%20%281%29%20%E0%A4%A8%E0%A4%BF%E0%A4%B5%E0%A4%BF%E0%A4%A6%E0%A4%BE.pdf")


async def test_supabase_error_message_has_no_key():
    with respx.mock() as router:
        router.get(f"{BASE}/storage/v1/object/tender-files/x").respond(403, json={"message": "invalid signature"})
        async with httpx.AsyncClient() as client:
            with pytest.raises(FileStoreError) as exc:
                await supa(client).get("x")
    assert KEY not in str(exc.value)
    assert "403" in str(exc.value)


async def test_supabase_retries_server_errors():
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        return httpx.Response(503) if state["n"] == 1 else httpx.Response(200, content=b"ok")

    with respx.mock() as router:
        router.get(f"{BASE}/storage/v1/object/tender-files/x").mock(side_effect=handler)
        async with httpx.AsyncClient() as client:
            store = SupabaseFileStore(BASE, KEY, "tender-files", client=client, backoff=0)
            assert await store.get("x") == b"ok"
    assert state["n"] == 2


async def test_ensure_bucket_tolerates_existing():
    with respx.mock() as router:
        route = router.post(f"{BASE}/storage/v1/bucket").respond(409, json={"error": "Duplicate", "message": "The resource already exists"})
        async with httpx.AsyncClient() as client:
            await supa(client).ensure_bucket()
    assert json.loads(route.calls[0].request.content) == {"id": "tender-files", "name": "tender-files", "public": False}


def test_factory_rejects_supabase_without_key():
    with pytest.raises(ValueError, match="SUPABASE_SECRET_KEY"):
        build_file_store("supabase", local_dir="x", supabase_url=BASE, secret_key="", bucket="b")
    assert isinstance(build_file_store("local", local_dir="x", supabase_url="", secret_key="", bucket="b"), LocalFileStore)
