"""Skolverket Syllabus API: national subject and course syllabi for school levels.

Covers grundskolan (Lgr22), gymnasieskolan (Gy11 courses and Gy25 subject levels) and
the other school types. The texts are regulations (SKOLFS), so they are stored verbatim.
The record mapping is pure (`subject_record`, `course_record`) and tested on fixtures.
"""

from __future__ import annotations

from typing import Any

from ...store import national_dir
from ...text import html_to_markdown
from .. import register
from ..base import Option, Output, SyncContext
from . import SkolverketSource

OUT = "se/_national/skolverket"


@register
class SyllabusSource(SkolverketSource):
    id = "skolverket-syllabus"
    aliases = ("skolverket",)
    title = "Skolverket Syllabus API"
    homepage = "https://api.skolverket.se/syllabus/swagger-ui/index.html"
    description = "National school syllabi: purpose, central content, grading criteria."
    api_path = "syllabus/v1"
    options = (
        Option(
            ("--school-type", "-t"),
            "GR, GY, GRAN, GYAN, VUXGY ... (repeatable; default: GR and GY)",
            repeat=True,
            default=["GR", "GY"],
        ),
        Option(("--subject", "-s"), "only these subject codes (repeatable)", repeat=True),
        Option(("--no-courses",), "subjects only, skip their courses and levels", switch=True),
    )
    outputs = (
        Output(
            f"{OUT}/subjects/*.yaml",
            "school-subject.schema.json",
            "subject",
            index="school_syllabus",
        ),
        Output(
            f"{OUT}/courses/*.yaml",
            "school-course.schema.json",
            "course",
            index="school_syllabus",
        ),
    )

    def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None:
        api = self.api(ctx)
        out = national_dir(ctx.data_dir, "se", "skolverket")
        codes: list[str] = []
        for school_type in opts["school_type"]:
            for summary in api.get("subjects", {"schooltype": school_type}).get("subjects") or []:
                if summary["code"] not in codes:
                    codes.append(summary["code"])
        if opts["subject"]:
            wanted = {s.upper() for s in opts["subject"]}
            codes = [c for c in codes if c.upper() in wanted]
        for code in codes:
            try:
                subject = self.subject_record(api.get(f"subjects/{code}"))
            except Exception as exc:  # noqa: BLE001 - one bad subject must not stop the sync
                ctx.failed(f"subject {code}", exc)
                continue
            ctx.write("subject", out / "subjects" / f"{code}.yaml", subject)
            if opts["no_courses"]:
                continue
            for course in subject.get("courses") or []:
                ccode = course["code"]
                try:
                    record = self.course_record(api.get(f"courses/{ccode}"))
                except Exception as exc:  # noqa: BLE001
                    ctx.failed(f"course {ccode}", exc)
                    continue
                ctx.write("course", out / "courses" / f"{ccode}.yaml", record)

    # -- mapping (pure) -------------------------------------------------------------

    def subject_record(self, raw: dict[str, Any]) -> dict[str, Any]:
        s = raw.get("subject", raw)
        return {
            "code": s["code"],
            "name": {"sv": s.get("name"), "en": s.get("englishName")},
            "school_types": s.get("schoolTypes"),
            "syllabus_type": s.get("typeOfSyllabus"),
            "reform": s.get("reform"),
            "version": s.get("version"),
            "valid": {
                "from": s.get("startDate"),
                "to": s.get("endDate"),
                "canceled": s.get("canceledDate"),
            },
            "skolfs": {
                "base": s.get("skolfsGrund"),
                "amendment": s.get("skolfsAndring"),
                "canceled": s.get("canceledSkolfs"),
            },
            "modified": s.get("modifiedDate"),
            "grade_scale": s.get("gradeScale"),
            "purpose": html_to_markdown(s.get("purpose")),
            "description": html_to_markdown(s.get("description")),
            "central_content": [
                html_to_markdown(c.get("text")) for c in s.get("centralContents") or []
            ],
            "grading_criteria": _criteria(s.get("knowledgeRequirements")),
            "courses": [
                {"code": c.get("code"), "name": c.get("name"), "points": _int(c.get("points"))}
                for c in s.get("courses") or []
            ],
            "source": self._source(f"subjects/{s['code']}"),
        }

    def course_record(self, raw: dict[str, Any]) -> dict[str, Any]:
        c = raw.get("course", raw)
        parent = c.get("subjectParent") or {}
        central = c.get("centralContent")
        if isinstance(central, dict):
            central = [central]
        return {
            "code": c["code"],
            "name": {"sv": c.get("name"), "en": c.get("englishName")},
            "points": _int(c.get("points")),
            "syllabus_type": c.get("typeOfSyllabus"),
            "subject": {
                "code": parent.get("subjectCode"),
                "name": parent.get("subjectName"),
                "version": parent.get("version"),
            },
            "valid": {"from": parent.get("startDate"), "to": parent.get("endDate")},
            "skolfs": {"base": parent.get("skolfsGrund"), "amendment": parent.get("skolfsAndring")},
            "description": html_to_markdown(c.get("description")),
            "central_content": [html_to_markdown(x.get("text")) for x in central or []],
            # Gy11 courses carry their own criteria; Gy25 levels inherit the subject's.
            "grading_criteria": _criteria(c.get("knowledgeRequirements")),
            "source": self._source(f"courses/{c['code']}"),
        }

    def _source(self, path: str) -> dict[str, Any]:
        return self.provenance(
            note="Texts are regulations (SKOLFS) and not covered by copyright (URL 9 §).",
            url=f"{self.base_url}/{path}",
        )


def _criteria(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    for item in items or []:
        text = html_to_markdown(item.get("text"))
        if not text:
            continue
        entry: dict[str, Any] = {"text": text}
        if item.get("gradeStep"):
            entry = {"grade": item["gradeStep"], **entry}
        out.append(entry)
    return out


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
