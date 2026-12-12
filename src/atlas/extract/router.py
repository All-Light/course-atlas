"""The decision model: accept a field, escalate it to the next tier, or flag it for review.

It is deliberately a transparent scoring function, not a black box. Every decision is
logged with its features (`.cache/decisions.jsonl`), and human review outcomes on the
same records become labels: once there are enough, `score` can be replaced by a fitted
model (logistic regression on these features) without touching the pipeline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..config import RouterConfig
from .document import FLAT, HEADINGS, STRUCTURED
from .fields import FieldResult

STRUCTURE_PRIOR = {STRUCTURED: 1.0, HEADINGS: 0.95, FLAT: 0.75}


class Action(StrEnum):
    ACCEPT = "accept"
    ESCALATE = "escalate"
    PROVISIONAL = "provisional"  # good enough to publish, flagged for spot checks
    REVIEW = "review"
    ABSENT = "absent"  # not in this language version of the source (untranslated)


@dataclass(frozen=True)
class Decision:
    field: str
    action: Action
    score: float
    tier: str
    reasons: tuple[str, ...]


def score(result: FieldResult, structure: str, section_score: float) -> float:
    s = result.confidence * STRUCTURE_PRIOR.get(structure, 0.7) * (0.5 + 0.5 * section_score)
    s -= 0.1 * len(result.soft_failures)
    return round(max(min(s, 1.0), 0.0), 3)


def decide(
    result: FieldResult,
    *,
    structure: str,
    section_score: float,
    tiers_left: int,
    cfg: RouterConfig,
) -> Decision:
    reasons: list[str] = [f"{c.name}: {c.detail or 'failed'}" for c in result.hard_failures]
    reasons += [f"soft {c.name}: {c.detail or 'failed'}" for c in result.soft_failures]
    reasons += result.notes[:2]
    s = score(result, structure, section_score)
    if not result.hard_failures and s >= cfg.accept:
        action = Action.ACCEPT
    elif tiers_left > 0:
        action = Action.ESCALATE
    elif not result.hard_failures and s >= cfg.provisional:
        action = Action.PROVISIONAL
    else:
        action = Action.REVIEW
    if action != Action.ACCEPT and not result.hard_failures:
        signals = ", ".join(
            f"{k} {v:g}" for k, v in result.features.items() if k.endswith("_ratio") and v
        )
        reasons.append(f"score {s:g} < {cfg.accept:g}" + (f" ({signals})" if signals else ""))
    return Decision(result.field, action, s, result.method, tuple(reasons))


class DecisionLog:
    """Append-only feature log: the training data for a learned router."""

    def __init__(self, path: Path | None):
        self.path = path
        self._fh = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = path.open("a", encoding="utf-8")

    def write(
        self, record_id: str, result: FieldResult, decision: Decision, structure: str
    ) -> None:
        if not self._fh:
            return
        row = {
            "record": record_id,
            "field": result.field,
            "method": result.method,
            "structure": structure,
            "confidence": round(result.confidence, 3),
            "features": result.features,
            "hard_failures": [c.name for c in result.hard_failures],
            "soft_failures": [c.name for c in result.soft_failures],
            "score": decision.score,
            "action": decision.action.value,
        }
        self._fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def close(self) -> None:
        if self._fh:
            self._fh.close()
