"""Eligibility criteria: GeM's labelled lines, and a numbered "eligibility criteria" section."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText
from app.reading.sections import SNIPPET_MAX, list_items_under, normalise

_I = re.IGNORECASE
_PREFIX = r"^\s*(?:[^A-Za-z\n]*/\s*)?"
# (label pattern, how the criterion reads); "{years}" is the label's year count when it has one.
_GEM_LABELS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(_PREFIX + r"Minimum\s+Average\s+Annual\s+Turnover\s+of\s+the\s+bidder(?:\s*\(\s*For\s+(\d+)\s+Years?\s*\))?", _I),
        "Minimum average annual turnover{years}: {value}",
    ),
    (re.compile(_PREFIX + r"Years\s+of\s+Past\s+Experience\s+Required\s+for\s+same\s*/\s*similar\s+service", _I), "Past experience required: {value}"),
    (re.compile(_PREFIX + r"MSE\s+Exemption\s+for\s+Years\s+of\s+Experience\s+and\s+Turnover", _I), "MSE exemption from experience and turnover: {value}"),
    (re.compile(_PREFIX + r"Startup\s+Exemption\s+for\s+Years\s+of\s+Experience\s+and\s+Turnover", _I), "Startup exemption from experience and turnover: {value}"),
]
_SECTION = re.compile(r"eligibility\s+criteria|qualification\s+criteria|pre-?qualification|minimum\s+(?:eligibility|qualifying)\s+criteria", _I)
NEXT_LINE_MAX = 60


@dataclass
class Criterion:
    text: str
    page: int
    snippet: str


def _gem(pages: list[PageText]) -> list[Criterion]:
    criteria = []
    for page in pages:
        lines = page.text.split("\n")
        for index, line in enumerate(lines):
            for pattern, template in _GEM_LABELS:
                if not (match := pattern.match(line)):
                    continue
                value = line[match.end():].strip(" :-–\t")
                snippet = line.strip()
                if not value:
                    following = next((l.strip() for l in lines[index + 1:] if l.strip()), "")
                    if not following or len(following) > NEXT_LINE_MAX:
                        continue
                    value, snippet = following, f"{snippet}\n{following}"
                years = f" ({match.group(1)} years)" if match.groups() and match.group(1) else ""
                criteria.append(Criterion(template.format(years=years, value=value), page.page, snippet[:SNIPPET_MAX]))
    return criteria


def extract_eligibility(pages: list[PageText]) -> list[Criterion]:
    found = _gem(pages) + [Criterion(i.text, i.page, i.snippet) for i in list_items_under(pages, _SECTION)]
    seen: set[str] = set()
    result = []
    for criterion in found:
        if (key := normalise(criterion.text)) not in seen:
            seen.add(key)
            result.append(criterion)
    return result
