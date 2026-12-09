"""Eligibility criteria: GeM's labelled lines, and a numbered "eligibility criteria" section."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText
from app.reading.sections import LABEL_PREFIX, SNIPPET_MAX, list_items_under, match_label, next_line, normalise

_I = re.IGNORECASE
_TURNOVER_YEARS = r"(?:\s*\(\s*For\s+(?:the\s+last\s+)?(\d+)\s+(?:Financial\s+)?Years?\s*\))?"
_EXEMPTION = r"\s+(?:Exemption|Relaxation)\s+for\s+Years\s+of\s+Experience\s+and\s+Turnover"
# (label pattern, how the criterion reads); "{years}" is the label's year count when it has one.
# GeM labels wrap over lines, and older bids say "Exemption" where newer ones say "Relaxation".
_GEM_LABELS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(LABEL_PREFIX + r"Minimum\s+Average\s+Annual\s+Turnover\s+of\s+the\s+bidder" + _TURNOVER_YEARS, _I),
        "Minimum average annual turnover{years}: {value}",
    ),
    (
        re.compile(LABEL_PREFIX + r"Years\s+of\s+Past\s+Experience\s+Required\s+for\s+same\s*/\s*similar\s+service", _I),
        "Past experience required: {value}",
    ),
    (
        re.compile(LABEL_PREFIX + r"Past\s+Experience\s+of\s+Similar\s+Services?\s+required", _I),
        "Past experience of similar services required: {value}",
    ),
    (re.compile(LABEL_PREFIX + r"MSE" + _EXEMPTION, _I), "MSE exemption from experience and turnover: {value}"),
    (re.compile(LABEL_PREFIX + r"Startup" + _EXEMPTION, _I), "Startup exemption from experience and turnover: {value}"),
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
        for index in range(len(lines)):
            for pattern, template in _GEM_LABELS:
                if not (hit := match_label(lines, index, pattern)):
                    continue
                value = hit.rest.strip(" :-–\t")
                snippet = "\n".join(line.strip() for line in lines[hit.first:hit.last + 1])
                if not value:
                    following = next_line(lines, hit.last)
                    if not following or len(following) > NEXT_LINE_MAX:
                        continue
                    value, snippet = following, f"{snippet}\n{following}"
                years = f" ({hit.groups[0]} years)" if hit.groups and hit.groups[0] else ""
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
