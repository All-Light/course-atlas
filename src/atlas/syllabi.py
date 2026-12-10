"""Fetch and extract syllabi for one institution, writing versioned syllabus files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import PIPELINE_VERSION
from .adapters import get_adapter
from .config import Config
from .extract import prerequisites as prereq
from .extract.llm import tiers_from_config
from .extract.pipeline import Context, extract
from .extract.router import DecisionLog
from .http import OfflineMiss, PoliteClient
from .store import (
    course_dir,
    institution_dir,
    read_yaml,
    read_yaml_or,
    syllabus_path,
    write_yaml,
)
from .terms import sort_key
from .text import normalize_for_match


@dataclass
class SyllabiReport:
    courses: int = 0
    versions: int = 0
    written: int = 0
    skipped_unchanged: int = 0
    status: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        status = ", ".join(f"{k}: {v}" for k, v in sorted(self.status.items())) or "none"
        errors = f"; {len(self.errors)} error(s)" if self.errors else ""
        return (
            f"{self.courses} course(s), {self.versions} version(s): {self.written} written, "
            f"{self.skipped_unchanged} unchanged. Status: {status}{errors}"
        )


def build_index(data: Path, inst: str, code_re: re.Pattern[str] | None) -> prereq.Index:
    titles: dict[str, list[str]] = {}
    codes: set[str] = set()
    for path in sorted((institution_dir(data, "se", inst) / "courses").glob("*/course.yaml")):
        course = read_yaml(path)
        codes.add(course["code"])
        for title in (course.get("title") or {}).values():
            titles.setdefault(normalize_for_match(title), []).append(course["code"])
    school: dict[str, str] = {}
    for path in sorted(data.glob("se/_national/*/courses/*.yaml")):
        c = read_yaml(path)
        name = (c.get("name") or {}).get("sv") or ""
        subject = (c.get("subject") or {}).get("name") or ""
        if name.casefold().startswith("nivå") and subject:
            name = f"{subject} {name}"  # Gy25 levels: "Matematik nivå 1c"
        if name:
            school.setdefault(normalize_for_match(name), c["code"])
    return prereq.Index(
        course_titles={k: sorted(set(v)) for k, v in titles.items()},
        course_code_re=code_re,
        known_codes=codes,
        school_courses=school,
    )


def sync_institution(
    cfg: Config,
    inst: str,
    *,
    codes: list[str] | None = None,
    limit: int | None = None,
    latest_only: bool = False,
    langs: tuple[str, ...] = ("sv",),
    offline: bool = False,
    force: bool = False,
    changed_since: str | None = None,
) -> SyllabiReport:
    report = SyllabiReport()
    data = cfg.data_dir
    institution = read_yaml(institution_dir(data, "se", inst) / "institution.yaml")
    adapter = get_adapter(institution.get("adapter", "generic-html"))
    keep_sections = institution.get("syllabus_text_policy", "verbatim") == "verbatim"
    index = build_index(data, inst, adapter.course_code_re)
    tiers = tiers_from_config(cfg)
    log = DecisionLog(cfg.cache / "decisions.jsonl")

    course_files = sorted((institution_dir(data, "se", inst) / "courses").glob("*/course.yaml"))
    if codes:
        wanted = {c.upper() for c in codes}
        course_files = [p for p in course_files if p.parent.name in wanted]
    if changed_since:  # catalogue records Susa-navet changed since then (see `atlas sync susa`)
        course_files = [
            p
            for p in course_files
            if ((read_yaml(p).get("sources") or {}).get("susa_navet") or {}).get("last_edited", "")
            >= changed_since
        ]
    if limit:
        course_files = course_files[:limit]

    with PoliteClient(cfg, offline=offline) as client:
        for path in course_files:
            course = read_yaml(path)
            report.courses += 1
            try:
                refs = adapter.list_versions(client, course, langs)
            except OfflineMiss:
                report.errors.append(f"{course['code']}: no cached listing (offline)")
                continue
            except Exception as exc:  # noqa: BLE001 - keep going, report at the end
                report.errors.append(f"{course['code']}: listing failed: {exc}")
                continue
            if latest_only and refs:
                newest = max((r.valid_from or "" for r in refs), key=lambda t: sort_key(t))
                refs = [r for r in refs if (r.valid_from or "") == newest]
            terms: set[str] = set(course.get("syllabi") or [])
            for ref in refs:
                report.versions += 1
                out_path = syllabus_path(
                    course_dir(data, "se", inst, course["code"]),
                    ref.valid_from,
                    ref.lang,
                    ref.variant,
                )
                try:
                    raw = adapter.fetch(client, ref)
                except OfflineMiss:
                    report.errors.append(f"{course['code']} {ref.url}: not cached (offline)")
                    continue
                except Exception as exc:  # noqa: BLE001
                    report.errors.append(f"{course['code']} {ref.url}: {exc}")
                    continue
                existing = read_yaml_or(out_path, {}) or {}
                if (
                    not force
                    and (existing.get("source") or {}).get("sha256") == raw.sha256
                    and (existing.get("extraction") or {}).get("pipeline") == PIPELINE_VERSION
                ):
                    report.skipped_unchanged += 1
                    terms.add(existing.get("valid_from") or "undated")
                    _count(report, existing)
                    continue
                doc = adapter.to_document(raw)
                ctx = Context(
                    course=course,
                    index=index,
                    router=cfg.router,
                    tiers=tiers,
                    log=log,
                    record_id=f"se/{inst}/{course['code']}/{ref.valid_from}/{ref.lang}",
                )
                body, _ = extract(doc, ctx, keep_sections=keep_sections)
                valid_from = ref.valid_from or body.get("valid_from")
                record = _record(course, inst, ref, raw, body, doc.title, valid_from)
                if valid_from != ref.valid_from:
                    out_path = syllabus_path(
                        out_path.parent.parent, valid_from, ref.lang, ref.variant
                    )
                if write_yaml(out_path, record):
                    report.written += 1
                else:
                    report.skipped_unchanged += 1
                terms.add(valid_from or "undated")
                _count(report, record)
            sources = course.pop("sources", None)
            course.pop("syllabi", None)
            if terms:
                course["syllabi"] = sorted(terms, key=sort_key, reverse=True)
            if sources:
                course["sources"] = sources
            write_yaml(path, course)
    log.close()
    return report


def _count(report: SyllabiReport, record: dict[str, Any]) -> None:
    status = (record.get("extraction") or {}).get("status", "unknown")
    report.status[status] = report.status.get(status, 0) + 1


def _record(
    course: dict[str, Any],
    inst: str,
    ref: Any,
    raw: Any,
    body: dict[str, Any],
    title: str | None,
    valid_from: str | None,
) -> dict[str, Any]:
    head: dict[str, Any] = {
        "course": course["code"],
        "institution": inst,
        "lang": ref.lang,
        "valid_from": valid_from,
    }
    if ref.variant and ref.variant > 1:
        head["variant"] = ref.variant
    if title:
        head["title"] = title
    rest = {k: v for k, v in body.items() if k not in ("valid_from", "extraction")}
    source = {"url": ref.url, "sha256": raw.sha256}
    if ref.source_id:
        source["id"] = ref.source_id
    out = {**head, **rest, "source": source, "extraction": body["extraction"]}
    return {k: v for k, v in out.items() if v not in (None, [], {})}
