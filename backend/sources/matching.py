"""Keyword matching on tender titles, and the company's starting keyword list."""

import re
from functools import lru_cache

# Keywords of this length or shorter (SMS, UPS, AMC, ERP) match whole words only, so "UPS" doesn't hit "groups".
SHORT_KEYWORD = 4

# The company's work, from its category list (2026-11-24). Seeded with `python -m app.cli seed-keywords`;
# users add or remove keywords on the watch list afterwards.
DEFAULT_KEYWORDS = [
    # Audio & visual equipment and accessories
    "audio visual", "audio-visual", "projector", "video wall", "LED display", "PA system", "sound system", "smart class",
    # Computer hardware
    # (not bare "UPS": in Jharkhand titles it usually means "Upgraded Primary School")
    "computer", "desktop", "laptop", "printer", "scanner", "server", "online UPS", "UPS system", "IT equipment",
    # Computer hardware maintenance
    "AMC", "annual maintenance", "comprehensive maintenance",
    # Empanelment
    "empanelment",
    # SMS service
    "SMS", "bulk SMS",
    # Social media and call centre services
    "social media", "call centre", "call center", "help desk", "helpdesk",
    # Software, development software, ERP
    "software", "ERP", "application development", "mobile app", "web application",
    # Labour and manpower services
    "manpower", "outsourcing", "data entry operator", "skilled", "semi-skilled",
    # Photographers and cinematographers
    "photography", "photographer", "videography", "cinematograph",
    # Website development
    "website", "web portal", "web development",
]


_SEPARATORS = re.compile(r"[\s\-]+")


def _normalise(text: str) -> str:
    """Lower-case, and treat hyphens and runs of spaces alike ("multi-function" == "multi function")."""
    return _SEPARATORS.sub(" ", text.lower()).strip()


@lru_cache(maxsize=4096)
def _pattern(keyword: str) -> re.Pattern:
    normalised = _normalise(keyword)
    word = re.escape(normalised)
    if len(normalised) <= SHORT_KEYWORD:
        return re.compile(rf"(?<![a-z0-9]){word}(?![a-z0-9])")
    return re.compile(word)


def matches_any(text: str | None, keywords: list[str]) -> bool:
    if not text or not keywords:
        return False
    normalised = _normalise(text)
    return any(k.strip() and _pattern(k).search(normalised) for k in keywords)
