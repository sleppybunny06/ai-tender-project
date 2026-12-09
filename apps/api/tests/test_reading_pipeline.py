import asyncio
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from app.files.store import FileStoreError, LocalFileStore
from app.jobs.runner import HANDLERS
from app.models import ActivityLog, DocumentText, ExtractedItem, Job, Tender, TenderAnalysis
from app.reading.numbers import IST
from app.reading import pipeline
from app.reading.ocr import OcrFailed, OcrUnavailable
from app.reading.pipeline import JOB_KIND_READ, request_reading, run_reading
from app.reading.texts import load_pages, text_key
from tests.reading_fixtures import FIXTURES, attach, make_pdf, make_tender

KRUTI_DEV = (
    "fufonk lwpuk ,oa vU; 'krsZ fufonk nkrk }kjk izLrqr dh tkus okyh fufonk dk ewY; vkSj vfxze /kujkf'k dk Hkqxrku fd;k tk;sxk"
)
NIC_PAGES = (FIXTURES / "nic_nit.txt").read_text(encoding="utf-8").split("\f")


class FakeOcr:
    """Stands in for Tesseract: records calls and answers from `reply(call_number)`."""

    def __init__(self, reply=lambda n: "EMD Amount : Rs. 25,000"):
        self.calls = 0
        self.reply = reply

    async def __call__(self, png: bytes, settings) -> str:
        self.calls += 1
        result = self.reply(self.calls)
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.fixture
def fake_ocr(monkeypatch):
    fake = FakeOcr()
    monkeypatch.setattr(pipeline, "read_page_image", fake)
    return fake


async def read(session, store, tender, user_id=None, trigger="manual") -> TenderAnalysis:
    analysis = await request_reading(session, tender, user_id, trigger)
    await session.commit()
    await run_reading(session, store, analysis.id)
    await session.refresh(analysis)
    await session.refresh(tender)
    return analysis


async def live_items(session, tender) -> list[ExtractedItem]:
    rows = await session.scalars(
        select(ExtractedItem).where(
            ExtractedItem.tender_id == tender.id, ExtractedItem.removed_at.is_(None), ExtractedItem.superseded_at.is_(None)
        )
    )
    return list(rows)


async def test_text_pdf_fills_empty_fields_and_marks_analysed(session, store, company, admin_user):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    analysis = await read(session, store, tender, admin_user.id)

    assert analysis.status == "done"
    assert analysis.step is None
    assert analysis.finished_at is not None
    assert analysis.message == (
        "Read 1 files (0 pages by OCR). Found 7 values, 8 required documents, 3 eligibility criteria, 2 annexures."
    )
    assert tender.emd_inr == Decimal("195100")
    assert tender.value_inr == Decimal("9754441.00")
    assert tender.bid_validity_days == 90
    assert tender.status == "analysed"
    items = await live_items(session, tender)
    emd = next(i for i in items if i.field_key == "emd_inr")
    assert tender.raw["filled_from_documents"]["emd_inr"] == str(emd.id)
    assert emd.value == {"inr": "195100.00"}
    assert emd.page == 1 and emd.snippet.startswith("EMD Amount") and emd.tender_file_id is not None
    closing = next(i for i in items if i.field_key == "closing_at")
    assert closing.value == {"at": "2026-12-01T11:00:00+05:30"}
    assert next(i for i in items if i.field_key == "work_period_days").value == {"days": 180}
    udyam = next(i for i in items if i.kind == "required_document" and i.doc_type == "MSME/Udyam certificate")
    assert udyam.needs_review is True
    pan = next(i for i in items if i.kind == "required_document" and i.doc_type == "PAN card")
    assert pan.needs_review is False and pan.origin_text == pan.text and pan.analysis_id == analysis.id
    actions = set(await session.scalars(select(ActivityLog.action).where(ActivityLog.entity_id == tender.id)))
    assert {"tender.status_changed", "tender.documents_read"} <= actions


