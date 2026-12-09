"""Matching uploaded files to the document names a portal listed for a tender."""

import re
from collections.abc import Sequence
from typing import Protocol, TypeVar


class Named(Protocol):
    filename: str


NamedT = TypeVar("NamedT", bound=Named)


def normalise_name(name: str) -> str:
    return " ".join(name.lower().split())


# A browser saving a second file of the same name adds " (1)" (Chrome, Edge) or "(1)" (Firefox)
# before the extension. Every NIC tender lists Tendernotice_1.pdf, so this is the common case.
_BROWSER_COPY = re.compile(r"\s*\(\d{1,3}\)(\.[^.]*)?$")


def _without_browser_copy(name: str) -> str:
    return _BROWSER_COPY.sub(lambda m: m.group(1) or "", name)


def find_match(files: Sequence[NamedT], expected_name: str) -> NamedT | None:
    """An exact (case/space-insensitive) match wins; otherwise a browser-renamed copy."""
    wanted = normalise_name(expected_name)
    exact = next((f for f in files if normalise_name(f.filename) == wanted), None)
    return exact or next((f for f in files if _without_browser_copy(normalise_name(f.filename)) == wanted), None)
