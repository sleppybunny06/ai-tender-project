"""The page-text cache: gzip JSON in the file store, keyed by the source file's SHA-256.

Kept out of the database (Supabase's free database is 500 MB; storage is 1 GB). A file attached to
two tenders is read once, and an OCR run that stops part-way resumes from the saved pages.
"""

import gzip
import json
from dataclasses import asdict

from app.files.store import FileStore
from app.reading.convert import PageText


def text_key(sha256: str) -> str:
    return f"texts/{sha256[:2]}/{sha256}.json.gz"


async def save_pages(store: FileStore, key: str, pages: list[PageText]) -> None:
    body = json.dumps({"pages": [asdict(p) for p in pages]}, ensure_ascii=False).encode("utf-8")
    await store.put(key, gzip.compress(body), "application/gzip")


async def load_pages(store: FileStore, key: str) -> list[PageText]:
    data = json.loads(gzip.decompress(await store.get(key)))
    return [PageText(page=p["page"], text=p["text"], method=p["method"]) for p in data["pages"]]
