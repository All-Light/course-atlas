"""Tier 0: deterministic extractors.

Each extractor returns a value, a confidence, and router features. Confidence is not a
guess: it drops when part of the relevant text is left unexplained (a credit amount no
module accounts for, a sentence in the outcomes section that is not an outcome).
"""

from __future__ import annotations

import re
from typing import Any

from ..terms import parse_term
from ..text import clean_text, normalize_for_match
from .document import Document
from .fields import FieldResult

NUM = r"\d+(?:[.,]\d+)?"
CREDIT_UNIT = r"(?:hp|högskolepoäng|credits?|ects(?:\s+credits)?|fup)"
CREDIT_RE = re.compile(rf"({NUM})\s*{CREDIT_UNIT}\b", re.IGNORECASE)
PROGRESSION_RE = re.compile(r"\b(G1N|G1F|G1E|G2F|G2E|GXX|A1N|A1F|A1E|A2E|AXX)\b")

# fmt: off
MONTHS = {
    "januari": 1, "january": 1, "februari": 2, "february": 2, "mars": 3, "march": 3,
    "april": 4, "maj": 5, "may": 5, "juni": 6, "june": 6, "juli": 7, "july": 7,
    "augusti": 8, "august": 8, "september": 9, "oktober": 10, "october": 10,
    "november": 11, "december": 12,
}

OUTCOME_CATEGORIES = {
    "knowledge": ["kunskap och förståelse", "knowledge and understanding"],
    "skills": [
        "färdighet och förmåga", "färdigheter och förmågor", "competence and skills",
        "skills and abilities", "skills and competence",
    ],
    "judgement": [
        "värderingsförmåga och förhållningssätt", "judgement and approach",
        "judgement and approaches", "making judgements", "values and attitudes",
    ],
}
# fmt: on
_ITEM = re.compile(r"^\s*(?:[-*•–·]|\(?\d{1,2}[.)]|\(?[a-z][.)])\s+(?P<text>.+)$")
_TRAILING = re.compile(r"(?:[;,.]|\s+(?:och|samt|and|or|eller))+\s*$", re.IGNORECASE)


def to_float(text: str) -> float:
    return float(text.replace(",", "."))


# -- simple fields -------------------------------------------------------------------


def credits(doc: Document, catalog_credits: float | None) -> FieldResult:
    meta = doc.meta.get("credits", "")
    text = meta or doc.text("credits") or doc.text("preamble")
    m = CREDIT_RE.search(clean_text(text))
    if not m:
        return FieldResult("credits", None, "rule", 0.0, notes=["no credit amount found"])
    value = to_float(m.group(1))
    return FieldResult("credits", value, "rule", 0.97 if meta else 0.8, evidence=[m.group(0)])


def level(doc: Document) -> FieldResult:
    text = " ".join(
        x
        for x in (doc.meta.get("level", ""), doc.meta.get("main_fields", ""), doc.text("level"))
        if x
    )
    if not text:
        text = doc.text("preamble")
    low = text.casefold()
    cycle = None
    if re.search(r"avancerad nivå|second[- ]cycle|advanced level", low):
        cycle = "second"
    elif re.search(r"grundnivå|first[- ]cycle|basic level", low):
        cycle = "first"
    elif re.search(r"forskarnivå|third[- ]cycle|doctoral", low):
        cycle = "third"
    fields: list[dict[str, str]] = []
    for part in re.split(r"[;\n]|,\s(?=[A-ZÅÄÖ])", doc.meta.get("main_fields", "")):
        m = PROGRESSION_RE.search(part)
        name = PROGRESSION_RE.sub("", part).strip(" ,:()")
        if name:
            fields.append({"field": name, **({"progression": m.group(1)} if m else {})})
    progression = sorted(set(PROGRESSION_RE.findall(text)))
    if cycle is None and progression:
        cycle = "second" if progression[0].startswith("A") else "first"
    value: dict[str, Any] = {}
    if cycle:
        value["cycle"] = cycle
    if fields:
        value["main_fields"] = fields
    elif progression:
        value["progression"] = progression
    conf = 0.95 if cycle and (fields or progression) else 0.7 if cycle else 0.0
    return FieldResult("level", value or None, "rule", conf, evidence=[text[:200]] if text else [])


GRADING_SCALES = ("U-3-4-5", "U-G-VG", "A-F", "U-G")


