"""Check OCR inside the production image: Tesseract is installed with English and Hindi, and it
reads back a rendered "EMD Amount 50000". Exits 1 on any problem.

The image leaves out dev/, so mount this file when running it:

    docker build -t tender-api-test backend
    docker run --rm -m 512m -v "<repo>/apps/api/dev/ocr_smoke.py:/app/dev/ocr_smoke.py:ro" \
        tender-api-test python -m dev.ocr_smoke
"""

import asyncio
import subprocess
import sys

import pymupdf

from app.reading.ocr import ocr_png, tesseract_path


async def main() -> int:
    path = tesseract_path()
    print("tesseract:", path)
    if path is None:
        return 1
    langs = subprocess.run([path, "--list-langs"], capture_output=True, text=True).stdout.split()
    print("languages:", " ".join(langs[langs.index("eng") - 1 if "eng" in langs else 0:]))
    if "eng" not in langs or "hin" not in langs:
        print("missing eng or hin")
        return 1
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "EMD Amount 50000", fontsize=20)
    png = page.get_pixmap(dpi=200).tobytes("png")
    text = await ocr_png(png, "eng+hin", 120)
    print("read:", text)
    return 0 if "50000" in text else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