async def test_portal_value_is_never_overwritten(session, store, company):
    tender = await make_tender(session, company, emd_inr=Decimal("100000"))
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    assert tender.emd_inr == Decimal("100000")
    assert "emd_inr" not in tender.raw["filled_from_documents"]
    assert any(i.field_key == "emd_inr" and i.value == {"inr": "195100.00"} for i in await live_items(session, tender))


async def test_scanned_page_ocr_once_and_cached(session, store, company, fake_ocr):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf(""))
    analysis = await read(session, store, tender)
    assert analysis.status == "done"
    assert tender.emd_inr == Decimal("25000")
    assert fake_ocr.calls == 1
    assert "(1 pages by OCR)" in analysis.message
    doc_text = await session.scalar(select(DocumentText))
    assert (doc_text.status, doc_text.ocr_pages_total, doc_text.ocr_pages_done) == ("done", 1, 1)
    pages = await load_pages(store, doc_text.text_key)
    assert pages[0].method == "ocr" and "25,000" in pages[0].text

    await read(session, store, tender)
    assert fake_ocr.calls == 1


async def test_garbled_hindi_page_goes_to_ocr(session, store, company, fake_ocr):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "hindi.pdf", make_pdf(" ".join([KRUTI_DEV] * 3)))
    await read(session, store, tender)
    assert fake_ocr.calls == 1
    items = await live_items(session, tender)
    assert not any("fufonk" in (i.text + (i.snippet or "")) for i in items)


async def test_ocr_resumes_after_interruption(session, store, company, monkeypatch):
    fake = FakeOcr(lambda n: asyncio.CancelledError() if n == 2 else f"Scanned page text number {n}")
    monkeypatch.setattr(pipeline, "read_page_image", fake)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf("", "", ""))
    analysis = await request_reading(session, tender, None, "auto")
    await session.commit()
    with pytest.raises(asyncio.CancelledError):
        await run_reading(session, store, analysis.id)
    await session.rollback()  # what a restart leaves: only committed work
    assert fake.calls == 2

    fake.reply = lambda n: f"Scanned page text number {n}"
    await run_reading(session, store, analysis.id)
    await session.refresh(analysis)
    assert analysis.status == "done"
    assert fake.calls == 4  # pages 2 and 3 only
    doc_text = await session.scalar(select(DocumentText))
    await session.refresh(doc_text)
    assert doc_text.ocr_pages_done == 3
    assert [p.method for p in await load_pages(store, doc_text.text_key)] == ["ocr", "ocr", "ocr"]


async def test_ocr_unavailable_skips_with_message(session, store, company, monkeypatch):
    monkeypatch.setattr(pipeline, "read_page_image", FakeOcr(lambda n: OcrUnavailable("no tesseract")))
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf("", ""))
    analysis = await read(session, store, tender)
    assert analysis.status == "done"
    doc_text = await session.scalar(select(DocumentText))
    assert doc_text.status == "done"
    assert doc_text.message == "Scanned pages can't be read on this server (OCR is not installed)."
    assert [p.method for p in await load_pages(store, doc_text.text_key)] == ["failed", "failed"]


async def test_ocr_failure_on_one_page_skips_that_page(session, store, company, monkeypatch):
    monkeypatch.setattr(pipeline, "read_page_image", FakeOcr(lambda n: OcrFailed("OCR timed out") if n == 1 else "EMD Amount : 5,000"))
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf("", ""))
    analysis = await read(session, store, tender)
    assert analysis.status == "done"
    doc_text = await session.scalar(select(DocumentText))
    assert [p.method for p in await load_pages(store, doc_text.text_key)] == ["failed", "ocr"]
    assert (doc_text.ocr_pages_done, doc_text.message) == (1, "1 scanned page couldn't be read.")
    assert tender.emd_inr == Decimal("5000")


