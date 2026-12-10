"""Academic terms. Canonical key: ``YYYY-VT`` (spring) or ``YYYY-HT`` (autumn)."""

from __future__ import annotations

import re

TERM_KEY = re.compile(r"^(\d{4})-(VT|HT)$")

_SPRING = r"(?:vt|vår(?:en|terminen)?|spring(?:\s+(?:semester|term))?)"
_AUTUMN = (
    r"(?:ht|höst(?:en|terminen)?|autumn(?:\s+(?:semester|term))?"
    r"|fall(?:\s+(?:semester|term))?)"
)
_TERM_TEXT = re.compile(
    rf"\b(?P<season>{_SPRING}|{_AUTUMN})\s*(?:-|–)?\s*(?P<year>(?:19|20)\d{{2}}|\d{{2}})\b",
    re.IGNORECASE,
)
_SPRING_RE = re.compile(rf"^{_SPRING}$", re.IGNORECASE)


def term_key(year: int, season: str) -> str:
    season = season.upper()
    if season not in ("VT", "HT"):
        raise ValueError(f"unknown season {season!r}")
    return f"{year:04d}-{season}"


def from_susa(code: str) -> str:
    """Susa-navet/Ladok style term code: ``20262`` -> ``2026-HT``, ``20271`` -> ``2027-VT``."""
    if not re.fullmatch(r"\d{5}", code) or code[4] not in "12":
        raise ValueError(f"not a term code: {code!r}")
    return term_key(int(code[:4]), "VT" if code[4] == "1" else "HT")


def parse_term(text: str) -> str | None:
    """Find a term in free text: 'Hösten 2025', 'höstterminen 2025', 'HT25', 'Spring 2026'."""
    if not text:
        return None
    m = _TERM_TEXT.search(text)
    if not m:
        return None
    year = int(m.group("year"))
    if year < 100:
        year += 2000
    season = "VT" if _SPRING_RE.match(m.group("season").strip()) else "HT"
    return term_key(year, season)


def sort_key(term: str) -> tuple[int, int]:
    m = TERM_KEY.match(term)
    if not m:
        return (0, 0)
    return (int(m.group(1)), 0 if m.group(2) == "VT" else 1)
