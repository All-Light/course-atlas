"""Validate every data file against the schema its source declares, plus consistency.

Which file needs which schema comes from the sources' `outputs` (see sources/base.py),
plus the syllabus files written by `atlas syllabi`. A data file no source declares is an
error: everything in data/ must come from a known source.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .config import Config
from .sources import Output, all_sources
from .store import read_yaml

# Written by `atlas syllabi` (institution adapters), not by a source.
SYLLABUS = Output(
    "*/*/courses/*/syllabus/*.yaml", "syllabus.schema.json", "syllabus", id_field=None
)


@dataclass
class ValidationReport:
    files: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def declared_outputs() -> list[Output]:
    return [out for cls in all_sources() for out in cls.outputs] + [SYLLABUS]


def output_for(rel: str, outputs: list[Output]) -> Output | None:
    return next((out for out in outputs if out.matches(rel)), None)


def validate_all(cfg: Config) -> ValidationReport:
    report = ValidationReport()
    outputs = declared_outputs()
    validators: dict[str, Draft202012Validator] = {}
    for path in sorted(cfg.data_dir.rglob("*.yaml")):
        rel = path.relative_to(cfg.data_dir)
        out = output_for(rel.as_posix(), outputs)
        if out is None:
            report.errors.append(f"{rel}: not declared by any source")
            continue
        report.files += 1
        if out.schema not in validators:
            schema = json.loads((cfg.root / "schema" / out.schema).read_text(encoding="utf-8"))
            validators[out.schema] = Draft202012Validator(schema)
        try:
            doc = read_yaml(path)
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"{rel}: unreadable YAML: {exc}")
            continue
        for err in validators[out.schema].iter_errors(doc):
            where = "/".join(str(p) for p in err.absolute_path) or "(root)"
            report.errors.append(f"{rel}: {where}: {err.message}")
        report.errors.extend(f"{rel}: {msg}" for msg in _consistency(out, rel, doc))
    return report


def _consistency(out: Output, rel: Path, doc: dict[str, Any]) -> list[str]:
    errs = []
    if out.id_field:
        expected = rel.parent.name if out.id_from == "parent" else rel.stem
        if doc.get(out.id_field) != expected:
            errs.append(f"{out.id_field} {doc.get(out.id_field)!r} does not match {expected!r}")
    if out.schema in ("course.schema.json", "program.schema.json"):
        if doc.get("institution") != rel.parts[1]:
            errs.append(f"institution {doc.get('institution')!r} does not match path")
    if out.schema == "syllabus.schema.json":
        course = rel.parent.parent.name
        if doc.get("course") != course:
            errs.append(f"course {doc.get('course')!r} does not match directory {course!r}")
        if rel.name.split(".")[0] != (doc.get("valid_from") or "undated"):
            errs.append(f"valid_from {doc.get('valid_from')!r} does not match file name")
        if rel.name.split(".")[-2] != doc.get("lang"):
            errs.append(f"lang {doc.get('lang')!r} does not match file name")
    return errs
