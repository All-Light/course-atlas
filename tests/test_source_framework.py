"""The source plugin framework: registry, CLI, shared helpers, and adding a new source."""

import json
from pathlib import Path
from typing import Any

import pytest

from atlas import sources
from atlas.cli import build_parser
from atlas.config import Config
from atlas.http import FetchResult, full_url
from atlas.sources import Option, Output, Source, SourceError, SyncContext, get_source, run
from atlas.sources.api import JsonApi
from atlas.sources.skolverket.syllabus import SyllabusSource
from atlas.store import read_yaml
from atlas.validate_data import declared_outputs, output_for

SCHEMA_DIR = Path(__file__).parents[1] / "schema"


class FakeClient:
    """Stands in for PoliteClient: serves JSON by full URL, records requests."""

    def __init__(self, routes: dict[str, Any]):
        self.routes = routes
        self.requests: list[str] = []

    def get(self, url, params=None, *, max_age=None, accept=None) -> FetchResult:
        full = full_url(url, params)
        self.requests.append(full)
        if full not in self.routes:
            raise LookupError(f"404 {full}")
        return FetchResult(full, 200, json.dumps(self.routes[full]), "2026-01-01T00:00:00", False)


def test_builtin_sources_are_registered_with_aliases():
    ids = [cls.id for cls in sources.all_sources()]
    assert ids == ["skolverket-syllabus", "susa-navet"]
    assert get_source("skolverket").id == "skolverket-syllabus"
    assert get_source("susa").id == "susa-navet"
    with pytest.raises(SourceError):
        get_source("nope")


def test_every_declared_schema_exists():
    for out in declared_outputs():
        assert (SCHEMA_DIR / out.schema).is_file(), out.schema


def test_cli_options_come_from_the_source():
    args = build_parser().parse_args(["sync", "skolverket", "-t", "GY", "-s", "MATE", "--offline"])
    assert args.source is SyllabusSource
    assert (args.school_type, args.subject, args.no_courses, args.offline) == (
        ["GY"],
        ["MATE"],
        False,
        True,
    )
    assert SyllabusSource().resolve({})["school_type"] == ["GR", "GY"]
    with pytest.raises(SourceError):
        SyllabusSource().resolve({"bogus": 1})


def test_output_patterns_match_one_segment_per_star():
    out = Output("se/*/courses/*/course.yaml", "course.schema.json", "course")
    assert out.matches("se/uu/courses/1MA013/course.yaml")
    assert not out.matches("se/uu/courses/1MA013/syllabus/course.yaml")
    assert output_for("se/_national/skolverket/subjects/MATE.yaml", declared_outputs()).kind == (
        "subject"
    )


def test_json_api_follows_spring_paging():
    base = "https://api.example/v1/items"
    client = FakeClient(
        {
            full_url(base, {"page": 0, "size": 2}): {"items": [1, 2], "page": {"totalPages": 2}},
            full_url(base, {"page": 1, "size": 2}): {"items": [3], "page": {"totalPages": 2}},
        }
    )
    api = JsonApi(client, "https://api.example/v1")
    assert list(api.items("items", "items", first_page={"page": 0, "size": 2})) == [1, 2, 3]


def test_skolverket_syllabus_sync_writes_counts_and_isolates_failures(tmp_path):
    base = "https://api.skolverket.se/syllabus/v1"
    subject = {
        "subject": {
            "code": "MATE",
            "name": "Matematik",
            "courses": [{"code": "MATE1C00X", "name": "Nivå 1c"}, {"code": "BROKEN"}],
        }
    }
    course = {"course": {"code": "MATE1C00X", "name": "Nivå 1c", "points": "100"}}
    client = FakeClient(
        {
            full_url(f"{base}/subjects", {"schooltype": "GY"}): {
                "subjects": [{"code": "MATE"}, {"code": "GONE"}]
            },
            f"{base}/subjects/MATE": subject,
            f"{base}/courses/MATE1C00X": course,
        }
    )
    cfg = Config(root=tmp_path)
    report = run(cfg, "skolverket", client=client, school_type=["GY"])
    assert dict(report.written) == {"subject": 1, "course": 1}
    assert sorted(f.split(":")[0] for f in report.failed) == ["course BROKEN", "subject GONE"]
    written = read_yaml(tmp_path / "data/se/_national/skolverket/courses/MATE1C00X.yaml")
    assert written["points"] == 100 and written["source"]["publisher"] == "Skolverket"
    again = run(cfg, "skolverket", client=client, school_type=["GY"])
    assert not again.written and again.unchanged == 2


def test_a_new_source_plugs_in(tmp_path, monkeypatch):
    """What docs/adding-a-source.md describes: one class, nothing else to edit."""
    monkeypatch.setattr(sources, "SOURCES", dict(sources.SOURCES))
    monkeypatch.setattr(sources, "ALIASES", dict(sources.ALIASES))

    @sources.register
    class ToyCurricula(Source):
        id = "toy-curricula"
        title = "Toy curricula"
        publisher = "Example agency"
        license = "CC0-1.0"
        homepage = "https://example.org"
        options = (Option(("--code",), "subject code", default="MAT"),)
        outputs = (
            Output(
                "xx/_national/toy/subjects/*.yaml",
                "school-subject.schema.json",
                "subject",
                index="school_syllabus",
            ),
        )

        def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None:
            path = ctx.data_dir / "xx/_national/toy/subjects" / f"{opts['code']}.yaml"
            record = {"code": opts["code"], "name": {"sv": "Matte"}, "source": self.provenance()}
            ctx.write("subject", path, record)

    with pytest.raises(SourceError):  # ids and aliases are unique
        sources.register(type("Clash", (ToyCurricula,), {"id": "other", "aliases": ("susa",)}))

    report = run(Config(root=tmp_path), "toy-curricula")
    assert dict(report.written) == {"subject": 1}
    out = output_for("xx/_national/toy/subjects/MAT.yaml", declared_outputs())
    assert out is not None and out.schema == "school-subject.schema.json"
    args = build_parser().parse_args(["sync", "toy-curricula", "--code", "BIO"])
    assert args.source is ToyCurricula and args.code == "BIO"