def grading(doc: Document) -> FieldResult:
    text = doc.meta.get("grading") or doc.text("grading")
    source = "section" if text else "full text"
    if not text:
        text = doc.full_text
    low = normalize_for_match(text)
    found: list[str] = []
    if re.search(
        r"\(5\)|\b3,\s*4,?\s*(?:och|and|or)?\s*5\b|u,\s*3,\s*4,\s*5"
        r"|\b5\b.{0,40}\b4\b.{0,40}\b3\b",
        low,
    ):
        found.append("U-3-4-5")
    if re.search(r"\bvg\b|väl godkänd|pass with distinction \(vg\)", low):
        found.append("U-G-VG")
    if re.search(r"\ba\s*[-–]\s*f\b|\bfx\b|\ba, b, c, d, e\b", low):
        found.append("A-F")
    if (
        not found
        and re.search(r"\bgodkänd\b|\bpass\b|\bg\b", low)
        and re.search(r"underkänd|\bfail\b|\bu\b", low)
    ):
        found.append("U-G")
    if len(found) == 1:
        conf = 0.95 if source == "section" else 0.7
        return FieldResult("grading", found[0], "rule", conf, evidence=[text[:200]])
    note = "no known scale" if not found else f"ambiguous: {', '.join(found)}"
    return FieldResult("grading", None, "rule", 0.1, evidence=[text[:200]], notes=[note])


def parse_date(text: str) -> str | None:
    text = clean_text(text)
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m:
        return m.group(0)
    m = re.search(r"\b(\d{1,2})\s+([A-Za-zåäöÅÄÖ]+)\s+(\d{4})\b", text)
    if m and m.group(2).casefold() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).casefold()]:02d}-{int(m.group(1)):02d}"
    return None


def decision(doc: Document) -> FieldResult:
    by = doc.meta.get("decided_by")
    date_text = doc.meta.get("decided_on") or doc.text("decision")
    on = parse_date(date_text) if date_text else None
    if not on:
        m = re.search(
            r"(?:fastställ\w*|beslut\w*|approved|confirmed)[^.\n]{0,80}?(\d{4}-\d{2}-\d{2})",
            doc.full_text,
            re.IGNORECASE,
        )
        on = m.group(1) if m else None
    value = {k: v for k, v in (("by", by), ("on", on)) if v}
    conf = 0.95 if on and by else 0.75 if on else 0.0
    return FieldResult("decision", value or None, "rule", conf)


def valid_from(doc: Document) -> FieldResult:
    meta = doc.meta.get("valid_from")
    if meta and (term := parse_term(meta)):
        return FieldResult("valid_from", term, "rule", 0.97, evidence=[meta])
    m = re.search(
        r"(?:gäller från|giltig från|gäller fr\.?o\.?m\.?|valid from|applies from)[^.\n]{0,40}",
        doc.full_text,
        re.IGNORECASE,
    )
    term = parse_term(m.group(0)) if m else None
    return FieldResult(
        "valid_from", term, "rule", 0.85 if term else 0.0, evidence=[m.group(0)] if m else []
    )


# -- learning outcomes ---------------------------------------------------------------


def _category(line: str) -> str | None:
    norm = normalize_for_match(line)
    for key, variants in OUTCOME_CATEGORIES.items():
        if any(norm == v or norm.startswith(v) for v in variants):
            return key
    return None


def clean_item(text: str) -> str:
    text = clean_text(text).strip()
    text = re.sub(r"^\*\*|\*\*$", "", text).strip()
    return _TRAILING.sub("", text).strip()


def learning_outcomes(doc: Document) -> FieldResult:
    """Split the outcomes section into items, keeping HF categories when present."""
    text = doc.text("learning_outcomes")
    if not text:
        return FieldResult("learning_outcomes", [], "rule", 0.0, notes=["no outcomes section"])
    items: list[dict[str, str]] = []
    category: str | None = None
    intro: list[str] = []
    leftover: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        bare = re.sub(r"^#+\s*|^\*\*|\*\*:?$", "", line).strip()
        if (cat := _category(bare)) and len(bare) < 60:
            category = cat
            continue
        m = _ITEM.match(line)
        if m:
            item = {"text": clean_item(m.group("text"))}
            if category:
                item["category"] = category
            if item["text"]:
                items.append(item)
        elif items and not line.endswith(":") and line[:1].islower():
            items[-1]["text"] = clean_item(f"{items[-1]['text']} {line}")  # wrapped item
        elif not items:
            intro.append(line)
        else:
            leftover.append(line)
    for i, item in enumerate(items, 1):
        item["id"] = f"LO{i}"
    ordered = [
        {
            "id": it["id"],
            "text": it["text"],
            **({"category": it["category"]} if "category" in it else {}),
        }
        for it in items
    ]
    total = sum(len(x) for x in text.splitlines() if x.strip())
    unexplained = sum(len(x) for x in leftover) + (sum(len(x) for x in intro) if not items else 0)
    ratio = unexplained / total if total else 1.0
    intro_text = " ".join(intro)
    intro_ok = not intro or bool(
        re.search(r"kunna|should be able|be able to|ska|shall", intro_text, re.I)
    )
    if not items:
        conf = 0.05
    else:
        conf = 0.95 - 0.8 * ratio - (0.0 if intro_ok else 0.2)
    return FieldResult(
        "learning_outcomes",
        ordered,
        "rule",
        max(conf, 0.0),
        evidence=[it["text"] for it in ordered],
        features={"unexplained_ratio": round(ratio, 3), "items": float(len(ordered))},
        notes=[f"unparsed line: {x[:80]}" for x in leftover[:3]],
    )


