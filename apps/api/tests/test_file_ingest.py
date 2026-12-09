import hashlib
import io
import zipfile

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.files.service import UploadRejected, ingest_upload, storage_usage
from app.files.store import LocalFileStore, blob_key
from app.models import StoredFile

PDF = b"%PDF-1.7\n" + b"x" * 200


@pytest.fixture
def store(tmp_path):
    return LocalFileStore(tmp_path)


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


async def count_stored(session):
    return await session.scalar(select(func.count()).select_from(StoredFile))


async def test_pdf_stored_with_sha_key(session, company, store):
    result = await ingest_upload(session, store, company.id, "NIT.pdf", PDF, "application/pdf")
    (f,) = result.files
    sha = hashlib.sha256(PDF).hexdigest()
    assert f.stored.sha256 == sha
    assert f.stored.storage_key == blob_key(sha)
    assert f.stored.size == len(PDF)
    assert f.filename == "NIT.pdf"
    assert await store.get(blob_key(sha)) == PDF


async def test_same_bytes_twice_stored_once(session, company, store):
    a = await ingest_upload(session, store, company.id, "NIT.pdf", PDF, None)
    b = await ingest_upload(session, store, company.id, "copy of NIT.pdf", PDF, None)
    assert a.files[0].stored.id == b.files[0].stored.id
    assert b.files[0].filename == "copy of NIT.pdf"
    assert await count_stored(session) == 1


async def test_disallowed_extension_415_nothing_stored(session, company, store):
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "setup.exe", b"MZ...", None)
    assert exc.value.status == 415
    assert "setup.exe" in exc.value.message
    assert await count_stored(session) == 0


async def test_too_large_413(session, company, store, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 100)
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "big.pdf", PDF, None)
    assert exc.value.status == 413
    assert await count_stored(session) == 0


async def test_filename_path_and_control_chars_cleaned(session, company, store):
    result = await ingest_upload(session, store, company.id, "../../a\x00b.pdf", PDF, None)
    assert result.files[0].filename == "ab.pdf"
    result = await ingest_upload(session, store, company.id, "C:\\Users\\x\\Tender Notice.PDF", PDF, None)
    assert result.files[0].filename == "Tender Notice.PDF"


async def test_zip_unpacked_and_flattened(session, company, store):
    data = make_zip({"docs/NIT.pdf": PDF, "BOQ.xls": b"boq-bytes"})
    result = await ingest_upload(session, store, company.id, "pack.zip", data, None)
    assert [(f.filename, f.from_zip) for f in result.files] == [("NIT.pdf", "pack.zip"), ("BOQ.xls", "pack.zip")]
    assert result.skipped == []


async def test_zip_skips_disallowed_and_nested(session, company, store):
    data = make_zip({"NIT.pdf": PDF, "tool.exe": b"MZ", "inner.zip": make_zip({"a.pdf": PDF}), "folder/": b""})
    result = await ingest_upload(session, store, company.id, "pack.zip", data, None)
    assert [f.filename for f in result.files] == ["NIT.pdf"]
    assert any("tool.exe" in s and "not allowed" in s for s in result.skipped)
    assert any("inner.zip" in s for s in result.skipped)


async def test_zip_bomb_rejected(session, company, store):
    bomb = make_zip({"huge.pdf": b"\0" * (151 * 1024 * 1024)})  # compresses to ~150 KB
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "bomb.zip", bomb, None)
    assert exc.value.status == 413
    assert await count_stored(session) == 0


async def test_zip_too_many_entries_rejected(session, company, store):
    data = make_zip({f"f{i}.txt": b"x" for i in range(101)})
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "many.zip", data, None)
    assert exc.value.status == 413
    assert await count_stored(session) == 0


async def test_corrupt_zip_415(session, company, store):
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "broken.zip", b"PK\x03\x04 not really", None)
    assert exc.value.status == 415


async def test_zip_with_nothing_supported_415(session, company, store):
    with pytest.raises(UploadRejected) as exc:
        await ingest_upload(session, store, company.id, "x.zip", make_zip({"a.exe": b"MZ"}), None)
    assert exc.value.status == 415
    assert "no supported documents" in exc.value.message


async def test_content_type_from_extension_not_client(session, company, store):
    result = await ingest_upload(session, store, company.id, "BOQ.xlsx", b"PK-xlsx", "text/html")
    assert result.files[0].stored.content_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def test_storage_usage_levels(session, company, store, monkeypatch):
    await ingest_upload(session, store, company.id, "a.pdf", PDF, None)
    await ingest_upload(session, store, company.id, "dup.pdf", PDF, None)  # same blob, counted once
    size = len(PDF)
    for quota, level in [(size * 10, "ok"), (int(size / 0.75), "warn"), (int(size / 0.95), "critical")]:
        monkeypatch.setattr(get_settings(), "storage_quota_bytes", quota)
        usage = await storage_usage(session, company.id)
        assert usage.used_bytes == size
        assert usage.level == level, (quota, usage)


async def test_zip_entry_over_upload_limit_skipped(session, company, store, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 1000)
    data = make_zip({"NIT.pdf": PDF, "scan.pdf": b"\0" * 5000})  # zip itself is well under 1000 bytes
    assert len(data) < 1000
    result = await ingest_upload(session, store, company.id, "pack.zip", data, None)
    assert [f.filename for f in result.files] == ["NIT.pdf"]
    assert any("scan.pdf" in s and "larger than" in s for s in result.skipped)
