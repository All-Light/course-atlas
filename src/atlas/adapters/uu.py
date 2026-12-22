"""Uppsala University.

The course page (uu.se/utbildning/kurs?query=CODE) lists every syllabus version with its
validity term; each syllabus page embeds its content as structured JSON
(`AppRegistry.registerInitialState(..., {"syllabus": {...}})`) with the sections already
split. That makes UU sources STRUCTURED: rules settle almost every field.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..extract.document import STRUCTURED, Document, Section
from ..http import PoliteClient
from ..terms import parse_term
from ..text import clean_text, html_to_markdown
from .base import RawSyllabus, SyllabusRef, observe_discontinued
from .generic_html import GenericHtmlAdapter

BASE = "https://www.uu.se"
COURSE_PAGE = {
    "sv": BASE + "/utbildning/kurs?query={code}",
    "en": BASE + "/en/study/course?query={code}",
}
SYLLABUS_PAGE = {
    "sv": BASE + "/utbildning/kursplan?query={id}",
    "en": BASE + "/en/study/syllabus?query={id}",
}
SOURCE_ID = r"[0-9]+|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_LINK = re.compile(
    r'<a[^>]+href="/(?:utbildning/kursplan|en/study/syllabus)\?query='
    rf'({SOURCE_ID})"[^>]*>(.*?)</a>',
    re.S,
)
_STATE = re.compile(
    r"AppRegistry\.registerInitialState\(\s*['\"][^'\"]+['\"]\s*,\s*(\{.*?\})\s*\);", re.S
)
_VARIANT = re.compile(r"version\s+(\d+)", re.I)

FIELD_MAP = {  # UU JSON key -> canonical section
    "entryRequirements": "entry_requirements",
    "learningOutcomes": "learning_outcomes",
    "content": "content",
    "instruction": "instruction",
    "assessment": "assessment",
    "otherDirectives": "other_directives",
    "transitionalProvisions": "transitional",
    "readingList": "reading_list",
}


class UUAdapter:
    id = "uu"
    version = "2"
    version_languages = ("sv", "en")
    course_code_re = re.compile(r"\b\d[A-Z]{2}\d{3}\b")

    def list_versions(
        self, client: PoliteClient, course: dict[str, Any], langs: tuple[str, ...]
    ) -> list[SyllabusRef]:
        listing = client.get(COURSE_PAGE["sv"].format(code=course["code"]), max_age=86400)
        page = listing.text
        for blob in _STATE.findall(page):
            if '"isDiscontinued"' not in blob:
                continue
            try:
                state = json.loads(blob)
            except json.JSONDecodeError:
                continue
            if state.get("typeCode") == "course" and isinstance(state.get("isDiscontinued"), bool):
                observe_discontinued(course, state["isDiscontinued"], listing.fetched_at)
                break
        refs: list[SyllabusRef] = []
        seen: set[str] = set()
        for source_id, label_html in _LINK.findall(page):
            if source_id in seen:
                continue
            seen.add(source_id)
            label = clean_text(html_to_markdown(label_html))
            term = parse_term(label)
            m = _VARIANT.search(label)
            for lang in langs:
                refs.append(
                    SyllabusRef(
                        course_code=course["code"],
                        institution="uu",
                        lang=lang,
                        url=SYLLABUS_PAGE[lang].format(id=source_id),
                        valid_from=term,
                        variant=int(m.group(1)) if m else None,
                        source_id=source_id,
                    )
                )
        if not refs and "Kursplan saknas" not in page:
            raise ValueError("unrecognised UU syllabus listing")
        return refs

    def fetch(self, client: PoliteClient, ref: SyllabusRef) -> RawSyllabus:
        # A published syllabus version does not change; a week-old snapshot is fine.
        return RawSyllabus(ref, client.get(ref.url, max_age=7 * 86400))

    def to_document(self, raw: RawSyllabus) -> Document:
        data = embedded_syllabus(raw.fetch.text)
        if data is None:  # page layout changed: degrade to heading segmentation
            return GenericHtmlAdapter().to_document(raw)
        return document_from_json(data, raw.ref.lang)


def embedded_syllabus(page: str) -> dict[str, Any] | None:
    for blob in _STATE.findall(page):
        if not blob.startswith('{"syllabus"'):
            continue
        try:
            return json.loads(blob)["syllabus"]
        except (json.JSONDecodeError, KeyError):
            return None
    return None


def document_from_json(data: dict[str, Any], lang: str) -> Document:
    doc = Document(lang=lang, structure=STRUCTURED)
    doc.title = clean_text(data.get("name") or "") or None
    doc.code = data.get("code")
    meta = {
        "valid_from": data.get("appliesFrom"),
        "credits": data.get("credits"),
        "grading": data.get("gradingSystem"),
        "decided_by": data.get("finalisedBy"),
        "decided_on": data.get("finalisedDate"),
        "level": data.get("levelFormal") or data.get("level"),
        "main_fields": "; ".join(data.get("mainFieldOfStudies") or []),
        "department": (data.get("department") or {}).get("name"),
    }
    doc.meta = {k: clean_text(html_to_markdown(v)) for k, v in meta.items() if v}
    for key, canonical in FIELD_MAP.items():
        text = html_to_markdown(data.get(key))
        if text:
            doc.add(Section(key=canonical, text=text, heading=key, score=1.0))
    if isinstance(data.get("discontinued"), bool):
        doc.meta["discontinued"] = str(data["discontinued"]).lower()
    return doc
