"""Model tasks for the fields rules cannot always settle.

Design rules for every task:
- the model quotes, it does not write: outputs are spans copied from the section text;
- the schema is strict and small enough for a 3-8B model with constrained decoding;
- identifiers (course codes, school course codes) are never asked of the model; they are
  looked up deterministically from its quotes afterwards.
"""

from __future__ import annotations

from typing import Any

from .document import HEADINGS, Document, Section
from .fields import FieldResult
from .llm import CachedBackend
from .prerequisites import Index, iter_leaves, resolve_leaf
from .rules import clean_item, to_float
from .sections import CANONICAL

PROMPT_VERSION = "1"
MODEL_CONFIDENCE = 0.92  # prior for a schema-valid model answer; validation does the rest

SYSTEM = (
    "You extract structured data from university course syllabi. Copy text exactly as it "
    "appears in the source: never paraphrase, translate, correct or add information. "
    "Leave out anything the text does not state."
)

OUTCOMES_SCHEMA = {
    "type": "object",
    "properties": {
        "outcomes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": ["knowledge", "skills", "judgement", "none"],
                    },
                },
                "required": ["quote", "category"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["outcomes"],
    "additionalProperties": False,
}

MODULES_SCHEMA = {
    "type": "object",
    "properties": {
        "modules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name_quote": {"type": "string"},
                    "credits_quote": {"type": "string"},
                },
                "required": ["name_quote", "credits_quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["modules"],
    "additionalProperties": False,
}

# fmt: off
LEAF_KINDS = [
    "course", "school_course", "credits", "degree", "basic_eligibility",
    "area_eligibility", "language", "other",
]
# fmt: on
_LEAF = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": LEAF_KINDS},
        "quote": {"type": "string"},
        "concurrent_ok": {"type": "boolean"},
    },
    "required": ["kind", "quote", "concurrent_ok"],
    "additionalProperties": False,
}
_GROUP = {
    "type": "object",
    "properties": {"any_of": {"type": "array", "items": _LEAF}},
    "required": ["any_of"],
    "additionalProperties": False,
}
_ALTERNATIVE = {
    "type": "object",
    "properties": {"all_of": {"type": "array", "items": _GROUP}},
    "required": ["all_of"],
    "additionalProperties": False,
}
# Three fixed levels instead of a recursive schema: small models and constrained
# decoders handle it reliably.
PREREQ_SCHEMA = {
    "type": "object",
    "properties": {
        "alternatives": {"type": "array", "items": _ALTERNATIVE},
        "equivalent_ok": {"type": "boolean"},
    },
    "required": ["alternatives", "equivalent_ok"],
    "additionalProperties": False,
}

GRADING_SCHEMA = {
    "type": "object",
    "properties": {
        "scale": {"type": "string", "enum": ["U-G", "U-G-VG", "U-3-4-5", "A-F", "other"]},
        "quote": {"type": "string"},
    },
    "required": ["scale", "quote"],
    "additionalProperties": False,
}

SECTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "headings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "key": {"type": "string", "enum": [*CANONICAL, "other"]},
                },
                "required": ["line", "key"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["headings"],
    "additionalProperties": False,
}


def _ask(backend: CachedBackend, task: str, user: str, schema: dict) -> dict[str, Any]:
    return backend.complete_json(
        task=task, system=SYSTEM, user=user, schema=schema, version=PROMPT_VERSION
    )


def learning_outcomes(backend: CachedBackend, doc: Document, index: Index) -> FieldResult:
    section = doc.text("learning_outcomes")
    user = (
        f"Below is the learning-outcomes section of a syllabus (language: {doc.lang}).\n"
        "List every intended learning outcome as an exact quote of the words that state it, "
        "without the leading bullet and without the introductory sentence (such as "
        "'Efter godkänd kurs ska studenten kunna' or 'On completion of the course, the "
        "student should be able to'). When one sentence lists several outcomes, each with "
        "its own verb, quote each verb phrase separately.\n"
        "category: the heading the outcome falls under: 'Kunskap och förståelse' / "
        "'Knowledge and understanding' = knowledge; 'Färdighet och förmåga' / 'Competence "
        "and skills' = skills; 'Värderingsförmåga och förhållningssätt' / 'Judgement and "
        "approach' = judgement; none if there is no such heading.\n\n"
        f"<section>\n{section}\n</section>"
    )
    out = _ask(backend, "learning_outcomes", user, OUTCOMES_SCHEMA)
    value = []
    for i, item in enumerate(out.get("outcomes", []), 1):
        entry = {"id": f"LO{i}", "text": clean_item(item["quote"])}
        if item.get("category") and item["category"] != "none":
            entry["category"] = item["category"]
        value.append(entry)
    return FieldResult(
        "learning_outcomes",
        value,
        f"llm:{backend.label}",
        MODEL_CONFIDENCE,
        evidence=[v["text"] for v in value],
    )