# -- examination modules -------------------------------------------------------------


_CLAUSE_SPLIT = re.compile(r"(?<=[.;])\s+(?=[A-ZÅÄÖ0-9])|\n+")
_MODULE_CODE = re.compile(r"^(?:moment\s*\d+\s*[:.-]|delmoment\s*\d+\s*[:.-]|\d{4}\s+)", re.I)


_NAME_BOILERPLATE = re.compile(
    r"^(?:(?:kursen\s+)?examineras\s+(?:genom|med)\s+|för\s+godkänt\s+(?:slut)?betyg\s+krävs\s+"
    r"(?:att\s+)?|examination\s+(?:is\s+)?(?:by|through)\s+|the\s+course\s+is\s+examined\s+"
    r"(?:by|through)\s+)",
    re.I,
)


def _clean_module_name(name: str) -> str:
    name = re.sub(r"[(,:–-]\s*$", "", name.strip()).strip()
    name = re.sub(r"\(?\b(?:totalt|sammanlagt|in total|total)\s*$", "", name, flags=re.I).strip()
    previous = None
    while previous != name:  # drop connectives left between two modules
        previous = name
        name = re.sub(r"^(?:[),;.]|och\b|samt\b|and\b)\s*", "", name, flags=re.I)
    name = _MODULE_CODE.sub("", name.strip(" ,.;:(")).strip()
    name = _NAME_BOILERPLATE.sub("", name).strip()
    return name[:1].upper() + name[1:] if name else name


def _parse_modules(text: str) -> list[list[list[dict[str, Any]]]]:
    """Modules grouped by paragraph, then by sentence."""
    paragraphs = []
    for para in re.split(r"\n\s*\n", text):
        sentences = []
        for clause in _CLAUSE_SPLIT.split(para):
            clause = re.sub(r"^\s*(?:[-*•–]|\d+[.)])\s+", "", clause)
            found, start = [], 0
            for m in CREDIT_RE.finditer(clause):
                name = _clean_module_name(clause[start : m.start()])
                start = m.end()
                if name:
                    found.append({"name": name, "credits": to_float(m.group(1))})
            if found:
                sentences.append(found)
        if sentences:
            paragraphs.append(sentences)
    return paragraphs


def _nest(sentence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """'Teorin (6 hp) examineras genom skriftligt prov (5 hp) och seminarier (1 hp)':
    a first part whose credits equal the sum of the rest is their parent."""
    if len(sentence) >= 3:
        head, rest = sentence[0], sentence[1:]
        if abs(head["credits"] - sum(m["credits"] for m in rest)) < 0.01:
            return [{**head, "parts": rest}]
    return sentence


def _total(mods: list[dict[str, Any]]) -> float:
    return round(sum(m["credits"] for m in mods), 2)


def modules(doc: Document, course_credits: float | None) -> FieldResult:
    """Examination components with credits, e.g. 'Skriftligt prov (8 hp)'.

    Handles one level of nesting: a sentence whose first part equals the sum of the rest,
    and a paragraph that alone adds up to the course total (an overview followed by a
    breakdown of each part).
    """
    text = clean_text(doc.text("assessment"))
    if not CREDIT_RE.search(text):
        alt = clean_text(doc.text("content"))
        if CREDIT_RE.search(alt):
            text = alt
    mentions = CREDIT_RE.findall(text)
    if not mentions:
        # Nothing to explain: a syllabus that lists no credit-bearing parts has no modules.
        return FieldResult("modules", [], "rule", 0.9, features={"credit_mentions": 0.0})
    paragraphs = [
        [m for sentence in para for m in _nest(sentence)] for para in _parse_modules(text)
    ]
    found = [m for para in paragraphs for m in para]
    structure_note = None
    if course_credits is not None and abs(_total(found) - course_credits) > 0.01:
        whole = [p for p in paragraphs if abs(_total(p) - course_credits) < 0.01]
        if whole:
            found = whole[0]
            structure_note = "overview paragraph used; later paragraphs break it down"
    explained = sum(1 + len(m.get("parts", [])) for m in found)
    coverage = min(explained / len(mentions), 1.0)
    long_names = sum(
        1
        for f in found
        if len(f["name"]) > 90 or re.search(r"\b(?:vardera|each|per)\b", f["name"], re.I)
    )
    conf = 0.92 * (0.6 + 0.4 * coverage) - 0.15 * long_names
    if course_credits is not None and found and abs(_total(found) - course_credits) > 0.01:
        conf -= 0.4
    return FieldResult(
        "modules",
        found,
        "rule",
        max(conf, 0.0),
        evidence=[f["name"] for f in found],
        features={"credit_mentions": float(len(mentions)), "coverage": round(coverage, 3)},
        notes=[structure_note] if structure_note else [],
    )