async def test_ocr_cap_skips_pages_beyond_it(session, store, company, fake_ocr, monkeypatch):
    monkeypatch.setattr(pipeline.get_settings(), "ocr_max_pages_per_file", 2)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf("", "", ""))
    await read(session, store, tender)
    doc_text = await session.scalar(select(DocumentText))
    assert (doc_text.ocr_pages_total, doc_text.ocr_pages_done) == (2, 2)
    assert doc_text.message == "Only the first 2 scanned pages are read."
    assert [p.method for p in await load_pages(store, doc_text.text_key)] == ["ocr", "ocr", "skipped"]


async def test_rereading_keeps_corrections_and_choices(session, store, company):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    items = await live_items(session, tender)
    edited = next(i for i in items if i.kind == "eligibility" and "GST" in i.text)
    edited.text, edited.user_edited = "Valid GST registration (checked by us)", True
    pan = next(i for i in items if i.kind == "required_document" and i.doc_type == "PAN card")
    pan.checklist_choice = "not_applicable"
    await session.commit()

    await read(session, store, tender)
    await session.refresh(edited)
    assert edited.superseded_at is None
    items = await live_items(session, tender)
    new_pan = next(i for i in items if i.kind == "required_document" and i.doc_type == "PAN card")
    assert new_pan.id != pan.id and new_pan.checklist_choice == "not_applicable"
    assert len([i for i in items if i.kind == "eligibility"]) == 3
    keys = [(i.kind, i.field_key, i.text.lower()) for i in items]
    assert len(keys) == len(set(keys))


async def test_rereading_refreshes_a_value_it_filled_but_not_one_the_user_set(session, store, company):
    tender = await make_tender(session, company)
    tf = await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    assert tender.emd_inr == Decimal("195100")
    tender.tender_fee_inr = Decimal("1")  # the team typed their own fee
    tf.removed_at = pipeline.now()
    corrigendum = [p.replace("1,95,100", "2,00,000").replace("10,000", "12,000") for p in NIC_PAGES]
    await attach(session, store, company, tender, "Corrigendum.pdf", make_pdf(*corrigendum))
    await session.commit()

    await read(session, store, tender)
    assert tender.emd_inr == Decimal("200000")
    assert tender.tender_fee_inr == Decimal("1")


async def test_removed_item_stays_removed_after_rereading(session, store, company):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    await read(session, store, tender)
    labour = next(i for i in await live_items(session, tender) if i.doc_type == "Labour licence")
    labour.removed_at = pipeline.now()
    await session.commit()
    await read(session, store, tender)
    assert not any(i.doc_type == "Labour licence" for i in await live_items(session, tender))


async def test_same_file_on_two_tenders_converted_once(session, store, company):
    data = make_pdf(*NIC_PAGES)
    first = await make_tender(session, company, "read-a")
    second = await make_tender(session, company, "read-b")
    await attach(session, store, company, first, "NIT.pdf", data)
    await attach(session, store, company, second, "NIT copy.pdf", data)
    await read(session, store, first)
    await read(session, store, second)
    assert await session.scalar(select(func.count()).select_from(DocumentText)) == 1
    assert second.emd_inr == Decimal("195100")


async def test_unsupported_doc_reported_and_finishes(session, store, company):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "old.doc", b"\xd0\xcf\x11\xe0 old word")
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    analysis = await read(session, store, tender)
    assert analysis.status == "done"
    assert analysis.message.startswith("Read 1 files")
    texts = {t.status: t for t in await session.scalars(select(DocumentText))}
    assert texts["unsupported"].message.startswith("Old Word (.doc) files can't be read")
    assert texts["unsupported"].text_key is None


class BrokenStore(LocalFileStore):
    async def get(self, key: str) -> bytes:
        raise FileStoreError("storage: download failed with HTTP 503")


async def test_storage_failure_marks_failed_with_message(session, store, company, tmp_path):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    analysis = await read(session, BrokenStore(tmp_path), tender)
    assert analysis.status == "failed"
    assert analysis.message == "Reading failed: storage: download failed with HTTP 503"
    assert tender.status == "documents_received"


