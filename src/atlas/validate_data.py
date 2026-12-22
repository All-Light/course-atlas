"""Validate every data file against the schema its source declares, plus consistency.

Which file needs which schema comes from the sources' `outputs` (see sources/base.py),
plus the syllabus files written by `atlas syllabi`. A data file no source declares is an
error: everything in data/ must come from a known source.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .adapters.uu import SOURCE_ID
from .config import Config
from .curricula import filename
from .sources import Output, all_sources
from .store import read_yaml, syllabus_path

CURRICULUM = Output(
    "*/*/programs/*/curriculum/*.yaml", "curriculum.schema.json", "curriculum", id_field=None
)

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
    return [out for cls in all_sources() for out in cls.outputs] + [SYLLABUS, CURRICULUM]


def output_for(rel: str, outputs: list[Output]) -> Output | None:
    return next((out for out in outputs if out.matches(rel)), None)


def validate_all(cfg: Config) -> ValidationReport:
    report = ValidationReport()
    outputs = declared_outputs()
    validators: dict[str, Draft202012Validator] = {}
    # Compare publisher claims with local files without loading the syllabus corpus twice.
    listed: dict[Path, tuple[str, bool | None]] = {}
    local: dict[Path, tuple[str | None, bool]] = {}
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
        errors = list(validators[out.schema].iter_errors(doc))
        for err in errors:
            where = "/".join(str(p) for p in err.absolute_path) or "(root)"
            report.errors.append(f"{rel}: {where}: {err.message}")
        if errors:
            continue
        report.errors.extend(f"{rel}: {msg}" for msg in _consistency(out, rel, doc))
        if out.schema == "course.schema.json":
            for version in doc.get("published_syllabi", []):
                for lang, state in version["languages"].items():
                    file = syllabus_path(
                        rel.parent, version["valid_from"], lang, version["variant"]
                    )
                    listed[file] = (version["id"], state.get("available"))
        elif out == CURRICULUM:
            report.errors.extend(f"{rel}: {msg}" for msg in _curriculum(path, doc))
        elif out == SYLLABUS:
            local[rel] = (doc["source"].get("id"), doc["extraction"]["status"] != "untranslated")
    for file, (source_id, available) in listed.items():
        if available is None:
            if file in local and local[file][0] == source_id:
                report.errors.append(f"{file}: local version not marked fetched")
        elif local.get(file) != (source_id, available):
            report.errors.append(f"{file}: missing file or inconsistent source id or availability")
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
    if out.schema == "course.schema.json":
        if observed := doc.get("discontinued_observed_on"):
            try:
                date.fromisoformat(observed)
            except ValueError:
                errs.append(f"invalid observation date {observed}")
        ids = set()
        slots = set()
        for version in doc.get("published_syllabi", []):
            source_id = version["id"]
            slot = (version["valid_from"], version["variant"])
            if source_id in ids or slot in slots:
                errs.append(f"duplicate publication id or term/variant: {source_id} {slot}")
            ids.add(source_id)
            slots.add(slot)
            if doc["institution"] == "uu":
                if not re.fullmatch(SOURCE_ID, source_id):
                    errs.append(f"invalid UU syllabus id {source_id!r}")
                if set(version["languages"]) != {"sv", "en"}:
                    errs.append(f"expected both UU languages for {source_id}")
    if out.schema == "syllabus.schema.json":
        course = rel.parent.parent.name
        if doc.get("course") != course:
            errs.append(f"course {doc.get('course')!r} does not match directory {course!r}")
        expected_path = syllabus_path(
            rel.parent.parent, doc.get("valid_from"), doc["lang"], doc.get("variant")
        )
        if rel != expected_path:
            errs.append(f"expected syllabus file name {expected_path.name}")
        source_id = doc["source"].get("id")
        if doc["institution"] == "uu" and source_id and not re.fullmatch(SOURCE_ID, source_id):
            errs.append(f"invalid UU syllabus id {source_id!r}")
    return errs


def _curriculum(path: Path, doc: dict[str, Any]) -> list[str]:
    errors = []
    directory = path.parent.parent
    inst = directory.parent.parent
    if (
        doc["institution"] != inst.name
        or doc["code"] != directory.name
        or filename(doc) != path.name
    ):
        errors.append("curriculum identity does not match path")
    owner = directory / "program.yaml"
    if not owner.exists() or read_yaml(owner).get("kind") != doc["kind"]:
        errors.append("missing or inconsistent catalogue owner")
    for key in ("snapshot", "decided_on"):
        if key in doc:
            try:
                date.fromisoformat(doc[key])
            except ValueError:
                errors.append(f"invalid {key}")
    if doc["source"].get("type") in ("studieplan", "utbildningsplan"):
        if not re.fullmatch(SOURCE_ID, doc["source"]["id"]):
            errors.append("invalid UU document id")
    for group in doc.get("groups", [doc]):
        if group is not doc and group.get("track") != doc.get("track", {}).get("code"):
            errors.append("inconsistent group track")
        for pos, row in enumerate(group.get("entries", []), 1):
            if row["order"] != pos:
                errors.append(f"incorrect entry position {pos}")
            if row.get("unresolved"):
                continue
            code = row["code"]
            if row["ref"] != f"{inst.parent.name}/{inst.name}/{code}":
                errors.append(f"incorrect ref for {code}")
            if row["kind"] == "package":
                target = inst / "programs" / code / "program.yaml"
                if not target.exists() or read_yaml(target).get("kind") != "package":
                    errors.append(f"unknown package {code}")
            elif not (inst / "courses" / code / "course.yaml").exists():
                errors.append(f"unknown course {code}")
    return errors
