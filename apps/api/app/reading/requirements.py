"""The documents a bidder must submit: from GeM's "Document required from seller", from a numbered
"documents to be submitted" section, and from sentences elsewhere that ask for a document."""

import re
from dataclasses import dataclass

from app.reading.convert import PageText
from app.reading.sections import LABEL_PREFIX, SNIPPET_MAX, is_heading, list_items_under, match_label, normalise

_I = re.IGNORECASE
# Ordered: the first match wins. Every type is one of app.library.routes.STARTER_DOC_TYPES.
DOC_TYPE_KEYWORDS: list[tuple[str, re.Pattern]] = [
    ("No-blacklisting declaration", re.compile(r"black ?list|debar", _I)),
    ("Power of attorney", re.compile(r"power of attorney", _I)),
    ("Labour licence", re.compile(r"labou?r licen[cs]e|\bclra\b", _I)),
    ("EPF registration", re.compile(r"\bepf\b|provident fund|\bpf\b", _I)),
    ("ESI registration", re.compile(r"\besic?\b|state insurance", _I)),
    ("GST certificate", re.compile(r"\bgst(in)?\b|goods and services tax", _I)),
    ("PAN card", re.compile(r"\bpan\b|permanent account number", _I)),
    ("MSME/Udyam certificate", re.compile(r"\bmsme\b|\budyam\b|\bnsic\b|\bmse\b", _I)),
    ("ISO certificate", re.compile(r"\biso\b", _I)),
    ("Audited balance sheet", re.compile(r"balance sheet|audited (accounts|financial)|profit (and|&) loss", _I)),
    ("CA turnover certificate", re.compile(r"turnover", _I)),
    ("Experience certificate", re.compile(r"experience|past performance|completion certificate|similar (nature )?works?", _I)),
    ("Work order", re.compile(r"work orders?|purchase orders?|letter of award", _I)),
    ("Incorporation certificate", re.compile(r"incorporation|partnership deed", _I)),
]
OTHER = "Other"

_NUMBER_WORDS = {w: n for n, w in enumerate("two three four five six seven eight nine ten".split(), start=2)}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_YEARS = [
    re.compile(r"\b(?:last|preceding|past)\s+" + _NUM + r"\s+(?:\(\w+\)\s+)?(?:financial\s+|consecutive\s+)?years?\b", _I),
    re.compile(r"\b(\d{1,2})\s*\((?:" + "|".join(_NUMBER_WORDS) + r")\)\s*(?:financial\s+)?years?\b", _I),
]
_GEM_LABEL = re.compile(LABEL_PREFIX + r"Documents?\s+required\s+from\s+seller(?:[ \t]*:)?", _I)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_LIST_HEADING = re.compile(
    r"documents?\s+(?:to\s+be\s+)?(?:submitted|uploaded)|documents\s+required|list\s+of\s+documents|check\s?list"
    r"|following\s+documents",
    _I,
)
_SUBMIT = re.compile(r"\b(?:submi|upload|furnish|enclos|attach)\w*|\bcopy of\b", _I)
_SENTENCE_END = re.compile(r"(?<=[.;?!])\s+")
GEM_VALUE_MAX_LINES = 6
MENTION_MAX = 500


@dataclass
class Requirement:
    text: str
    doc_type: str
    years_required: int | None
    page: int
    snippet: str
    from_list: bool


def doc_type_for(text: str) -> str:
    return next((doc_type for doc_type, pattern in DOC_TYPE_KEYWORDS if pattern.search(text)), OTHER)


def years_required(text: str) -> int | None:
    for pattern in _YEARS:
        if match := pattern.search(text):
            value = match.group(1).lower()
            return int(value) if value.isdigit() else _NUMBER_WORDS[value]
    return None


def _requirement(text: str, page: int, snippet: str, from_list: bool) -> Requirement:
    return Requirement(text, doc_type_for(text), years_required(text), page, snippet[:SNIPPET_MAX], from_list)


def _gem_list(pages: list[PageText]) -> list[Requirement]:
    for page in pages:
        lines = page.text.split("\n")
        for index in range(len(lines)):
            if not (hit := match_label(lines, index, _GEM_LABEL)):
                continue
            parts = [hit.rest.strip()]
            for following in lines[hit.last + 1:hit.last + 1 + GEM_VALUE_MAX_LINES]:
                stripped = following.strip()
                if not stripped or stripped.startswith("*") or _DEVANAGARI.search(stripped):
                    break  # the note below the list, or GeM's next bilingual label
                parts.append(stripped)
            value = " ".join(p for p in parts if p)
            label = " ".join(line.strip() for line in lines[hit.first:hit.last + 1])
            snippet = f"{label}\n{value}"
            return [_requirement(t.strip(), page.page, snippet, True) for t in value.split(",") if t.strip()]
    return []


def _sentences(page: PageText) -> list[str]:
    blocks: list[list[str]] = [[]]
    for line in page.text.split("\n"):
        if is_heading(line) or not line.strip():
            blocks.append([])
        else:
            blocks[-1].append(line.strip())
    return [s.strip() for block in blocks if block for s in _SENTENCE_END.split(" ".join(block)) if s.strip()]


def extract_requirements(pages: list[PageText]) -> list[Requirement]:
    listed = _gem_list(pages) + [
        _requirement(item.text, item.page, item.snippet, True) for item in list_items_under(pages, _LIST_HEADING)
    ]
    found_types = {r.doc_type for r in listed}
    listed_texts = [normalise(r.text) for r in listed]
    mentions: list[Requirement] = []
    for page in pages:
        for sentence in _sentences(page):
            doc_type = doc_type_for(sentence)
            if doc_type == OTHER or doc_type in found_types or not _SUBMIT.search(sentence):
                continue
            key = normalise(sentence)
            if any(key in t or t in key for t in listed_texts):
                continue
            found_types.add(doc_type)
            mentions.append(_requirement(sentence[:MENTION_MAX], page.page, sentence, False))

    result: list[Requirement] = []
    seen: set[str] = set()
    for r in listed + mentions:
        if (key := normalise(r.text)) not in seen:
            seen.add(key)
            result.append(r)
    return result
