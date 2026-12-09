"""Tender document chunks as vectors in Cloudflare Vectorize, embedded by Workers AI (bge-m3,
multilingual), for the assistant's semantic search.

Each chunk is one page or part of one, so every hit cites a file and page. The chunk text rides in
the vector's metadata (10 KiB allowed), so Vectorize is the whole store: nothing extra in Postgres
or the file bucket. Vector ids are "<tender id>:<n>", so a tender's vectors are found and replaced
without listing the index; Tender.ai["index"] records how many there are.

Vectorize Free stores 5M dimensions (4,880 chunks at 1024). Before indexing, dropped and closed
tenders are evicted to make room; a tender that still doesn't fit is indexed in part and says so.

Setup (once): see docs/deploy.md, "Document search (Cloudflare)".
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.files.store import FileStore
from app.jobs.queue import enqueue
from app.models import Job, Tender, TenderFile
from app.reading.convert import PageText

JOB_KIND_INDEX = "ai_index"
API = "https://api.cloudflare.com/client/v4/accounts/{account}"
EMBED_BATCH = 50
UPSERT_BATCH = 1000
MIN_CHUNK_CHARS = 40
VECTORS_OFF = "Document search is not set up (CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN are empty)."


class VectorError(Exception):
    """Cloudflare could not embed, store or search."""


def vectors_enabled() -> bool:
    s = get_settings()
    return bool(s.cloudflare_account_id and s.cloudflare_api_token)


# --- Chunking ------------------------------------------------------------------------------------


@dataclass
class Chunk:
    file_id: str
    file: str
    page: int
    text: str


_BREAK = re.compile(r"\n\s*\n|\n(?=\s*(?:\d+(?:\.\d+)*[.)]|[a-z][.)]|[ivx]+[.)]|•|-)\s)", re.IGNORECASE)


def split_page(text: str, size: int, overlap: int) -> list[str]:
    """The page cut into pieces of at most `size` characters, at paragraph or clause breaks where
    possible; each piece after the first repeats the end of the one before it (`overlap`)."""
    text = text.strip()
    if len(text) <= size:
        return [text] if len(text) >= MIN_CHUNK_CHARS else []
    parts = [p.strip() for p in _BREAK.split(text) if p.strip()]
    pieces: list[str] = []
    current = ""
    for part in parts:
        while len(part) > size:  # a paragraph longer than a chunk: cut at a space
            cut = part.rfind(" ", 0, size) if " " in part[:size] else size
            cut = cut if cut > size // 2 else size
            parts_head, part = part[:cut], part[cut:].strip()
            if current:
                pieces.append(current)
                current = ""
            pieces.append(parts_head)
        if current and len(current) + len(part) + 2 > size:
            pieces.append(current)
            current = ""
        current = f"{current}\n\n{part}" if current else part
    if current:
        pieces.append(current)
    if overlap <= 0:
        return pieces
    out = [pieces[0]]
    for prev, piece in zip(pieces, pieces[1:], strict=False):
        tail = prev[-overlap:]
        tail = tail[tail.find(" ") + 1:] if " " in tail else tail
        out.append(f"{tail} {piece}")
    return out


def chunk_files(files: list[tuple[TenderFile, list[PageText]]], size: int, overlap: int) -> list[Chunk]:
    return [
        Chunk(str(tender_file.id), tender_file.filename, page.page, piece)
        for tender_file, pages in files
        for page in pages
        for piece in split_page(page.text, size, overlap)
    ]


# --- Cloudflare calls ----------------------------------------------------------------------------


async def _post(client: httpx.AsyncClient, path: str, content_type: str | None = None, **kwargs) -> dict:
    s = get_settings()
    url = API.format(account=s.cloudflare_account_id) + path
    headers = {"Authorization": f"Bearer {s.cloudflare_api_token}"}
    if content_type:
        headers["Content-Type"] = content_type
    try:
        res = await client.post(url, headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        raise VectorError(f"Cloudflare unreachable: {type(exc).__name__}") from exc
    body = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    if res.status_code >= 400 or not body.get("success", False):
        errors = "; ".join(e.get("message", "") for e in body.get("errors", [])) or res.text[:200]
        raise VectorError(f"Cloudflare {res.status_code}: {errors}")
    return body.get("result") or {}


async def embed(client: httpx.AsyncClient, texts: list[str]) -> list[list[float]]:
    s = get_settings()
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH):
        result = await _post(client, f"/ai/run/{s.embedding_model}", json={"text": texts[start:start + EMBED_BATCH]})
        data = result.get("data") or []
        if len(data) != len(texts[start:start + EMBED_BATCH]):
            raise VectorError("Workers AI returned the wrong number of embeddings")
        vectors += data
    return vectors


def _index_path(action: str) -> str:
    return f"/vectorize/v2/indexes/{get_settings().vectorize_index}/{action}"


async def _upsert(client: httpx.AsyncClient, rows: list[dict]) -> None:
    for start in range(0, len(rows), UPSERT_BATCH):
        body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows[start:start + UPSERT_BATCH])
        await _post(client, _index_path("upsert"), content_type="application/x-ndjson", content=body.encode("utf-8"))


async def _delete(client: httpx.AsyncClient, ids: list[str]) -> None:
    for start in range(0, len(ids), UPSERT_BATCH):
        await _post(client, _index_path("delete_by_ids"), json={"ids": ids[start:start + UPSERT_BATCH]})


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=60)


def _ids(tender_id: uuid.UUID, start: int, stop: int) -> list[str]:
    return [f"{tender_id}:{n}" for n in range(start, stop)]


# --- Indexing ------------------------------------------------------------------------------------


def indexed_chunks(tender: Tender) -> int:
    return int(((tender.ai or {}).get("index") or {}).get("chunks", 0))


async def _make_room(session: AsyncSession, client: httpx.AsyncClient, tender: Tender, needed: int) -> int:
    """Evict dropped, then closed (longest closed first), tenders until `needed` chunks fit.
    Returns how many chunks of this tender fit."""
    limit = get_settings().vector_max_chunks
    others = [t for t in await session.scalars(select(Tender).where(Tender.ai.has_key("index"))) if t.id != tender.id]
    used = sum(indexed_chunks(t) for t in others)
    now = datetime.now(UTC)
    evictable = sorted(
        (t for t in others if t.status == "dropped" or (t.closing_at and t.closing_at < now)),
        key=lambda t: (t.status != "dropped", t.closing_at or now),
    )
    for victim in evictable:
        if used + needed <= limit:
            break
        used -= indexed_chunks(victim)
        await remove_tender(client, victim)
    return max(0, min(needed, limit - used))


async def remove_tender(client: httpx.AsyncClient, tender: Tender) -> None:
    """Delete the tender's vectors. Sets Tender.ai; the caller commits."""
    count = indexed_chunks(tender)
    if count:
        await _delete(client, _ids(tender.id, 0, count))
    tender.ai = {k: v for k, v in (tender.ai or {}).items() if k != "index"}


