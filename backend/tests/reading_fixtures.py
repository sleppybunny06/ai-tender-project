"""Helpers for the reading tests: fixture documents as page text."""

import textwrap
from pathlib import Path

import pymupdf

from app.files.service import ingest_upload
from app.models import Tender, TenderFile
from app.reading.convert import PageText

FIXTURES = Path(__file__).parent / "fixtures" / "reading"


def pages_from_fixture(name: str) -> list[PageText]:
    """A plain-text fixture whose pages are separated by form feeds (\f)."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [PageText(page=i, text=t, method="text") for i, t in enumerate(text.split("\f"), start=1)]


def make_pdf(*pages: str) -> bytes:
    """A PDF with one page per argument; long lines are wrapped so they stay on the page."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        y = 72
        for line in text.splitlines() or [""]:
            for part in textwrap.wrap(line, 80) or [""]:
                page.insert_text((50, y), part, fontsize=9)
                y += 12
    data = doc.tobytes()
    doc.close()
    return data


async def make_tender(session, company, ref="read-1", **fields) -> Tender:
    tender = Tender(
        company_id=company.id, portal="manual", portal_ref=ref, title="Road work", raw={},
        expected_documents=fields.pop("expected_documents", []),
        status=fields.pop("status", "documents_received"), **fields,
    )
    session.add(tender)
    await session.flush()
    return tender


async def attach(session, store, company, tender, name: str, data: bytes) -> TenderFile:
    result = await ingest_upload(session, store, company.id, name, data, None)
    tf = TenderFile(company_id=company.id, tender_id=tender.id, stored_file_id=result.files[0].stored.id, filename=name, kind="tender_document")
    session.add(tf)
    await session.flush()
    return tf
