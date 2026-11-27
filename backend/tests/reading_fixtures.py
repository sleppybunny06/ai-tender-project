"""Helpers for the reading tests: fixture documents as page text."""

import textwrap
from pathlib import Path

import pymupdf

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
