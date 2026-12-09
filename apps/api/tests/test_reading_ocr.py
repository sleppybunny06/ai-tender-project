import tempfile
from pathlib import Path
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


async def test_read_page_image_falls_back_to_tesseract_when_rapid_is_unsure(monkeypatch):
    from app import config
    from app.reading import ocr

    settings = config.Settings(ocr_engine="rapid", rapid_ocr_min_confidence=0.8)
    monkeypatch.setattr(ocr, "rapid_available", lambda: True)

    async def rapid(png, max_side, timeout):
        return {"text": "garbled", "confidence": 0.4}

    async def tesseract(png, languages, timeout):
        return "बयाना राशि EMD 5,000"

    monkeypatch.setattr(ocr, "_rapid_png", rapid)
    monkeypatch.setattr(ocr, "ocr_png", tesseract)
    assert await ocr.read_page_image(b"png", settings) == "बयाना राशि EMD 5,000"

    async def sure(png, max_side, timeout):
        return {"text": "EMD 5,000", "confidence": 0.97}

    monkeypatch.setattr(ocr, "_rapid_png", sure)
    assert await ocr.read_page_image(b"png", settings) == "EMD 5,000"

    async def missing(png, languages, timeout):
        raise OcrUnavailable("no tesseract")

    monkeypatch.setattr(ocr, "_rapid_png", rapid)
    monkeypatch.setattr(ocr, "ocr_png", missing)
    assert await ocr.read_page_image(b"png", settings) == "garbled"


def test_rapid_ocr_reads_a_rendered_page():
    pytest.importorskip("rapidocr_onnxruntime")
    import pymupdf

    from app.reading.rapid_ocr import read_png

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "EMD: Rs 1,95,100", fontsize=14)
    page.insert_text((72, 130), "Bid closing 12-12-2026 15:00", fontsize=14)
    path = Path(tempfile.mkdtemp()) / "page.png"
    page.get_pixmap(dpi=200).save(str(path))
    result = read_png(str(path), 1024)
    assert "1,95,100" in result["text"] and "12-12-2026" in result["text"]
    assert result["text"].index("EMD") < result["text"].index("closing")
    assert result["confidence"] > 0.8
