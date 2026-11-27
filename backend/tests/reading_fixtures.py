"""Helpers for the reading tests: fixture documents as page text."""

from pathlib import Path

from app.reading.convert import PageText

FIXTURES = Path(__file__).parent / "fixtures" / "reading"


def pages_from_fixture(name: str) -> list[PageText]:
    """A plain-text fixture whose pages are separated by form feeds (\f)."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [PageText(page=i, text=t, method="text") for i, t in enumerate(text.split("\f"), start=1)]
