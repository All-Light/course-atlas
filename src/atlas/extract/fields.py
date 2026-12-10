"""Result types shared by every extraction tier."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Check:
    name: str
    ok: bool
    hard: bool = True  # a failed hard check blocks acceptance
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "ok": self.ok}
        if not self.hard:
            out["hard"] = False
        if self.detail:
            out["detail"] = self.detail
        return out


@dataclass
class FieldResult:
    field: str
    value: Any
    method: str  # "source" | "rule" | "llm:<tier>"
    confidence: float  # the extractor's own estimate, before validation
    evidence: list[str] = field(default_factory=list)  # source spans the value rests on
    checks: list[Check] = field(default_factory=list)
    # Signals for the router, e.g. share of the section text left unexplained.
    features: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def hard_failures(self) -> list[Check]:
        return [c for c in self.checks if c.hard and not c.ok]

    @property
    def soft_failures(self) -> list[Check]:
        return [c for c in self.checks if not c.hard and not c.ok]

    @property
    def empty(self) -> bool:
        return self.value in (None, "", [], {})
