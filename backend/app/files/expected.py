"""Matching uploaded files to the document names a portal listed for a tender."""

import re
from collections.abc import Sequence
from typing import Protocol, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tender, TenderFile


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


async def all_expected_received(session: AsyncSession, tender: Tender) -> bool:
    """Whether every name on the tender's expected list has a live tender document."""
    documents = list(
        await session.scalars(
            select(TenderFile).where(
                TenderFile.tender_id == tender.id,
                TenderFile.company_id == tender.company_id,
                TenderFile.kind == "tender_document",
                TenderFile.removed_at.is_(None),
            )
        )
    )
    return all(find_match(documents, name) is not None for name in tender.expected_documents or [])