def modules(backend: CachedBackend, doc: Document, index: Index) -> FieldResult:
    section = doc.text("assessment") or doc.text("content")
    user = (
        "Below is the examination section of a syllabus. List the examination components "
        "that carry their own credits. For each, quote the component's name exactly and "
        "quote the credit amount exactly as written (for example '7,5 hp' or '8 credits'). "
        "If the text gives no per-component credits, return an empty list.\n\n"
        f"<section>\n{section}\n</section>"
    )
    out = _ask(backend, "modules", user, MODULES_SCHEMA)
    value = []
    for m in out.get("modules", []):
        num = "".join(ch for ch in m["credits_quote"] if ch.isdigit() or ch in ".,")
        try:
            credits = to_float(num.strip(".,"))
        except ValueError:
            continue
        value.append({"name": m["name_quote"].strip(" ,.;:("), "credits": credits})
    return FieldResult(
        "modules",
        value,
        f"llm:{backend.label}",
        MODEL_CONFIDENCE,
        evidence=[v["name"] for v in value],
    )


def prerequisites(backend: CachedBackend, doc: Document, index: Index) -> FieldResult:
    section = doc.text("entry_requirements")
    user = (
        "Below are the entry requirements of a course. Express them as alternatives (one "
        "alternative suffices; use a single alternative unless the text offers several "
        "routes, e.g. 'Alternativ 1: ... Alternativ 2: ...'). Each alternative is all_of: "
        "groups that are all required; inside a group, any_of lists options where one "
        "suffices. Each requirement quotes the exact words that name it: a course title or "
        "code (kind course), a school course such as 'Matematik 4' (school_course), a credit "
        "requirement such as '60 hp inom datavetenskap' (credits), a degree (degree), "
        "studies within a named programme (program), 'grundläggande behörighet' / 'general "
        "entry requirements' (basic_eligibility), an 'områdesbehörighet' "
        "(area_eligibility), a language requirement (language), anything else (other). "
        "concurrent_ok: the text allows taking it at the same time. equivalent_ok: the text "
        "accepts equivalent knowledge.\n\n"
        f"<section>\n{section}\n</section>"
    )
    out = _ask(backend, "prerequisites", user, PREREQ_SCHEMA)
    alternatives = []
    for alt in out.get("alternatives", []):
        groups = []
        for group in alt.get("all_of", []):
            leaves = [resolve_leaf(leaf, index) for leaf in group.get("any_of", [])]
            if leaves:
                groups.append({"any_of": leaves})
        if groups:
            alternatives.append({"all_of": groups})
    reqs: dict[str, Any] = {"alternatives": alternatives}
    if out.get("equivalent_ok"):
        reqs["equivalent_ok"] = True
    value = {"text": section.strip(), "requirements": reqs}
    unresolved = sum(1 for leaf in iter_leaves(reqs) if leaf.get("unresolved"))
    return FieldResult(
        "prerequisites",
        value,
        f"llm:{backend.label}",
        MODEL_CONFIDENCE - 0.05 * min(unresolved, 3),
        features={"unresolved": float(unresolved)},
    )


def grading(backend: CachedBackend, doc: Document, index: Index) -> FieldResult:
    section = doc.text("grading") or doc.text("assessment") or doc.full_text[:4000]
    user = (
        "Which grading scale does this syllabus use? U-G = pass/fail; U-G-VG = fail, pass, "
        "pass with distinction; U-3-4-5 = fail, 3, 4, 5; A-F = ECTS A to F. Quote the words "
        "that state it.\n\n"
        f"<section>\n{section}\n</section>"
    )
    out = _ask(backend, "grading", user, GRADING_SCHEMA)
    scale = out.get("scale")
    return FieldResult(
        "grading",
        None if scale == "other" else scale,
        f"llm:{backend.label}",
        MODEL_CONFIDENCE,
        evidence=[out.get("quote", "")],
    )


def split_sections(backend: CachedBackend, doc: Document) -> Document:
    """For flat documents: the model names heading lines; slicing stays deterministic."""
    text = doc.text("preamble") or doc.full_text
    lines = text.splitlines()
    numbered = "\n".join(f"{i}: {line}" for i, line in enumerate(lines))
    user = (
        "Below is a syllabus with numbered lines. Identify the lines that start a section "
        f"and classify each as one of: {', '.join(CANONICAL)}, other.\n\n"
        f"<document>\n{numbered}\n</document>"
    )
    out = _ask(backend, "sections", user, SECTIONS_SCHEMA)
    marks = sorted(
        {(h["line"], h["key"]) for h in out.get("headings", []) if 0 <= h["line"] < len(lines)}
    )
    if not marks:
        return doc
    new = Document(
        lang=doc.lang, structure=HEADINGS, meta=dict(doc.meta), title=doc.title, code=doc.code
    )
    for (line, key), nxt in zip(marks, [*marks[1:], (len(lines), "")], strict=False):
        body = "\n".join(lines[line + 1 : nxt[0]]).strip()
        new.add(Section(key=key, text=body, heading=lines[line].strip(), score=0.8))
    return new


TASKS = {
    "learning_outcomes": learning_outcomes,
    "modules": modules,
    "prerequisites": prerequisites,
    "grading": grading,
}
