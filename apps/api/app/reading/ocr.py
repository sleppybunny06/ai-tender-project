"""OCR, one page image at a time: RapidOCR first (better on tables, stamps and low-contrast scans),
Tesseract for the pages RapidOCR reads poorly (Hindi: its models are English and Chinese).

Tesseract is the command-line program (Apache-2.0).

It runs as a separate process at the lowest priority (`nice -n 19` on Linux) with one thread, so a
long scan on Render's small free instance doesn't stop the app from answering requests.
"""

import asyncio
import contextlib
import os
import shutil
import json
import subprocess
import sys
import tempfile

from app.config import Settings


class OcrUnavailable(Exception):
    """Tesseract is not installed on this server."""


class OcrFailed(Exception):
    """Tesseract could not read this page."""


def rapid_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


async def read_page_image(png: bytes, settings: Settings) -> str:
    """The page's text from the configured engine, falling back to Tesseract when RapidOCR is
    missing, fails, or is unsure of what it read."""
    rapid: dict | None = None
    if settings.ocr_engine == "rapid" and rapid_available():
        try:
            rapid = await _rapid_png(png, settings.rapid_ocr_max_side, settings.ocr_timeout_seconds)
        except OcrFailed:
            rapid = None
        if rapid and rapid["confidence"] >= settings.rapid_ocr_min_confidence:
            return rapid["text"]
    try:
        return await ocr_png(png, settings.ocr_languages, settings.ocr_timeout_seconds)
    except (OcrUnavailable, OcrFailed):
        if rapid and rapid["text"]:
            return rapid["text"]  # unsure beats nothing
        raise


async def _rapid_png(png: bytes, max_side: int, timeout: float) -> dict:
    fd, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png)
        command = [sys.executable, "-m", "app.reading.rapid_ocr", path, str(max_side)]
        if os.name == "posix":
            command = ["nice", "-n", "19", *command]
        returncode, stdout, stderr = await asyncio.to_thread(_run, command, timeout)
        if returncode != 0:
            lines = stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise OcrFailed(lines[-1] if lines else f"rapidocr exited with {returncode}")
        try:
            return json.loads(stdout)
        except ValueError:
            raise OcrFailed("rapidocr printed no result") from None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def tesseract_path() -> str | None:
    return shutil.which("tesseract")


def ocr_command(tesseract: str, image_path: str, languages: str) -> list[str]:
    command = [tesseract, image_path, "stdout", "-l", languages, "--psm", "3"]
    return ["nice", "-n", "19", *command] if os.name == "posix" else command


async def ocr_png(png: bytes, languages: str, timeout: float) -> str:
    """The text Tesseract reads from one PNG page image."""
    tesseract = tesseract_path()
    if tesseract is None:
        raise OcrUnavailable("tesseract is not installed")
    fd, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png)
        # A worker thread, not asyncio's subprocess API: on Windows the app runs the selector event
        # loop (psycopg needs it), which has no subprocess support.
        returncode, stdout, stderr = await asyncio.to_thread(_run, ocr_command(tesseract, path, languages), timeout)
        if returncode != 0:
            lines = stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise OcrFailed(lines[0] if lines else f"tesseract exited with {returncode}")
        return stdout.decode("utf-8", errors="replace").strip()
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def _run(command: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    proc = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, "OMP_THREAD_LIMIT": "1"}
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise OcrFailed("OCR timed out") from None
    return proc.returncode, stdout, stderr
