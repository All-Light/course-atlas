"""Run every field through: rules -> validate -> route -> (small LLM -> large LLM) -> record."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .. import PIPELINE_VERSION
from ..config import RouterConfig
from . import prerequisites as prereq
from . import rules, tasks
from .document import FLAT, STRUCTURED, Document
from .fields import FieldResult
from .llm import CachedBackend, LLMError
from .router import Action, Decision, DecisionLog, decide
from .validate import validate

# fmt: off
FIELDS = (
    "valid_from", "credits", "level", "grading", "decision",
    "learning_outcomes", "modules", "prerequisites",
)
# fmt: on
# Not every source states these; absence is reported, not treated as an error.
OPTIONAL = {"decision", "level"}
# The body of a syllabus. A translation without any of these sections is untranslated.
CONTENT_SECTIONS = ("learning_outcomes", "content", "assessment")
# Fields that come from the body, and so are absent from an untranslated version.
CONTENT_FIELDS = {"learning_outcomes", "modules", "prerequisites"}
SECTION_OF = {
    "learning_outcomes": "learning_outcomes",
    "modules": "assessment",
    "prerequisites": "entry_requirements",
    "grading": "grading",
    "credits": "credits",
    "level": "level",
    "decision": "decision",
}
# fmt: off
SECTION_ORDER = (
    "entry_requirements", "learning_outcomes", "content", "instruction", "assessment",
    "grading", "other_directives", "transitional", "reading_list",
)
# fmt: on


@dataclass
class Context:
    course: dict[str, Any]
    index: prereq.Index
    router: RouterConfig = field(default_factory=RouterConfig)
    tiers: list[CachedBackend] = field(default_factory=list)
    log: DecisionLog | None = None
    record_id: str = ""
    # The language syllabi are decided in; other languages are translations.
    source_lang: str = "sv"


def _rule(name: str, doc: Document, ctx: Context, credits: float | None) -> FieldResult:
    catalog = (ctx.course.get("credits") or {}).get("value")
    if name == "valid_from":
        return rules.valid_from(doc)
    if name == "credits":
        return rules.credits(doc, catalog)
    if name == "level":
        return rules.level(doc)
    if name == "grading":
        return rules.grading(doc)
    if name == "decision":
        return rules.decision(doc)
    if name == "learning_outcomes":
        return rules.learning_outcomes(doc)
    if name == "modules":
        return rules.modules(doc, credits)
    if name == "prerequisites":
        return prereq.extract(doc.text("entry_requirements"), ctx.index)
    raise KeyError(name)


def _source_text(name: str, doc: Document) -> str:
    section = SECTION_OF.get(name)
    text = doc.text(section) if section else ""
    if name == "modules" and not text:
        text = doc.text("content")
    return text or doc.full_text


# Labelled values a source gave directly (e.g. a "Credits:" field) count as structured.
META_OF = {
    "credits": "credits",
    "grading": "grading",
    "level": "level",
    "decision": "decided_on",
    "valid_from": "valid_from",
}


def _section_score(name: str, doc: Document) -> float:
    section = SECTION_OF.get(name)
    if doc.structure == STRUCTURED or section is None or META_OF.get(name) in doc.meta:
        return 1.0
    return doc.sections[section].score if section in doc.sections else 0.5


def is_untranslated(doc: Document, ctx: Context) -> bool:
    """A translation that carries only the header: uu.se, for one, publishes English
    syllabus pages with title, credits and grading but no outcomes or content when the
    syllabus has not been translated. Its missing fields are absent, not errors."""
    return doc.lang != ctx.source_lang and not any(k in doc.sections for k in CONTENT_SECTIONS)


def run_field(
    name: str, doc: Document, ctx: Context, credits: float | None
) -> tuple[FieldResult, Decision]:
    source = _source_text(name, doc)
    llm_tiers = ctx.tiers if name in tasks.TASKS else []
    if (
        name in CONTENT_FIELDS
        and SECTION_OF[name] not in doc.sections
        and is_untranslated(doc, ctx)
    ):
        empty = FieldResult(name, None, "source", 0.0)
        decision = Decision(name, Action.ABSENT, 0.0, "source", ("not in this language version",))
        _log(ctx, empty, decision, doc)
        return empty, decision
    best = validate(_rule(name, doc, ctx, credits), source, credits)
    if name in OPTIONAL and best.empty and not best.hard_failures:
        decision = Decision(name, Action.PROVISIONAL, 0.0, best.method, ("not stated in source",))
        _log(ctx, best, decision, doc)
        return best, decision
    decision = decide(
        best,
        structure=doc.structure,
        section_score=_section_score(name, doc),
        tiers_left=len(llm_tiers),
        cfg=ctx.router,
    )
    _log(ctx, best, decision, doc)
    for i, backend in enumerate(llm_tiers):
        if decision.action != Action.ESCALATE:
            break
        left = len(llm_tiers) - i - 1
        try:
            cand = tasks.TASKS[name](backend, doc, ctx.index)
        except LLMError as exc:
            best.notes.append(str(exc))
            decision = decide(
                best,
                structure=doc.structure,
                section_score=_section_score(name, doc),
                tiers_left=left,
                cfg=ctx.router,
            )
            continue
        cand = validate(cand, source, credits)
        cand_decision = decide(
            cand,
            structure=doc.structure,
            section_score=_section_score(name, doc),
            tiers_left=left,
            cfg=ctx.router,
        )
        _log(ctx, cand, cand_decision, doc)
        better = (not cand.hard_failures and best.hard_failures) or (
            bool(cand.hard_failures) == bool(best.hard_failures)
            and cand_decision.score > decision.score
        )
        if better:
            best, decision = cand, cand_decision
        else:
            decision = decide(
                best,
                structure=doc.structure,
                section_score=_section_score(name, doc),
                tiers_left=left,
                cfg=ctx.router,
            )
    return best, decision


def _log(ctx: Context, result: FieldResult, decision: Decision, doc: Document) -> None:
    if ctx.log:
        ctx.log.write(ctx.record_id, result, decision, doc.structure)


def extract(
    doc: Document,
    ctx: Context,
    *,
    keep_sections: bool = True,
) -> tuple[dict[str, Any], dict[str, Decision]]:
    """Extract all fields from `doc`. Returns the record body and per-field decisions."""
    if doc.structure == FLAT and ctx.tiers:
        for backend in ctx.tiers:
            try:
                doc = tasks.split_sections(backend, doc)
            except LLMError:
                continue
            if doc.structure != FLAT:
                break

    results: dict[str, FieldResult] = {}
    decisions: dict[str, Decision] = {}
    credits: float | None = None
    for name in FIELDS:
        result, decision = run_field(name, doc, ctx, credits)
        results[name] = result
        decisions[name] = decision
        if name == "credits":
            catalog = (ctx.course.get("credits") or {}).get("value")
            credits = result.value if result.value is not None else catalog

    record: dict[str, Any] = {}
    for name in FIELDS:
        value = results[name].value
        if decisions[name].action == Action.REVIEW and name in ("learning_outcomes", "modules"):
            # Keep what the best tier found, but never publish a failed check as fact.
            record[name] = value if not results[name].hard_failures else None
        else:
            record[name] = value
    if keep_sections:
        record["sections"] = {
            key: doc.sections[key].text for key in SECTION_ORDER if key in doc.sections
        }
    actions = {d.action for d in decisions.values()}
    if is_untranslated(doc, ctx):
        status = "untranslated"  # consumers should read the source-language version
    elif Action.REVIEW in actions:
        status = "needs_review"
    elif Action.PROVISIONAL in actions:
        status = "provisional"
    else:
        status = "accepted"
    record["extraction"] = {
        "pipeline": PIPELINE_VERSION,
        "structure": doc.structure,
        "status": status,
        "fields": {name: _field_summary(results[name], decisions[name]) for name in FIELDS},
    }
    return record, decisions


def _field_summary(result: FieldResult, decision: Decision) -> dict[str, Any]:
    out: dict[str, Any] = {
        "method": result.method,
        "score": decision.score,
        "decision": decision.action.value,
    }
    if decision.action != Action.ACCEPT and decision.reasons:
        out["reasons"] = list(decision.reasons)
    return out
