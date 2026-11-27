"""Where file bytes live. Local disk for tests/dev; Supabase Storage (private bucket) in production.

Blobs are content-addressed (SHA-256), so writing the same key twice is harmless.
"""

from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from app.config import get_settings
from sources.base import SourceError
from sources.http import send_with_retry


class FileStoreError(Exception):
    """The storage backend refused or failed a request (message never contains credentials)."""


class FileStore(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def exists(self, key: str) -> bool: ...
    async def signed_url(self, key: str, filename: str, expires_in: int) -> str: ...


def blob_key(sha256: str) -> str:
    return f"blobs/{sha256[:2]}/{sha256}"


class LocalFileStore:
    """Development/test store on local disk. signed_url returns a file:// path (dev only)."""

    def __init__(self, root: Path | str):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise FileStoreError("invalid key")
        return path

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.exists():
            raise FileStoreError(f"not found: {key}")
        return path.read_bytes()

    async def exists(self, key: str) -> bool:
        return self._path(key).exists()

    async def signed_url(self, key: str, filename: str, expires_in: int) -> str:
        return self._path(key).as_uri()


class SupabaseFileStore:
    """Supabase Storage via its REST API, authenticated with the project's server-side secret key."""

    def __init__(self, base_url: str, secret_key: str, bucket: str, client: httpx.AsyncClient | None = None, backoff: float = 1.0):
        self.base = base_url.rstrip("/") + "/storage/v1"
        self.bucket = bucket
        self._key = secret_key
        self._client = client
        self.backoff = backoff

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {"apikey": self._key, "Authorization": f"Bearer {self._key}", **(extra or {})}

    def _object_url(self, key: str, prefix: str = "object") -> str:
        return f"{self.base}/{prefix}/{self.bucket}/{quote(key)}"

    async def _send(self, method: str, url: str, what: str, accept: frozenset[int] = frozenset(), **kwargs) -> httpx.Response:
        client = self._client or httpx.AsyncClient(timeout=60)
        try:
            return await send_with_retry(lambda: client.request(method, url, **kwargs), what, backoff=self.backoff, accept=accept)
        except SourceError as exc:
            raise FileStoreError(f"storage: {exc}") from None
        finally:
            if self._client is None:
                await client.aclose()

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await self._send(
            "POST", self._object_url(key), "upload",
            content=data, headers=self._headers({"content-type": content_type, "x-upsert": "true"}),
        )

    async def get(self, key: str) -> bytes:
        return (await self._send("GET", self._object_url(key), "download", headers=self._headers())).content

    async def exists(self, key: str) -> bool:
        resp = await self._send("HEAD", self._object_url(key), "exists check", accept=frozenset({400, 404}), headers=self._headers())
        return resp.status_code not in (400, 404)

    async def signed_url(self, key: str, filename: str, expires_in: int) -> str:
        resp = await self._send(
            "POST", self._object_url(key, "object/sign"), "signed URL",
            json={"expiresIn": expires_in}, headers=self._headers(),
        )
        signed = resp.json().get("signedURL") or resp.json().get("signedUrl")
        if not signed:
            raise FileStoreError("storage: no signed URL in response")
        # `download` must be on the URL itself: only then does Storage answer with
        # Content-Disposition carrying the real file name instead of the blob's hash.
        separator = "&" if "?" in signed else "?"
        return f"{self.base}{signed}{separator}download={quote(filename, safe='')}"

    async def ensure_bucket(self) -> None:
        resp = await self._send(
            "POST", f"{self.base}/bucket", "create bucket", accept=frozenset({400, 409}),
            json={"id": self.bucket, "name": self.bucket, "public": False}, headers=self._headers(),
        )
        if resp.status_code in (400, 409) and "exist" not in resp.text.lower() and "duplicate" not in resp.text.lower():
            raise FileStoreError(f"storage: create bucket failed with HTTP {resp.status_code}")


def build_file_store(kind: str, *, local_dir: str, supabase_url: str, secret_key: str, bucket: str) -> FileStore:
    if kind == "supabase":
        if not supabase_url or not secret_key:
            raise ValueError("FILE_STORE=supabase needs SUPABASE_URL and SUPABASE_SECRET_KEY")
        return SupabaseFileStore(supabase_url, secret_key, bucket)
    return LocalFileStore(local_dir)


@lru_cache
def get_file_store() -> FileStore:
    s = get_settings()
    return build_file_store(
        s.file_store, local_dir=s.local_file_dir, supabase_url=s.supabase_url, secret_key=s.supabase_secret_key, bucket=s.storage_bucket
    )
