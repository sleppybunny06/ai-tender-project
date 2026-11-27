"""Annexures and forms the bidder fills in, with the page where each form starts."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText
from app.reading.sections import SNIPPET_MAX

_CANDIDATE = re.compile(
    r"^\s*(annexure|annex|appendix|proforma|format|form)(?:\s*[-–:.]\s*|\s+)(?:no\.?\s*)?([A-Z]|[IVXL]+|\d+)\b[\s\-–:.]*(.*)$",
    re.IGNORECASE,
)
_CONTENTS = re.compile(r"(?:\.{3,}|…+)\s*\d+\s*$")  # "Annexure-A ........ 4" on a contents page
LINE_MAX = 100
TOP_LINES = 6  # a form's own heading is among the first lines of its page


@dataclass
class Annexure:
    title: str
    page: int
    snippet: str


def extract_annexures(pages: list[PageText]) -> list[Annexure]:
    """One annexure per label (Annexure-A, Form-3, ...), preferring the page where its form starts."""
    occurrences: dict[str, list[tuple[bool, int, int, Annexure]]] = {}
    for page in pages:
        lines = page.text.split("\n")
        rank = 0
        for index, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue
            rank += 1
            if len(stripped) > LINE_MAX or _CONTENTS.search(stripped) or not (match := _CANDIDATE.match(stripped)):
                continue
            keyword, ident, rest = match.groups()
            if keyword.lower() == "form" and rest[:1].islower():
                continue  # "Form a part of ..." is a sentence, not a form
            label = f"{keyword.capitalize()}-{ident.upper()}"
            rest = rest.strip(" -–:.\t")
            snippet = stripped
            if not rest:
                following = next((l.strip() for l in lines[index + 1:] if l.strip()), "")
                if following and len(following) <= LINE_MAX:
                    rest, snippet = following, f"{stripped}\n{following}"
            title = f"{label}: {rest}" if rest else label
            occurrences.setdefault(label, []).append((rank <= TOP_LINES, page.page, index, Annexure(title, page.page, snippet[:SNIPPET_MAX])))

    chosen = []
    for found in occurrences.values():
        top = [o for o in found if o[0]]
        chosen.append(top[0] if top else found[-1])
    return [o[3] for o in sorted(chosen, key=lambda o: (o[1], o[2]))]
