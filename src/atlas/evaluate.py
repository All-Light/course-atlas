"""Measure extraction against hand-checked gold records (eval/gold/*.yaml).

This is how the router's thresholds get tuned and how a rule change proves itself:
per-field accuracy, which tier produced each answer, and how often fields escalate.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .adapters.uu import document_from_json
from .config import Config
from .extract.llm import tiers_from_config
from .extract.pipeline import FIELDS, Context, extract
from .store import read_yaml
from .syllabi import build_index
from .text import normalize_for_match


def _norm(field: str, value: Any) -> Any:
    if field == "learning_outcomes":
        return [normalize_for_match(o["text"]) for o in value or []]
    if field == "modules":
        return sorted((normalize_for_match(m["name"]), m["credits"]) for m in value or [])
    if field == "prerequisites":
        reqs = (value or {}).get("requirements") or {}
        return sorted(
            sorted(
                sorted(
                    leaf.get("code")
                    or normalize_for_match(
                        leaf.get("title") or leaf.get("name") or leaf.get("kind", "")
                    )
                    for leaf in group["any_of"]
                )
                for group in alt.get("all_of", [])
            )
            for alt in reqs.get("alternatives", [])
        )
    return value


def load_document(cfg: Config, gold: dict[str, Any]):
    path = cfg.root / gold["input"]
    if gold.get("adapter") == "uu":
        return document_from_json(json.loads(path.read_text(encoding="utf-8")), gold["lang"])
    raise SystemExit(f"eval: no loader for adapter {gold.get('adapter')!r}")


def run(cfg: Config, gold_dir: Path) -> int:
    tiers = tiers_from_config(cfg)
    totals: dict[str, Counter] = defaultdict(Counter)
    failures: list[str] = []
    files = sorted(gold_dir.glob("*.yaml"))
    for path in files:
        gold = read_yaml(path)
        doc = load_document(cfg, gold)
        index = build_index(cfg.data_dir, gold["institution"], None)
        ctx = Context(
            course={"credits": {"value": gold.get("course_credits")}},
            index=index,
            router=cfg.router,
            tiers=tiers,
        )
        record, decisions = extract(doc, ctx, keep_sections=False)
        for field in FIELDS:
            if field not in gold["expected"]:
                continue
            want = _norm(field, gold["expected"][field])
            got = _norm(field, record.get(field))
            ok = want == got
            t = totals[field]
            t["n"] += 1
            t["correct"] += ok
            t[f"by:{record['extraction']['fields'][field]['method'].split(':')[0]}"] += 1
            t[f"action:{decisions[field].action.value}"] += 1
            if not ok:
                failures.append(f"{path.name} {field}: expected {want!r}, got {got!r}")
    print(f"{len(files)} gold record(s)\n")
    print(f"{'field':<20}{'accuracy':>10}  tiers / decisions")
    for field in FIELDS:
        t = totals.get(field)
        if not t:
            continue
        extra = ", ".join(f"{k}={v}" for k, v in sorted(t.items()) if ":" in k)
        print(f"{field:<20}{t['correct']:>4}/{t['n']:<5}  {extra}")
    if failures:
        print("\nMismatches:")
        for line in failures:
            print(f"  {line}")
    return 1 if failures else 0
