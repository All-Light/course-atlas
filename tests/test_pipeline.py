"""End-to-end routing: rules, validation, escalation to (stub) model tiers."""

from atlas.config import RouterConfig
from atlas.extract.document import HEADINGS, STRUCTURED, Document, Section
from atlas.extract.fields import FieldResult
from atlas.extract.llm import LLMError
from atlas.extract.pipeline import Context, extract
from atlas.extract.prerequisites import Index
from atlas.extract.router import Action, decide


class StubBackend:
    """Answers model tasks from a dict; counts calls."""

    def __init__(self, label: str, answers: dict):
        self.label = label
        self.answers = answers
        self.calls: list[str] = []

    def complete_json(self, *, task, system, user, schema, version="1"):
        self.calls.append(task)
        if task not in self.answers:
            raise LLMError(f"{self.label}: no stub answer for {task}")
        return self.answers[task]


def ctx(tiers=(), credits=10.0) -> Context:
    return Context(course={"credits": {"value": credits}}, index=Index(), tiers=list(tiers))


def test_structured_source_needs_no_model(uu_sv):
    backend = StubBackend("small:stub", {})
    record, decisions = extract(uu_sv, ctx([backend]))
    accepted = {k for k, d in decisions.items() if d.action == Action.ACCEPT}
    assert {"valid_from", "credits", "grading", "learning_outcomes", "modules"} <= accepted
    # Only prerequisites (unresolvable old course titles) may reach the model.
    assert set(backend.calls) <= {"prerequisites"}
    assert record["extraction"]["structure"] == "structured"


def prose_doc() -> Document:
    doc = Document(lang="sv", structure=HEADINGS)
    doc.meta = {"credits": "7,5 hp", "valid_from": "Hösten 2026", "grading": "U, G, VG"}
    doc.add(
        Section(
            "learning_outcomes", "Studenten ska kunna redogöra för A, analysera B och värdera C."
        )
    )
    doc.add(Section("assessment", "Skriftlig tentamen."))
    return doc


def test_escalates_to_small_model_and_accepts_grounded_answer():
    small = StubBackend(
        "small:stub",
        {
            "learning_outcomes": {
                "outcomes": [
                    {"quote": "redogöra för A", "category": "none"},
                    {"quote": "analysera B", "category": "none"},
                    {"quote": "värdera C", "category": "none"},
                ]
            }
        },
    )
    record, decisions = extract(prose_doc(), ctx([small], credits=7.5))
    assert [o["text"] for o in record["learning_outcomes"]] == [
        "redogöra för A",
        "analysera B",
        "värdera C",
    ]
    assert record["extraction"]["fields"]["learning_outcomes"]["method"] == "llm:small:stub"
    assert decisions["learning_outcomes"].action == Action.ACCEPT


def test_hallucinated_quote_is_rejected_and_escalates_further():
    small = StubBackend(
        "small:stub",
        {"learning_outcomes": {"outcomes": [{"quote": "programmera i Rust", "category": "none"}]}},
    )
    large = StubBackend(
        "large:stub",
        {
            "learning_outcomes": {
                "outcomes": [
                    {"quote": "redogöra för A", "category": "none"},
                    {"quote": "analysera B", "category": "none"},
                    {"quote": "värdera C", "category": "none"},
                ]
            }
        },
    )
    record, decisions = extract(prose_doc(), ctx([small, large], credits=7.5))
    assert small.calls.count("learning_outcomes") == 1
    assert large.calls.count("learning_outcomes") == 1
    assert record["extraction"]["fields"]["learning_outcomes"]["method"] == "llm:large:stub"
    assert "programmera i Rust" not in str(record["learning_outcomes"])


def test_without_models_unsettled_fields_go_to_review():
    record, decisions = extract(prose_doc(), ctx([], credits=7.5))
    assert decisions["learning_outcomes"].action == Action.REVIEW
    assert record["extraction"]["status"] == "needs_review"


def test_router_thresholds():
    cfg = RouterConfig(accept=0.85, provisional=0.6)
    good = FieldResult("credits", 7.5, "rule", 0.97)
    assert (
        decide(good, structure=HEADINGS, section_score=1.0, tiers_left=1, cfg=cfg).action
        == Action.ACCEPT
    )
    weak = FieldResult("credits", 7.5, "rule", 0.7)
    assert (
        decide(weak, structure=HEADINGS, section_score=1.0, tiers_left=1, cfg=cfg).action
        == Action.ESCALATE
    )
    assert (
        decide(weak, structure=HEADINGS, section_score=1.0, tiers_left=0, cfg=cfg).action
        == Action.PROVISIONAL
    )


def header_only(lang: str) -> Document:
    """What uu.se serves for a syllabus nobody has translated: header facts only."""
    doc = Document(lang=lang, structure=STRUCTURED)
    doc.meta = {
        "credits": "7.5 credits",
        "valid_from": "Autumn 2024",
        "grading": "Fail (U), Pass (G)",
    }
    doc.add(Section("entry_requirements", "General entry requirements and Mathematics 3c."))
    return doc


def test_an_untranslated_version_is_marked_untranslated_not_for_review():
    record, decisions = extract(header_only("en"), ctx([], credits=7.5))
    assert record["extraction"]["status"] == "untranslated"
    assert decisions["learning_outcomes"].action == Action.ABSENT
    assert decisions["modules"].action == Action.ABSENT
    assert decisions["prerequisites"].action != Action.ABSENT, "its section is there: parse it"
    assert record["credits"] == 7.5 and record["grading"] == "U-G"
    assert "learning_outcomes" not in record or not record["learning_outcomes"]


def test_a_source_language_version_without_body_still_needs_review():
    record, decisions = extract(header_only("sv"), ctx([], credits=7.5))
    assert record["extraction"]["status"] == "needs_review"
    assert decisions["learning_outcomes"].action == Action.REVIEW
