"""Refresh UU curriculum records and import their missing course references."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from .adapters import uu_plans as uu
from .adapters.uu import COURSE_PAGE
from .config import Config
from .http import FetchResult, PoliteClient
from .store import institution_dir, read_yaml, write_yaml
from .syllabi import sync_institution
from .terms import term_key

Record = dict[str, Any]


@dataclass
class Coverage:
    programs: Counter[str] = field(default_factory=Counter)
    packages: Counter[str] = field(default_factory=Counter)
    before: Counter[str] = field(default_factory=Counter)
    after: Counter[str] = field(default_factory=Counter)
    imported: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"Programmes {dict(self.programs)}, packages {dict(self.packages)}. "
            f"Entries before {dict(self.before)}, after {dict(self.after)}. "
            f"{self.imported} courses imported, {self.requests} HTTP requests, "
            f"{len(self.errors)} errors."
        )


def entries(record: Record) -> Iterator[Record]:
    yield from record.get("entries", [])
    for group in record.get("groups", []):
        yield from group["entries"]


def filename(record: Record) -> str:
    if record["kind"] == "package":
        return f"{record['snapshot']}.yaml"
    return f"{record['source']['type']}-{record['source']['id']}.yaml"


def resolve(rows: list[Record], courses: set[str], packages: set[str]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for row in rows:
        code = row["code"]
        if code in courses or code in packages:
            row["kind"] = "package" if code in packages else "course"
            row.pop("unresolved", None)
            row["ref"] = f"se/uu/{code}"
            counts["resolved"] += 1
        else:
            row["unresolved"] = True
            counts["unresolved"] += 1
    return counts


def import_courses(
    client: PoliteClient,
    root: Path,
    missing: set[str],
    report: Coverage,
    progress: Callable[[str], None],
) -> list[str]:
    imported = []
    for i, code in enumerate(sorted(missing)):
        if i % 50 == 0:
            progress(f"Checking member {i + 1}/{len(missing)}")
        try:
            sv = client.get(COURSE_PAGE["sv"].format(code=code), max_age=86400)
            course = uu.catalogue(code, {"sv": sv})
            try:
                en = client.get(COURSE_PAGE["en"].format(code=code), max_age=86400)
                course = uu.catalogue(code, {"sv": sv, "en": en})
            except Exception as exc:
                report.errors.append(f"{code}: English catalogue: {exc}")
            write_yaml(root / "courses" / code / "course.yaml", course)
            imported.append(code)
        except Exception as exc:
            report.errors.append(f"{code}: catalogue: {exc}")
    report.imported = len(imported)
    return imported


def optional_english(client: PoliteClient, url: str, report: Coverage) -> FetchResult | None:
    try:
        return client.get(url, max_age=86400)
    except Exception as exc:
        report.errors.append(f"{url}: {exc}")
        return None


def needs_backfill(path: Path) -> bool:
    """Resume a UU import interrupted after writing its catalogue record."""
    course = read_yaml(path)
    if "uu" not in course.get("sources", {}):
        return False
    return "published_syllabi" not in course or any(
        language["status"] != "fetched"
        for version in course["published_syllabi"]
        for language in version["languages"].values()
    )


def refresh(
    cfg: Config,
    *,
    offline: bool = False,
    today: date | None = None,
    progress: Callable[[str], None] = print,
) -> Coverage:
    report = Coverage()
    today = today or date.today()
    term = term_key(today.year, "HT" if today.month >= 7 else "VT")
    root = institution_dir(cfg.data_dir, "se", "uu")
    courses = {p.parent.name for p in root.glob("courses/*/course.yaml")}
    catalogue = [read_yaml(p) for p in sorted(root.glob("programs/*/program.yaml"))]
    packages = {p["code"] for p in catalogue if p["kind"] == "package"}
    records = []
    with PoliteClient(cfg, offline=offline) as client:
        for i, item in enumerate(catalogue):
            if i % 25 == 0:
                progress(f"Checking catalogue record {i + 1}/{len(catalogue)}")
            code = item["code"]
            is_package = code in packages
            try:
                if is_package:
                    sv = client.get(COURSE_PAGE["sv"].format(code=code), max_age=86400)
                    en = optional_english(client, COURSE_PAGE["en"].format(code=code), report)
                    records.append(uu.package(code, sv, en))
                    report.packages["structured"] += 1
                else:
                    plans = program_plans(client, item, term, report)
                    if not plans:
                        raise ValueError("No current or upcoming curriculum")
                    records.extend(plans)
                    structured = any(p.get("groups") for p in plans)
                    report.programs["structured" if structured else "prose_only"] += 1
            except Exception as exc:
                report.errors.append(f"{code}: {exc}")
                (report.packages if is_package else report.programs)["failed"] += 1

        rows = [row for record in records for row in entries(record)]
        report.before = resolve(rows, courses, packages)
        missing = {row["code"] for row in rows if row.get("unresolved")}
        report.requests = client.requests
        progress(f"{report.summary()} {len(missing)} distinct missing members.")
        pending = {
            code
            for code in {row["code"] for row in rows} & courses
            if needs_backfill(root / "courses" / code / "course.yaml")
        }
        imported = import_courses(client, root, missing, report, progress)
        courses.update(imported)
        report.after = resolve(rows, courses, packages)
        for record in records:
            write_yaml(root / "programs" / record["code"] / "curriculum" / filename(record), record)

        if imported or pending:
            result = sync_institution(
                replace(cfg, llm_enabled=False),
                "uu",
                codes=imported + sorted(pending),
                backfill=True,
                progress=progress,
                client=client,
            )
            report.errors.extend(result.errors)
            progress(result.summary())
        report.requests = client.requests
    return report


def program_plans(client: PoliteClient, item: Record, term: str, report: Coverage) -> list[Record]:
    code = item["code"]
    base = f"{uu.BASE}/utbildning/program?query={code}"
    urls = [base]
    track = item["urls"].get("sv", "")
    if track.startswith(base + ","):
        urls.append(track)
    pages = []
    pending = []
    for url in urls:
        try:
            page = client.get(url, max_age=86400)
            pending.extend(uu.listings(page.text, term))
            pages.append(page)
        except Exception as exc:
            report.errors.append(f"{url}: {exc}")
    if not pending and pages:
        sv = pages[0]
        if text := uu.overview(sv.text):
            en = optional_english(client, f"{uu.BASE}/en/study/programme?query={code}", report)
            record = {
                "code": code,
                "institution": "uu",
                "kind": "program",
                "method": "rule",
                "status": "course_list_not_available",
                "text": {"sv": text},
                "source": {**uu.source(sv), "type": "catalogue", "id": code},
            }
            if en and (english := uu.overview(en.text)):
                record["english_source"] = uu.source(en)
                record["text"]["en"] = english
            return [record]
    plans = []
    seen = set()
    # Follow the revision indices in both directions. Each document is fetched once.
    while pending:
        ref = pending.pop(0)
        if (ref.kind, ref.id) in seen:
            continue
        seen.add((ref.kind, ref.id))
        try:
            sv = client.get(ref.url, max_age=86400)
            state = uu.document(sv, ref, code)
            pending.extend(uu.linked(state, term))
            en = optional_english(client, uu.english_url(ref), report)
            if en:
                try:
                    uu.document(en, ref, code)
                except ValueError as exc:
                    report.errors.append(str(exc))
                    en = None
            plans.append(uu.plan(ref, sv, state, en))
        except Exception as exc:
            report.errors.append(f"{code} {ref.url}: {exc}")
    return plans