async def test_finished_analysis_is_not_run_again(session, store, company, fake_ocr):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf(""))
    analysis = await read(session, store, tender)
    finished = analysis.finished_at
    await run_reading(session, store, analysis.id)
    await session.refresh(analysis)
    assert analysis.finished_at == finished and fake_ocr.calls == 1


async def test_request_reading_reuses_queued(session, company):
    tender = await make_tender(session, company)
    first = await request_reading(session, tender, None, "auto")
    second = await request_reading(session, tender, None, "manual")
    assert first.id == second.id
    jobs = list(await session.scalars(select(Job).where(Job.kind == JOB_KIND_READ)))
    assert len(jobs) == 1 and jobs[0].payload == {"analysis_id": str(first.id)}


def test_text_key_and_handler_registered():
    assert text_key("ab" + "0" * 62) == "texts/ab/ab" + "0" * 62 + ".json.gz"
    assert JOB_KIND_READ in HANDLERS


async def test_changes_made_during_reading_are_not_overwritten(session, store, company, monkeypatch):
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf(""))

    async def ocr_while_someone_edits(png, settings):
        # Another request changes the tender while the scan is read (not through the job's copy).
        await session.execute(
            update(Tender).where(Tender.id == tender.id).values(status="dropped", emd_inr=Decimal("99999"))
            .execution_options(synchronize_session=False)
        )
        return "EMD Amount : Rs. 25,000"

    monkeypatch.setattr(pipeline, "read_page_image", ocr_while_someone_edits)
    await read(session, store, tender)
    assert (tender.status, tender.emd_inr) == ("dropped", Decimal("99999"))


async def test_page_that_killed_the_process_is_skipped_on_resume(session, store, company, monkeypatch):
    fake = FakeOcr(lambda n: SystemExit() if n == 2 else f"Scanned page text number {n}")
    monkeypatch.setattr(pipeline, "read_page_image", fake)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "drawing.pdf", make_pdf("", "", ""))
    analysis = await request_reading(session, tender, None, "auto")
    await session.commit()
    with pytest.raises(SystemExit):  # stands in for the server being killed (out of memory)
        await run_reading(session, store, analysis.id)
    await session.rollback()
    await run_reading(session, store, analysis.id)
    assert fake.calls == 3  # page 2 is not tried again
    doc_text = await session.scalar(select(DocumentText))
    await session.refresh(doc_text)
    assert [p.method for p in await load_pages(store, doc_text.text_key)] == ["ocr", "failed", "ocr"]
    assert doc_text.message == "1 scanned page couldn't be read."


async def test_manual_reread_retries_failed_pages(session, store, company, monkeypatch):
    fake = FakeOcr(lambda n: OcrFailed("OCR timed out") if n == 1 else "EMD Amount : 5,000")
    monkeypatch.setattr(pipeline, "read_page_image", fake)
    tender = await make_tender(session, company)
    await attach(session, store, company, tender, "scan.pdf", make_pdf(""))
    await read(session, store, tender, trigger="auto")
    assert tender.emd_inr is None
    await read(session, store, tender, trigger="manual")
    assert tender.emd_inr == Decimal("5000")
    doc_text = await session.scalar(select(DocumentText))
    await session.refresh(doc_text)
    assert (doc_text.ocr_pages_done, doc_text.message) == (1, None)


async def test_corrigendum_values_win(session, store, company):
    tender = await make_tender(session, company)
    bid = await attach(session, store, company, tender, "NIT.pdf", make_pdf(*NIC_PAGES))
    revised = NIC_PAGES[0].replace("1,95,100", "2,00,000").replace("01-Dec-2026 11:00 AM", "08-Dec-2026 11:00 AM")
    corrigendum = await attach(session, store, company, tender, "Corrigendum 1.pdf", make_pdf(revised))
    corrigendum.created_at = bid.created_at + timedelta(minutes=5)
    await session.flush()
    await read(session, store, tender)
    assert tender.emd_inr == Decimal("200000")
    assert tender.closing_at == datetime(2026, 12, 8, 11, 0, tzinfo=IST)