async def index_tender(session: AsyncSession, store: FileStore, tender: Tender) -> dict:
    """Chunk, embed and store the tender's read documents, replacing its earlier vectors. Commits."""
    from app.ai.context import tender_pages  # context imports this module's callers

    s = get_settings()
    chunks = chunk_files(await tender_pages(session, store, tender), s.chunk_chars, s.chunk_overlap_chars)
    previous = indexed_chunks(tender)
    async with _client() as client:
        fit = await _make_room(session, client, tender, len(chunks))
        kept = chunks[:fit]
        vectors = await embed(client, [f"{tender.title}\n{c.file}, page {c.page}\n\n{c.text}" for c in kept]) if kept else []
        rows = [
            {
                "id": f"{tender.id}:{n}",
                "values": vector,
                "metadata": {
                    "company_id": str(tender.company_id), "tender_id": str(tender.id), "file_id": c.file_id,
                    "file": c.file[:200], "page": c.page, "title": tender.title[:200], "text": c.text,
                },
            }
            for n, (c, vector) in enumerate(zip(kept, vectors, strict=True))
        ]
        await _upsert(client, rows)
        if previous > len(rows):
            await _delete(client, _ids(tender.id, len(rows), previous))
    index = {
        "chunks": len(rows), "total": len(chunks), "model": s.embedding_model,
        "at": datetime.now(UTC).isoformat(), "partial": len(rows) < len(chunks),
    }
    tender.ai = {**(tender.ai or {}), "index": index}
    await session.commit()
    return index


async def queue_indexing(session: AsyncSession, tender: Tender) -> None:
    """Queue indexing of the tender unless search is off or a job is already waiting. Flushes."""
    if not vectors_enabled():
        return
    waiting = await session.scalar(
        select(Job.id).where(Job.kind == JOB_KIND_INDEX, Job.status == "queued", Job.payload["tender_id"].astext == str(tender.id))
    )
    if waiting is None:
        await enqueue(session, JOB_KIND_INDEX, {"tender_id": str(tender.id)})


# --- Search --------------------------------------------------------------------------------------


async def search(company_id: uuid.UUID, query: str, tender_id: uuid.UUID | None = None, k: int = 10) -> list[dict]:
    """The chunks closest in meaning to the query, in the company's tenders (or one tender)."""
    filters: dict = {"company_id": str(company_id)}
    if tender_id is not None:
        filters["tender_id"] = str(tender_id)
    async with _client() as client:
        vector = (await embed(client, [query]))[0]
        result = await _post(
            client, _index_path("query"),
            json={"vector": vector, "topK": min(k, 50), "returnMetadata": "all", "filter": filters},
        )
    hits = []
    for match in result.get("matches", []):
        meta = match.get("metadata") or {}
        if meta.get("company_id") != str(company_id):  # never trust the filter alone across companies
            continue
        hits.append({
            "score": round(float(match.get("score", 0)), 4), "tender_id": meta.get("tender_id"),
            "title": meta.get("title"), "file": meta.get("file"), "file_id": meta.get("file_id"),
            "page": meta.get("page"), "text": meta.get("text", ""),
        })
    return hits
