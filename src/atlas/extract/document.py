"""The normalised input to extraction, whatever the source format was."""

from __future__ import annotations

from dataclasses import dataclass, field

# How much structure the source gave us; the router trusts structured sources more.
STRUCTURED = "structured"  # sections came pre-split (embedded JSON, API)
HEADINGS = "headings"  # sections found by classifying headings
FLAT = "flat"  # no usable headings; sections must be found by a model


@dataclass
class Section:
    key: str  # canonical key (see sections.CANONICAL) or "other"
    text: str  # Markdown
    heading: str | None = None
    score: float = 1.0  # heading-classifier confidence; 1.0 for structured sources


@dataclass
class Document:
    lang: str
    structure: str
    sections: dict[str, Section] = field(default_factory=dict)
    # Raw labelled values from structured sources: credits, grading, decided_by, ...
    meta: dict[str, str] = field(default_factory=dict)
    title: str | None = None
    code: str | None = None

    def text(self, key: str) -> str:
        section = self.sections.get(key)
        return section.text if section else ""

    @property
    def full_text(self) -> str:
        parts = [f"{k}: {v}" for k, v in self.meta.items()]
        parts += [s.text for s in self.sections.values()]
        return "\n\n".join(parts)

    def add(self, section: Section) -> None:
        if section.key in self.sections and section.key != "other":
            prev = self.sections[section.key]
            prev.text = f"{prev.text}\n\n{section.text}".strip()
            prev.score = min(prev.score, section.score)
        elif section.key == "other":
            n = sum(1 for k in self.sections if k.startswith("other"))
            self.sections[f"other_{n + 1}"] = section
        else:
            self.sections[section.key] = section
