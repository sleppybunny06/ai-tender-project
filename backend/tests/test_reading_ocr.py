import sys

import pymupdf
import pytest

from app.reading import ocr
from app.reading.ocr import OcrFailed, OcrUnavailable, ocr_command, ocr_png, tesseract_path


def test_command_is_low_priority_on_posix(monkeypatch):
    monkeypatch.setattr(ocr.os, "name", "posix")
    assert ocr_command("/usr/bin/tesseract", "/tmp/p.png", "eng+hin") == [
        "nice", "-n", "19", "/usr/bin/tesseract", "/tmp/p.png", "stdout", "-l", "eng+hin", "--psm", "3",
    ]


def test_command_has_no_nice_on_windows(monkeypatch):
    monkeypatch.setattr(ocr.os, "name", "nt")
    assert ocr_command("tesseract.exe", "p.png", "eng") == ["tesseract.exe", "p.png", "stdout", "-l", "eng", "--psm", "3"]


async def test_missing_tesseract_raises_unavailable(monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_path", lambda: None)
    with pytest.raises(OcrUnavailable):
        await ocr_png(b"\x89PNG", "eng", 5)


async def test_timeout_kills_and_raises(monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_path", lambda: "tesseract")
    monkeypatch.setattr(ocr, "ocr_command", lambda *a: [sys.executable, "-c", "import time; time.sleep(10)"])
    with pytest.raises(OcrFailed, match="OCR timed out"):
        await ocr_png(b"\x89PNG", "eng", 1)


async def test_nonzero_exit_raises_first_stderr_line(monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_path", lambda: "tesseract")
    script = "import sys; sys.stderr.write('Error opening data file hin.traineddata\\nmore\\n'); sys.exit(1)"
    monkeypatch.setattr(ocr, "ocr_command", lambda *a: [sys.executable, "-c", script])
    with pytest.raises(OcrFailed, match="Error opening data file hin.traineddata"):
        await ocr_png(b"\x89PNG", "eng", 5)


async def test_stdout_is_returned_stripped(monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_path", lambda: "tesseract")
    script = "import sys; sys.stdout.buffer.write('  EMD राशि 50000\\n\\n'.encode('utf-8'))"
    monkeypatch.setattr(ocr, "ocr_command", lambda *a: [sys.executable, "-c", script])
    assert await ocr_png(b"\x89PNG", "eng", 5) == "EMD राशि 50000"


@pytest.mark.skipif(tesseract_path() is None, reason="Tesseract is not installed here; Task 12 checks it in the image")
async def test_real_ocr_reads_rendered_text():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "EMD Amount 50000", fontsize=20)
    png = doc.load_page(0).get_pixmap(dpi=200).tobytes("png")
    assert "50000" in await ocr_png(png, "eng", 60)
