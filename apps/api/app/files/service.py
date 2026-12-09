"""Turning an uploaded file (or ZIP of files) into stored, de-duplicated blobs.

Every check happens before anything is written: file type, size, and for ZIPs the entry count
and declared uncompressed size. Blobs are keyed by SHA-256, so the same bytes are stored once
per company however many times, and under whatever names, they are uploaded.
"""

import hashlib
import io
import posixpath
import unicodedata
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.files.store import FileStore, blob_key
from app.models import StoredFile

# Content type by extension. An explicit table rather than `mimetypes`, whose answers on Windows
# come from the registry (.csv can come back as an Excel type there).
CONTENT_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".zip": "application/zip",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".csv": "text/csv",
    ".txt": "text/plain",
}
ALLOWED_EXTENSIONS = frozenset(CONTENT_TYPES)
MAX_NAME_CHARS = 200
ZIP_MAX_ENTRIES = 100
ZIP_MAX_UNCOMPRESSED = 150 * 1024 * 1024
WARN_PERCENT = 70.0
CRITICAL_PERCENT = 90.0


class UploadRejected(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class IngestedFile:
    stored: StoredFile
    filename: str
    from_zip: str | None


@dataclass
class IngestResult:
    files: list[IngestedFile]
    skipped: list[str]


@dataclass
class StorageUsage:
    used_bytes: int
    quota_bytes: int
    percent: float
    level: Literal["ok", "warn", "critical"]


def clean_filename(name: str) -> str:
    """Basename only, no control characters, at most 200 characters with the extension kept."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if unicodedata.category(ch) != "Cc").strip()
    if base in ("", ".", ".."):
        return "file"
    if len(base) > MAX_NAME_CHARS:
        stem, ext = posixpath.splitext(base)
        ext = ext if len(ext) <= 20 else ""
        base = stem[: MAX_NAME_CHARS - len(ext)] + ext
    return base


def extension(name: str) -> str:
    return posixpath.splitext(name)[1].lower()


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):g} MB"


def _zip_entry_name(info: zipfile.ZipInfo) -> str:
    # Entries without the UTF-8 flag are decoded as cp437, but many Windows tools write UTF-8
    # anyway; recover those names (Hindi file names, for example) when they round-trip cleanly.
    name = info.filename
    if not info.flag_bits & 0x800:
        try:
            name = name.encode("cp437").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name


def _unpack_zip(zip_name: str, data: bytes, max_entry: int) -> tuple[list[tuple[str, bytes]], list[str]]:
    corrupt = UploadRejected(415, f"{zip_name}: not a readable ZIP file")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in zf.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError):
        raise corrupt from None
    if len(infos) > ZIP_MAX_ENTRIES:
        raise UploadRejected(413, f"{zip_name}: more than {ZIP_MAX_ENTRIES} files inside")
    if sum(i.file_size for i in infos) > ZIP_MAX_UNCOMPRESSED:
        raise UploadRejected(413, f"{zip_name}: unpacks to more than {_mb(ZIP_MAX_UNCOMPRESSED)}")

    entries: list[tuple[str, bytes]] = []
    skipped: list[str] = []
    total = 0
    with zf:
        for info in infos:
            name = clean_filename(_zip_entry_name(info))
            where = f"{name} (inside {zip_name})"
            ext = extension(name)
            if ext == ".zip":
                skipped.append(f"{where}: ZIP files inside a ZIP are not unpacked")
                continue
            if ext not in ALLOWED_EXTENSIONS:
                skipped.append(f"{where}: file type not allowed")
                continue
            if info.file_size > max_entry:
                skipped.append(f"{where}: larger than {_mb(max_entry)}")
                continue
            try:
                with zf.open(info) as fh:
                    # Capped read: a header that understates the size cannot push past the cap.
                    content = fh.read(max_entry + 1)
            except RuntimeError:  # encrypted entry
                skipped.append(f"{where}: password-protected")
                continue
            except NotImplementedError:
                skipped.append(f"{where}: compression method not supported")
                continue
            except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError):
                raise corrupt from None
            total += len(content)
            if len(content) > max_entry or total > ZIP_MAX_UNCOMPRESSED:
                raise UploadRejected(413, f"{zip_name}: unpacks to more than {_mb(ZIP_MAX_UNCOMPRESSED)}")
            entries.append((name, content))
    if not entries:
        raise UploadRejected(415, f"{zip_name}: no supported documents inside")
    return entries, skipped


async def _store_blob(session: AsyncSession, store: FileStore, company_id: uuid.UUID, name: str, data: bytes) -> StoredFile:
    sha = hashlib.sha256(data).hexdigest()
    where = (StoredFile.company_id == company_id, StoredFile.sha256 == sha)
    existing = await session.scalar(select(StoredFile).where(*where))
    if existing is not None:
        return existing
    content_type = CONTENT_TYPES[extension(name)]
    await store.put(blob_key(sha), data, content_type)
    # ON CONFLICT: two uploads of the same bytes at once both reach here; one row wins.
    await session.execute(
        pg_insert(StoredFile)
        .values(
            id=uuid.uuid4(), company_id=company_id, sha256=sha, size=len(data),
            content_type=content_type, storage_key=blob_key(sha), original_name=name,
        )
        .on_conflict_do_nothing(constraint="uq_stored_file_sha")
    )
    return (await session.execute(select(StoredFile).where(*where))).scalar_one()


async def ingest_upload(
    session: AsyncSession,
    store: FileStore,
    company_id: uuid.UUID,
    filename: str,
    data: bytes,
    content_type: str | None,  # what the client claimed; deliberately unused (type comes from the extension)
) -> IngestResult:
    max_bytes = get_settings().max_upload_bytes
    name = clean_filename(filename)
    if extension(name) not in ALLOWED_EXTENSIONS:
        raise UploadRejected(415, f"{name}: file type not allowed")
    if len(data) > max_bytes:
        raise UploadRejected(413, f"{name}: larger than {_mb(max_bytes)}")

    if extension(name) == ".zip":
        entries, skipped = _unpack_zip(name, data, max_bytes)
        from_zip: str | None = name
    else:
        entries, skipped, from_zip = [(name, data)], [], None

    files: list[IngestedFile] = []
    # Savepoint: if anything fails part-way, none of this upload's rows survive, whatever the caller does.
    async with session.begin_nested():
        for entry_name, content in entries:
            stored = await _store_blob(session, store, company_id, entry_name, content)
            files.append(IngestedFile(stored=stored, filename=entry_name, from_zip=from_zip))
    return IngestResult(files=files, skipped=skipped)


async def storage_usage(session: AsyncSession, company_id: uuid.UUID) -> StorageUsage:
    used = int(await session.scalar(select(func.coalesce(func.sum(StoredFile.size), 0)).where(StoredFile.company_id == company_id)))
    quota = get_settings().storage_quota_bytes
    percent = round(used / quota * 100, 1) if quota > 0 else (100.0 if used else 0.0)
    level: Literal["ok", "warn", "critical"] = (
        "critical" if percent >= CRITICAL_PERCENT else "warn" if percent >= WARN_PERCENT else "ok"
    )
    return StorageUsage(used_bytes=used, quota_bytes=quota, percent=percent, level=level)
