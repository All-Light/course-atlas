"""Build a single SQLite snapshot (with full-text search) for consumers such as the
LearnHarness plugin. The snapshot is a release artifact, never committed."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .sources import all_sources
from .store import iter_institutions, read_yaml

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE institutions (id TEXT PRIMARY KEY, country TEXT, name_sv TEXT, name_en TEXT,
  record TEXT);
CREATE TABLE courses (institution TEXT, code TEXT, kind TEXT, title_sv TEXT, title_en TEXT,
  credits REAL, cycle TEXT, record TEXT, PRIMARY KEY (institution, code));
CREATE TABLE syllabi (institution TEXT, code TEXT, valid_from TEXT, variant INTEGER,
  lang TEXT, status TEXT, record TEXT,
  PRIMARY KEY (institution, code, valid_from, variant, lang));
CREATE TABLE outcomes (institution TEXT, code TEXT, valid_from TEXT, lang TEXT, id TEXT,
  category TEXT, text TEXT);
CREATE TABLE school_syllabi (ref TEXT PRIMARY KEY, country TEXT, authority TEXT,
  code TEXT, kind TEXT, name TEXT, record TEXT);
CREATE VIRTUAL TABLE search USING fts5(
  ref UNINDEXED, kind UNINDEXED, title, body, tokenize = 'unicode61 remove_diacritics 0');
"""


def build(cfg: Config, out: Path) -> dict[str, Any]:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    counts = {"institutions": 0, "courses": 0, "syllabi": 0, "school_syllabi": 0}
    data = cfg.data_dir

    for inst_dir in iter_institutions(data):
        inst = read_yaml(inst_dir / "institution.yaml")
        name = inst.get("name") or {}
        db.execute(
            "INSERT INTO institutions VALUES (?,?,?,?,?)",
            (inst["id"], inst.get("country"), name.get("sv"), name.get("en"), _j(inst)),
        )
        counts["institutions"] += 1
        for path in sorted(inst_dir.glob("courses/*/course.yaml")) + sorted(
            inst_dir.glob("programs/*/program.yaml")
        ):
            c = read_yaml(path)
            title = c.get("title") or {}
            db.execute(
                "INSERT INTO courses VALUES (?,?,?,?,?,?,?,?)",
                (
                    inst["id"],
                    c["code"],
                    c.get("kind"),
                    title.get("sv"),
                    title.get("en"),
                    (c.get("credits") or {}).get("value"),
                    c.get("cycle"),
                    _j(c),
                ),
            )
            body = " ".join(filter(None, [*(c.get("description") or {}).values()]))
            db.execute(
                "INSERT INTO search VALUES (?,?,?,?)",
                (f"se/{inst['id']}/{c['code']}", c.get("kind"), " / ".join(title.values()), body),
            )
            counts["courses"] += 1
        for path in sorted(inst_dir.glob("courses/*/syllabus/*.yaml")):
            s = read_yaml(path)
            db.execute(
                "INSERT INTO syllabi VALUES (?,?,?,?,?,?,?)",
                (
                    inst["id"],
                    s["course"],
                    s.get("valid_from"),
                    s.get("variant", 1),
                    s["lang"],
                    (s.get("extraction") or {}).get("status"),
                    _j(s),
                ),
            )
            for o in s.get("learning_outcomes") or []:
                db.execute(
                    "INSERT INTO outcomes VALUES (?,?,?,?,?,?,?)",
                    (
                        inst["id"],
                        s["course"],
                        s.get("valid_from"),
                        s["lang"],
                        o["id"],
                        o.get("category"),
                        o["text"],
                    ),
                )
            text = "\n".join(
                [
                    *(o["text"] for o in s.get("learning_outcomes") or []),
                    *(s.get("sections") or {}).values(),
                ]
            )
            db.execute(
                "INSERT INTO search VALUES (?,?,?,?)",
                (
                    f"se/{inst['id']}/{s['course']}@{s.get('valid_from')}.{s['lang']}",
                    "syllabus",
                    s.get("title") or s["course"],
                    text,
                ),
            )
            counts["syllabi"] += 1

    # National curricula: whatever any source declares with index="school_syllabus".
    for cls in all_sources():
        for output in cls.outputs:
            if output.index != "school_syllabus":
                continue
            for path in sorted(data.glob(output.pattern)):
                r = read_yaml(path)
                country, authority = _national(path.relative_to(data))
                ref = f"{country}/{authority}/{r['code']}"
                name = (r.get("name") or {}).get("sv") or (r.get("name") or {}).get("en")
                db.execute(
                    "INSERT INTO school_syllabi VALUES (?,?,?,?,?,?,?)",
                    (ref, country, authority, r["code"], output.kind, name, _j(r)),
                )
                body = "\n".join(
                    [
                        r.get("purpose") or "",
                        *(r.get("central_content") or []),
                        *(c["text"] for c in r.get("grading_criteria") or []),
                    ]
                )
                db.execute(
                    "INSERT INTO search VALUES (?,?,?,?)",
                    (ref, f"school_{output.kind}", name or r["code"], body),
                )
                counts["school_syllabi"] += 1

    db.execute("INSERT INTO meta VALUES ('atlas_version', ?)", (__version__,))
    db.execute("INSERT INTO meta VALUES ('counts', ?)", (json.dumps(counts),))
    db.commit()
    db.execute("VACUUM")
    db.close()
    tmp.replace(out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    manifest = {"file": out.name, "sha256": digest, "atlas_version": __version__, **counts}
    out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _national(rel: Path) -> tuple[str, str]:
    """data/<country>/_national/<authority>/... -> (country, authority)."""
    parts = rel.parts
    if len(parts) > 2 and parts[1] == "_national":
        return parts[0], parts[2]
    return parts[0], "unknown"


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=False)
