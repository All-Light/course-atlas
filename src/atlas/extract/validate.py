"""Checks every tier's output must pass. They make small models safe to use: a model can
only select text that exists in the source, and numbers must add up."""

from __future__ import annotations

from collections.abc import Iterable

from ..terms import TERM_KEY
from ..text import is_grounded
from .fields import Check, FieldResult
from .prerequisites import iter_leaves


def grounded(name: str, spans: Iterable[str], source: str) -> Check:
    missing = [s for s in spans if s and not is_grounded(s, source)]
    return Check(
        name, not missing, detail=f"not in source: {missing[0][:80]!r}" if missing else None
    )


def validate(result: FieldResult, source: str, course_credits: float | None) -> FieldResult:
    """Attach checks to `result` (in place) and return it."""
    checks: list[Check] = []
    v = result.value
    f = result.field
    if f == "learning_outcomes":
        checks.append(Check("outcomes_present", bool(v)))
        if v:
            checks.append(Check("outcome_count", 1 <= len(v) <= 40, detail=f"{len(v)} outcomes"))
            checks.append(grounded("outcomes_grounded", (o["text"] for o in v), source))
            dupes = len(v) - len({o["text"].casefold() for o in v})
            checks.append(Check("outcomes_unique", dupes == 0, hard=False))
    elif f == "modules":
        if v:
            checks.append(grounded("module_names_grounded", (m["name"] for m in v), source))
            if course_credits is not None:
                total = round(sum(m["credits"] for m in v), 2)
                checks.append(
                    Check(
                        "modules_sum_to_credits",
                        abs(total - course_credits) < 0.01,
                        detail=f"{total} vs {course_credits}",
                    )
                )
    elif f == "credits":
        checks.append(Check("credits_present", v is not None))
        if v is not None and course_credits is not None:
            # Older syllabus versions may differ from today's catalogue entry: soft.
            checks.append(
                Check(
                    "credits_match_catalogue",
                    abs(v - course_credits) < 0.01,
                    hard=False,
                    detail=f"{v} vs {course_credits}",
                )
            )
    elif f == "grading":
        checks.append(Check("grading_known", v is not None))
    elif f == "valid_from":
        checks.append(Check("term_valid", bool(v and TERM_KEY.match(v))))
    elif f == "prerequisites":
        if v and v.get("requirements"):
            leaves = list(iter_leaves(v["requirements"]))
            spans = [
                leaf.get("quote") or leaf.get("title") or leaf.get("name") or leaf.get("text") or ""
                for leaf in leaves
            ]
            checks.append(grounded("requirement_spans_grounded", spans, source))
    result.checks = checks
    return result
