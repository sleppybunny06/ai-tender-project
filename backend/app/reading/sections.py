"""Shared reading helpers: labels that may wrap over lines, and numbered lists under a heading."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText

SNIPPET_MAX = 300
WRAPPED_LINE_MIN = 55  # a line this long that stops mid-sentence was wrapped
_ITEM = re.compile(
    r"^\s*(\(?\d{1,2}[.)]|\(?[a-z][.)]|\(?(?:i{1,3}|iv|vi{0,3}|ix|x{1,2})[.)]|[•●▪\-*])\s+(\S.*)$"
)
# What may come before a heading at the start of its line: "3.", "(b)", "Section II -".
_HEADING_LEAD = re.compile(
    r"^\s*(?:(?:section|part|chapter|clause)\s+[\w.-]+\s*[:.\-–]?\s*)?(?:\(?[0-9a-z]{1,4}[.)]\s*)*", re.IGNORECASE
)
# Before a label: an optional serial number, then an optional Hindi label ending in "/" (GeM writes
# "हिंदी/English"; its Hindi often comes out with stray Latin letters, so any text containing
# Devanagari counts), or a bare "/" when the Hindi sits on the line above.
LABEL_PREFIX = r"^\s*(?:\(?[0-9ivxa-h]{1,4}[.),]+\s*)?(?:[^\n]*[ऀ-ॿ][^\n]*/\s*|/\s*)?"
LABEL_SPAN = 3  # GeM wraps a long label over up to three lines
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$", re.IGNORECASE)
_TRAILING = re.compile(r"[\s.;:,]+$")


@dataclass
class LabelMatch:
    first: int  # index of the line the label starts on
    last: int  # index of the line it ends on
    rest: str  # what follows the label on its last line
    groups: tuple


def match_label(lines: list[str], index: int, pattern: re.Pattern) -> LabelMatch | None:
    """`pattern` (built on LABEL_PREFIX, with \\s+ between words) matched from line `index`,
    across up to LABEL_SPAN lines."""
    window = "\n".join(lines[index:index + LABEL_SPAN])
    match = pattern.match(window)
    if match is None:
        return None
    end = window.find("\n", match.end())
    rest = window[match.end():end if end != -1 else len(window)]
    return LabelMatch(index, index + window.count("\n", 0, match.end()), rest, match.groups())


def next_line(lines: list[str], after: int) -> str | None:
    """The first non-empty line after index `after`, stripped."""
    return next((line.strip() for line in lines[after + 1:] if line.strip()), None)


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


def _level(marker: str) -> int:
    """List levels: 1. above a. / i. above bullets."""
    if any(c.isdigit() for c in marker):
        return 0
    return 2 if marker in "•●▪-*" else 1


def _mostly_devanagari(line: str) -> bool:
    devanagari = sum("ऀ" <= c <= "ॿ" for c in line)
    latin = sum(c.isascii() and c.isalpha() for c in line)
    return devanagari > 0 and devanagari >= 2 * latin


def _item_follows(window: list[tuple[int, str]], level: int, lookahead: int = 3) -> bool:
    """Whether an item at `level` comes within the next few lines: a note or a running header
    between two items doesn't end the list."""
    seen = 0
    for _, line in window:
        if not line.strip() or _PAGE_NUMBER.match(line):
            continue
        if (match := _ITEM.match(line)) and _level(match.group(1)) == level:
            return True
        seen += 1
        if seen >= lookahead:
            return False
    return False


def _collect(lines: list[tuple[int, str]], start: int, max_lines: int) -> list[ListItem]:
    items: list[tuple[int, list[str], list[str]]] = []  # page, text parts, original lines
    level = 0
    window = lines[start:start + max_lines]
    for position, (page, line) in enumerate(window):
        if not line.strip() or _PAGE_NUMBER.match(line):
            continue
        if match := _ITEM.match(line):
            marker_level = _level(match.group(1))
            if not items:
                level = marker_level
            elif marker_level > level:  # a sub-item belongs to the item above it
                items[-1][1].append(match.group(2).strip())
                items[-1][2].append(line.strip())
                continue
            elif marker_level < level:  # back up a level: the list has ended
                break
            items.append((page, [match.group(2).strip()], [line.strip()]))
            continue
        if is_heading(line):
            break
        if not items:
            continue  # an introduction between the heading and the first item
        if _mostly_devanagari(line):
            continue  # a bilingual notice repeats each item in Hindi
        if _continues(items[-1][2][-1], line):
            items[-1][1].append(line.strip())
            items[-1][2].append(line.strip())
            continue
        if _item_follows(window[position + 1:], level):
            continue  # "Note: ..." between two items
        break  # ordinary text after the list
    return [
        ListItem(" ".join(" ".join(parts).split()), page, "\n".join(original)[:SNIPPET_MAX])
        for page, parts, original in items
    ]


def _introduces_list(line: str, heading: re.Pattern) -> bool:
    """A heading line ("3. ELIGIBILITY CRITERIA") or a line introducing a list ("...the following
    documents:"); not the same words in the middle of a sentence."""
    rest = line[_HEADING_LEAD.match(line).end():]
    if rest[:1].isupper() and heading.match(rest):  # a wrapped sentence starts in lower case
        return True
    return line.rstrip().endswith(":") and heading.search(line) is not None


def list_items_under(pages: list[PageText], heading: re.Pattern, max_lines: int = 60) -> list[ListItem]:
    """The numbered or bulleted items after the first heading matching `heading` that has any.

    A heading that leads nowhere (a contents page) falls through to its next occurrence.
    """
    lines = [(page.page, line) for page in pages for line in page.text.split("\n")]
    for index, (_, line) in enumerate(lines):
        if _introduces_list(line, heading) and (items := _collect(lines, index + 1, max_lines)):
            return items
    return []
