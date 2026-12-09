"""Chunking, Cloudflare calls (faked with respx), hybrid fusion, indexing budget."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
import respx

from app.ai import vectors
from app.ai.chat import fuse
from app.config import get_settings
from app.reading.convert import PageText

ACCOUNT = "acc123"
BASE = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}"


@pytest.fixture
def cf_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "cloudflare_account_id", ACCOUNT)
    monkeypatch.setattr(s, "cloudflare_api_token", "token")
    monkeypatch.setattr(s, "vectorize_index", "tender-chunks")


def ok(result):
    return httpx.Response(200, json={"success": True, "errors": [], "result": result})


def test_short_page_is_one_chunk_and_blank_pages_none():
    assert vectors.split_page("EMD: Rs 1,95,100 payable by DD in favour of EE, PWD.", 1800, 200) == [
        "EMD: Rs 1,95,100 payable by DD in favour of EE, PWD."
    ]
    assert vectors.split_page("  \n 12 \n", 1800, 200) == []


def test_long_page_splits_at_clauses_with_overlap():
    clauses = "\n".join(f"{n}. Clause {n} " + "word " * 60 for n in range(1, 13))
    pieces = vectors.split_page(clauses, 1000, 120)
    assert len(pieces) > 1 and all(len(p) <= 1000 + 120 for p in pieces)
    assert pieces[0].startswith("1. Clause 1")
    assert all(p.count("Clause") >= 1 for p in pieces)
    # each later piece starts with the end of the one before
    assert pieces[1].split()[0] in pieces[0][-130:]


def test_paragraph_longer_than_a_chunk_is_cut_at_spaces():
    pieces = vectors.split_page("ab " * 1500, 1000, 0)
    assert all(len(p) <= 1000 for p in pieces) and sum(len(p) for p in pieces) >= 4400


def test_chunks_keep_file_and_page():
    tf = SimpleNamespace(id=uuid.uuid4(), filename="NIT.pdf")
    chunks = vectors.chunk_files([(tf, [PageText(1, "x" * 50, "text"), PageText(3, "y" * 50, "ocr")])], 1800, 200)
    assert [(c.file, c.page) for c in chunks] == [("NIT.pdf", 1), ("NIT.pdf", 3)]


def test_fusion_ranks_hits_found_by_both_first():
    semantic = [{"file_id": "f", "page": 4, "text": "meaning"}, {"file_id": "f", "page": 9, "text": "a"}]
    keyword = [{"file_id": "f", "page": 2, "text": "kw"}, {"file_id": "f", "page": 4, "text": "kw4"}]
    fused = fuse(semantic, keyword)
    assert [h["page"] for h in fused] == [4, 2, 9]
    assert fused[0]["text"] == "meaning"


@respx.mock
async def test_search_embeds_query_filters_by_company_and_drops_foreign_hits(cf_on):
    company, tender = uuid.uuid4(), uuid.uuid4()
    embed = respx.post(f"{BASE}/ai/run/@cf/baai/bge-m3").mock(return_value=ok({"shape": [1, 3], "data": [[0.1, 0.2, 0.3]]}))
    query = respx.post(f"{BASE}/vectorize/v2/indexes/tender-chunks/query").mock(return_value=ok({"matches": [
        {"id": f"{tender}:0", "score": 0.83, "metadata": {"company_id": str(company), "tender_id": str(tender), "file": "NIT.pdf",
                                                         "file_id": "f1", "page": 2, "title": "Road", "text": "EMD Rs 1,95,100"}},
        {"id": "x:0", "score": 0.8, "metadata": {"company_id": "someone-else", "text": "secret"}},
    ]}))
    hits = await vectors.search(company, "earnest money", tender)
    assert [h["text"] for h in hits] == ["EMD Rs 1,95,100"]
    assert json.loads(embed.calls[0].request.content) == {"text": ["earnest money"]}
    sent = json.loads(query.calls[0].request.content)
    assert sent["filter"] == {"company_id": str(company), "tender_id": str(tender)}
    assert sent["returnMetadata"] == "all" and sent["vector"] == [0.1, 0.2, 0.3]
    assert query.calls[0].request.headers["authorization"] == "Bearer token"


@respx.mock
async def test_cloudflare_errors_raise_vector_error(cf_on):
    respx.post(f"{BASE}/ai/run/@cf/baai/bge-m3").mock(
        return_value=httpx.Response(403, json={"success": False, "errors": [{"message": "Authentication error"}]})
    )
    with pytest.raises(vectors.VectorError, match="403: Authentication error"):
        await vectors.search(uuid.uuid4(), "x")


@respx.mock
async def test_upsert_sends_ndjson(cf_on):
    route = respx.post(f"{BASE}/vectorize/v2/indexes/tender-chunks/upsert").mock(return_value=ok({"mutationId": "m"}))
    async with httpx.AsyncClient() as client:
        await vectors._upsert(client, [{"id": "t:0", "values": [1.0], "metadata": {"text": "बयाना"}}, {"id": "t:1", "values": [2.0]}])
    request = route.calls[0].request
    assert request.headers["content-type"] == "application/x-ndjson"
    lines = request.content.decode().split("\n")
    assert [json.loads(line)["id"] for line in lines] == ["t:0", "t:1"] and "बयाना" in lines[0]


# --- Indexing with the database ------------------------------------------------------------------


@respx.mock
async def test_index_tender_replaces_vectors_and_evicts_closed_tenders(session, store, company, cf_on, monkeypatch):
    from app.models import Tender
    from tests.reading_fixtures import attach, make_pdf, make_tender
    from tests.test_reading_pipeline import NIC_PAGES, read

    monkeypatch.setattr(get_settings(), "vector_max_chunks", 6)
    closed = Tender(company_id=company.id, portal="manual", portal_ref="old", title="Old", raw={},
                    closing_at=datetime.now(UTC) - timedelta(days=30), ai={"index": {"chunks": 5}})
    session.add(closed)
    tender = await make_tender(session, company, ref="idx-1")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)

    respx.post(f"{BASE}/ai/run/@cf/baai/bge-m3").mock(
        side_effect=lambda req: ok({"data": [[0.5] * 4 for _ in json.loads(req.content)["text"]]})
    )
    upsert = respx.post(f"{BASE}/vectorize/v2/indexes/tender-chunks/upsert").mock(return_value=ok({}))
    delete = respx.post(f"{BASE}/vectorize/v2/indexes/tender-chunks/delete_by_ids").mock(return_value=ok({}))

    index = await vectors.index_tender(session, store, tender)
    assert delete.calls and json.loads(delete.calls[0].request.content)["ids"][0] == f"{closed.id}:0"  # evicted
    assert "index" not in closed.ai
    assert 0 < index["chunks"] <= 6 and index["chunks"] == len(upsert.calls[0].request.content.decode().split("\n"))
    meta = json.loads(upsert.calls[0].request.content.decode().split("\n")[0])["metadata"]
    assert meta["company_id"] == str(company.id) and meta["file"] == "NIT.pdf" and meta["page"] == 1
    assert tender.ai["index"]["partial"] is (index["total"] > 6)
