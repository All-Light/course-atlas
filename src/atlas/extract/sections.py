"""Section segmentation: a heading lexicon plus a fuzzy classifier.

Swedish syllabi share one skeleton because the Higher Education Ordinance (HF 6:15)
prescribes their content: level, credits, outcomes, content, assessment, grading,
entry requirements. That makes heading-based segmentation reliable for most sources;
only documents without usable headings need a model.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..text import normalize_for_match
from .document import FLAT, HEADINGS, Document, Section

# fmt: off
CANONICAL: dict[str, list[str]] = {
    "entry_requirements": [
        "behörighet", "behörighetskrav", "förkunskapskrav", "särskild behörighet",
        "förkunskaper", "entry requirements", "prerequisites", "eligibility",
        "requirements", "admission requirements", "specific entry requirements",
    ],
    "learning_outcomes": [
        "mål", "lärandemål", "kursens mål", "förväntade studieresultat",
        "förväntade lärandemål", "learning outcomes", "intended learning outcomes",
        "expected learning outcomes", "course objectives", "objectives", "aim", "aims",
    ],
    "content": [
        "innehåll", "kursens innehåll", "kursinnehåll", "huvudsakligt innehåll",
        "content", "course content", "main content", "contents",
    ],
    "instruction": [
        "undervisning", "undervisningsformer", "arbetsformer", "undervisningens upplägg",
        "instruction", "teaching", "teaching methods", "forms of teaching",
        "teaching and learning activities", "mode of instruction",
    ],
    "assessment": [
        "examination", "examinationsformer", "examinationsform", "bedömning",
        "former för bedömning", "prov", "examinationsformer och betyg",
        "assessment", "examination formats", "forms of examination", "modes of assessment",
    ],
    "grading": [
        "betygsskala", "betyg", "betygsgrader", "betygskriterier",
        "grading scale", "grading system", "grading", "grades", "grading criteria",
    ],
    "other_directives": [
        "övriga föreskrifter", "övrigt", "övriga bestämmelser",
        "other directives", "other regulations", "additional information", "other",
    ],
    "transitional": [
        "övergångsbestämmelser", "övergångsregler", "transitional provisions",
        "transitional arrangements",
    ],
    "reading_list": [
        "kurslitteratur", "litteratur", "litteraturlista", "läsanvisningar",
        "reading list", "literature", "course literature", "required reading",
    ],
    "level": [
        "nivå", "utbildningsnivå", "huvudområde", "huvudområden och fördjupningsnivå",
        "level", "main field of study", "main fields of study and progression level",
    ],
    "decision": [
        "beslut", "fastställande", "fastställd", "beslutad", "decision", "approved",
        "confirmation",
    ],
    "credits": ["omfattning", "högskolepoäng", "credits", "scope"],
}
# fmt: on

_INDEX: list[tuple[str, str]] = [
    (key, normalize_for_match(v)) for key, vs in CANONICAL.items() for v in vs
]
_HEADING_LINE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_BOLD_LINE = re.compile(r"^\*\*(.+?)\*\*:?$")


def classify_heading(text: str) -> tuple[str | None, float]:
    """Map a heading to a canonical section key with a confidence in [0, 1]."""
    norm = normalize_for_match(re.sub(r"^\d+(\.\d+)*\s*", "", text))
    if not norm or len(norm) > 80:
        return None, 0.0
    best_key, best = None, 0.0
    for key, variant in _INDEX:
        if norm == variant:
            return key, 1.0
        score = SequenceMatcher(None, norm, variant).ratio()
        if norm.startswith(variant + " ") or norm.endswith(" " + variant):
            score = max(score, 0.9)
        if score > best:
            best_key, best = key, score
    return (best_key, best) if best >= 0.8 else (None, best)


def segment_markdown(markdown: str, lang: str, min_score: float = 0.8) -> Document:
    """Split Markdown on headings (or bold-only lines) that classify as syllabus sections."""
    doc = Document(lang=lang, structure=FLAT)
    current = Section(key="preamble", text="", heading=None, score=1.0)
    buffer: list[str] = []
    found = 0

    def flush() -> None:
        current.text = "\n".join(buffer).strip()
        if not current.text:
            return
        if current.key == "preamble":
            doc.sections.setdefault("preamble", current)
        else:
            doc.add(current)

    for line in markdown.splitlines():
        stripped = line.strip()
        m = _HEADING_LINE.match(stripped) or _BOLD_LINE.match(stripped)
        heading = (m.group(2) if m and m.re is _HEADING_LINE else m.group(1)) if m else None
        if heading:
            key, score = classify_heading(heading)
            if key and score >= min_score:
                flush()
                found += 1
                current = Section(key=key, text="", heading=heading, score=score)
                buffer = []
                continue
        buffer.append(line)
    flush()
    if found:
        doc.structure = HEADINGS
    return doc
