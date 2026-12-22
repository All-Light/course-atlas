"""Fetch and extract syllabi for one institution, writing versioned syllabus files."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import closing, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import PIPELINE_VERSION
from .adapters import Adapter, RawSyllabus, SyllabusRef, get_adapter
from .adapters.base import observe_discontinued
from .config import Config
from .extract import prerequisites as prereq
from .extract.llm import tiers_from_config
from .extract.pipeline import Context, extract
from .extract.router import DecisionLog
from .http import OfflineMiss, PoliteClient
from .store import (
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
    backfill: bool = False,
    client: PoliteClient | None = None,
    progress: Callable[[str], None] | None = None,
) -> SyllabiReport:
    report = SyllabiReport()
    data = cfg.data_dir
    institution = read_yaml(institution_dir(data, "se", inst) / "institution.yaml")
    adapter = get_adapter(institution.get("adapter", "generic-html"))
    if backfill:
        if not adapter.version_languages:
            raise SystemExit(f"{adapter.id} does not list stable syllabus versions")
        langs = adapter.version_languages
    keep_sections = institution.get("syllabus_text_policy", "verbatim") == "verbatim"
    index = build_index(data, inst, adapter.course_code_re)
    tiers = tiers_from_config(cfg)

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

    with (
        nullcontext(client) if client is not None else PoliteClient(cfg, offline=offline) as client,
        closing(DecisionLog(cfg.cache / "decisions.jsonl")) as log,
    ):
        for path in course_files:
            course = read_yaml(path)
            report.courses += 1
            if progress and backfill and report.courses % 100 == 0:
                progress(f"{report.courses}/{len(course_files)} courses: {report.summary()}")
            try:
                # Discover both languages and all terms even on a filtered extraction.
                refs = adapter.list_versions(client, course, adapter.version_languages or langs)
            except OfflineMiss:
                report.errors.append(f"{course['code']}: no cached listing (offline)")
                continue
            except Exception as exc:  # noqa: BLE001 - keep going, report at the end
                report.errors.append(f"{course['code']}: listing failed: {exc}")
                continue
            ctx = Context(course=course, index=index, router=cfg.router, tiers=tiers, log=log)
            previous = {v["id"]: v for v in course.get("published_syllabi", [])}
            published: dict[str, dict[str, Any]] = {}
            newest = max((r.valid_from or "" for r in refs), key=sort_key, default="")
            for ref in refs:
                out_path = syllabus_path(path.parent, ref.valid_from, ref.lang, ref.variant)
                existing = read_yaml_or(out_path, {}) or {}
                state = _publication_state(ref, published, previous)
                if existing and ref.source_id:
                    if existing["source"].get("id") != ref.source_id:
                        reason = f"file belongs to another source id: {out_path.name}"
                        state.update(status="failed", reason=reason)
                        report.errors.append(f"{course['code']} {ref.url}: {reason}")
                        continue
                    _fetched(state, existing)
                if ref.lang not in langs or (latest_only and (ref.valid_from or "") != newest):
                    continue
                if backfill and existing:
                    continue
                report.versions += 1
                try:
                    record = _sync_version(
                        adapter, client, ref, ctx, out_path, existing, force, keep_sections, report
                    )
                except OfflineMiss:
                    report.errors.append(f"{course['code']} {ref.url}: not cached (offline)")
                    continue
                except Exception as exc:  # noqa: BLE001 - isolate a failed version
                    reason = f"{type(exc).__name__}: {exc}"
                    report.errors.append(f"{course['code']} {ref.url}: {reason}")
                    if not existing:
                        state.update(status="failed", reason=reason)
                    continue
                _fetched(state, record)
                _count(report, record)

            # Keep historical files even if the publisher stops listing them.
            terms = {f.name.split(".")[0] for f in path.parent.glob("syllabus/*.yaml")}
            sources = course.pop("sources", None)
            course.pop("syllabi", None)
            if adapter.version_languages:
                course["published_syllabi"] = list(published.values())
            if terms:
                course["syllabi"] = sorted(terms, key=sort_key, reverse=True)
            if sources:
                course["sources"] = sources
            write_yaml(path, course)
    return report


def _publication_state(
    ref: SyllabusRef,
    published: dict[str, dict[str, Any]],
    previous: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Record discovery before fetching. Keep failures until a file is recovered."""
    if not ref.source_id:
        return {}  # Generic pages have no publisher revision inventory.
    version = published.setdefault(
        ref.source_id,
        {
            "id": ref.source_id,
            "valid_from": ref.valid_from or "undated",
            "variant": ref.variant or 1,
            "languages": {},
        },
    )
    old = previous.get(ref.source_id, {}).get("languages", {}).get(ref.lang, {})
    state = old.copy() if old.get("status") == "failed" else {"status": "not_fetched"}
    version["languages"][ref.lang] = state
    return state


def _fetched(state: dict[str, Any], record: dict[str, Any]) -> None:
    state.clear()
    state.update(status="fetched", available=record["extraction"]["status"] != "untranslated")


def _sync_version(
    adapter: Adapter,
    client: PoliteClient,
    ref: SyllabusRef,
    ctx: Context,
    out_path: Path,
    existing: dict[str, Any],
    force: bool,
    keep_sections: bool,
    report: SyllabiReport,
) -> dict[str, Any]:
    raw = adapter.fetch(client, ref)
    if (
        not force
        and (existing.get("source") or {}).get("sha256") == raw.sha256
        and (existing.get("extraction") or {}).get("pipeline") == PIPELINE_VERSION
    ):
        report.skipped_unchanged += 1
        return existing
    doc = adapter.to_document(raw)
    if doc.code and doc.code != ref.course_code:
        raise ValueError(f"received syllabus for {doc.code}")
    # Prefer the course listing to an individual historical syllabus.
    if "discontinued" not in ctx.course and "discontinued" in doc.meta:
        observe_discontinued(ctx.course, doc.meta["discontinued"] == "true", raw.fetch.fetched_at)
    ctx.record_id = f"se/{ref.institution}/{ref.course_code}/{out_path.stem}"
    body, _ = extract(doc, ctx, keep_sections=keep_sections)
    # Versioned listings own the file slot, including undated entries.
    valid_from = ref.valid_from if ref.source_id else ref.valid_from or body.get("valid_from")
    record = _record(ctx.course, ref.institution, ref, raw, body, doc.title, valid_from)
    if valid_from != ref.valid_from:
        out_path = syllabus_path(out_path.parent.parent, valid_from, ref.lang, ref.variant)
    if write_yaml(out_path, record):
        report.written += 1
    else:
        report.skipped_unchanged += 1
    return record


def _count(report: SyllabiReport, record: dict[str, Any]) -> None:
    status = (record.get("extraction") or {}).get("status", "unknown")
    report.status[status] = report.status.get(status, 0) + 1


def _record(
    course: dict[str, Any],
    inst: str,
    ref: SyllabusRef,
    raw: RawSyllabus,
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
