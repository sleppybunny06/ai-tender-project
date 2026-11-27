"""Numbered lists under a heading, shared by required documents and eligibility criteria."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText

SNIPPET_MAX = 300
WRAPPED_LINE_MIN = 55  # a line this long that stops mid-sentence was wrapped
_ITEM = re.compile(
    r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-z][.)]|\(?(?:i{1,3}|iv|vi{0,3}|ix|x{1,2})[.)]|[•●▪\-*])\s+(\S.*)$"
)
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$", re.IGNORECASE)
_TRAILING = re.compile(r"[\s.;:,]+$")


@dataclass
class ListItem:
    text: str
    page: int
    snippet: str


def normalise(text: str) -> str:
    """For de-duplicating: lower case, single spaces, no trailing punctuation."""
    return _TRAILING.sub("", " ".join(text.lower().split()))


def is_heading(line: str) -> bool:
    """A short, mostly upper-case line that is not a list item: "DOCUMENTS TO BE SUBMITTED (Technical Bid)"."""
    s = line.strip()
    if not s or len(s) >= 80 or _ITEM.match(s):
        return False
    letters = [c for c in s if c.isascii() and c.isalpha()]
    return len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) >= 0.6


def _continues(previous: str, line: str) -> bool:
    """Whether a plain line is the wrapped rest of the item above it.

    PDF text loses indentation, so besides an indented line this takes a line that starts mid-
    sentence (lower case, a digit, a bracket), or any line after a long one that ended mid-sentence.
    """
    first = line.strip()[:1]
    if line[:1].isspace() or first.islower() or first.isdigit() or first in "([":
        return True
    return len(previous) >= WRAPPED_LINE_MIN and previous.rstrip()[-1:] not in ".;:!?"


def _collect(lines: list[tuple[int, str]], start: int, max_lines: int) -> list[ListItem]:
    items: list[tuple[int, list[str], list[str]]] = []  # page, text parts, original lines
    for page, line in lines[start:start + max_lines]:
        if not line.strip() or _PAGE_NUMBER.match(line):
            continue
        if match := _ITEM.match(line):
            items.append((page, [match.group(1).strip()], [line.strip()]))
            continue
        if is_heading(line):
            break
        if not items:
            continue  # an introduction between the heading and the first item
        if _continues(items[-1][2][-1], line):
            items[-1][1].append(line.strip())
            items[-1][2].append(line.strip())
            continue
        break  # ordinary text after the list
    return [
        ListItem(" ".join(" ".join(parts).split()), page, "\n".join(original)[:SNIPPET_MAX])
        for page, parts, original in items
    ]


def list_items_under(pages: list[PageText], heading: re.Pattern, max_lines: int = 60) -> list[ListItem]:
    """The numbered or bulleted items after the first line matching `heading` that has any.

    A heading that leads nowhere (a contents page) falls through to its next occurrence.
    """
    lines = [(page.page, line) for page in pages for line in page.text.split("\n")]
    for index, (_, line) in enumerate(lines):
        if heading.search(line) and (items := _collect(lines, index + 1, max_lines)):
            return items
    return []
