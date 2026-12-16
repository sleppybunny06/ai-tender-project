"""The evidence engine every AI module shares: one shape for "where does this claim come from", and the check
that the quoted text really is in the document.

A claim is `verified` only when its quote is found in the extracted text of the cited document. A quote on a
different page of the same document (clauses run across pages; models cite the page before) is verified with the
page corrected. A quote found nowhere is `unverified`: the claim is kept for a person to review, never presented
as verified, and never replaced by a guess. A claim with no quote at all is `no_source`.
"""

import html
import re
from typing import Literal

from pydantic import BaseModel

from app.reading.convert import PageText

EvidenceStatus = Literal["verified", "unverified", "no_source"]
MIN_RELOCATE_CHARS = 12  # shorter quotes ("EMD") match too many pages to move a citation on their strength

_SPACE = re.compile(r"\s+")
# OCR and models disagree on quote marks, dashes and the rupee sign; compare without them.
_NOISE = re.compile(r"[\s\"'“”‘’`´\-–—_|•·.,:;()\[\]₹]+")


class Evidence(BaseModel):
    """Where a claim comes from. `source` is "tender" (a tender file), "library" (a company document),
    "profile" (the company profile) or "computed" (a backend calculation)."""

    source: Literal["tender", "library", "profile", "computed"]
    document_id: str | None = None
    file_name: str | None = None
    page: int | None = None
    quote: str = ""
    value: str | None = None
    status: EvidenceStatus = "no_source"
    note: str | None = None


def squash(text: str) -> str:
    return _NOISE.sub("", text).lower()


def quote_found(quote: str, pages: list[PageText], page: int) -> bool:
    """Whether the quote is on that page (ignoring spacing, case and punctuation, which OCR and models both change)."""
    wanted = squash(quote)
    return bool(wanted) and any(p.page == page and wanted in squash(p.text) for p in pages)


def locate(quote: str, pages: list[PageText], page: int | None) -> tuple[EvidenceStatus, int | None]:
    """(status, page): the cited page when the quote is there, else the page it is on, else unverified."""
    wanted = squash(quote or "")
    if not wanted:
        return "no_source", page
    if page is not None and quote_found(quote, pages, page):
        return "verified", page
    if len(wanted) >= MIN_RELOCATE_CHARS:
        by_distance = sorted(pages, key=lambda p: abs(p.page - (page or 0)))
        for candidate in by_distance:
            if wanted in squash(candidate.text):
                return "verified", candidate.page
    return "unverified", page


def check(evidence: Evidence, pages: list[PageText]) -> Evidence:
    """The evidence with its status set from the document's pages (and its page corrected when needed)."""
    status, page = locate(evidence.quote, pages, evidence.page)
    note = evidence.note
    if status == "verified" and page != evidence.page:
        note = f"Quote found on page {page}, not the cited page {evidence.page}."
    elif status == "unverified":
        note = "The quoted text was not found in the document; check it before relying on it."
    return evidence.model_copy(update={"status": status, "page": page, "note": note})


def attr(value: str) -> str:
    """A value safe inside a double-quoted XML attribute (file names come from uploads and portals)."""
    return html.escape(value or "", quote=True)


def fence(text: str) -> str:
    """Untrusted text safe inside an XML-ish tag: a document can't close our tags and open its own."""
    return (text or "").replace("</", "<​/")
