"""UU discovery, language-specific publication state, and missing-only refreshes."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from atlas.adapters.uu import COURSE_PAGE, SYLLABUS_PAGE, UUAdapter
from atlas.cli import main
from atlas.config import Config
from atlas.http import FetchResult, OfflineMiss, PoliteClient
from atlas.store import read_yaml, write_yaml
from atlas.syllabi import sync_institution
from atlas.validate_data import validate_all

from .conftest import FIXTURES, load_fixture

UUID = "09b56dc7-a4e0-11f0-a55c-2965f29b40d5"


def listing(code):
    # Link fragments copied verbatim from the cached Swedish course pages.
    return (FIXTURES / f"uu_{code}_listing.html").read_text()


@pytest.mark.parametrize(
    "code,count,first,term,variant",
    [
        ("1BG048", 2, UUID, "2026-HT", None),
        ("5AK250", 15, "0fd19c0a-1c81-11f1-84d1-4c27b6f345b5", "2026-HT", 2),
        ("1DL415", 1, "14dae957-18a4-11f1-84d1-4c27b6f345b5", "2026-HT", None),
        ("1MA013", 10, "d51560e5-d121-11f1-99f3-14cec3a54cf0", "2027-HT", None),
    ],
)
def test_listing(code, count, first, term, variant):
    client = Mock()
    html = listing(code)
    client.get.return_value.text = html + html + html.replace(first, "1234-xyz")
    refs = UUAdapter().list_versions(client, {"code": code}, ("sv", "en"))
    assert len(refs) == 2 * count
    assert (refs[0].source_id, refs[0].valid_from, refs[0].variant) == (first, term, variant)
    assert refs[1].url == SYLLABUS_PAGE["en"].format(id=first)
    if code == "5AK250":
        assert (refs[2].source_id, refs[2].valid_from, refs[2].variant) == ("52334", term, 1)


def state(data):
    return f"AppRegistry.registerInitialState('test', {json.dumps(data)});"


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    cfg = Config(root=tmp_path)
    (tmp_path / "schema").symlink_to(Path(__file__).parents[1] / "schema")
    inst = cfg.data_dir / "se/uu"
    write_yaml(
        inst / "institution.yaml",
        {
            "id": "uu",
            "country": "se",
            "name": {"sv": "UU"},
            "adapter": "uu",
            "syllabus_text_policy": "verbatim",
        },
    )
    course = inst / "courses/1BG048/course.yaml"
    write_yaml(
        course,
        {"code": "1BG048", "institution": "uu", "kind": "course", "title": {"sv": "Biologi"}},
    )
    routes = {
        COURSE_PAGE["sv"].format(code="1BG048"): listing("1BG048")
        + state({"typeCode": "course", "isDiscontinued": False})
    }
    for lang in ("sv", "en"):
        for source_id in (UUID, "46607"):
            data = load_fixture(f"uu_1MA013_{lang}.json")
            data.update(code="1BG048", appliesFrom="HT 2026" if source_id == UUID else "VT 2022")
            if lang == "en":
                for field in ("learningOutcomes", "content", "assessment"):
                    data.pop(field, None)
            routes[SYLLABUS_PAGE[lang].format(id=source_id)] = state({"syllabus": data})
    calls = []

    def get(self, url, **kwargs):
        calls.append(url)
        result = routes[url]
        if isinstance(result, Exception):
            raise result
        return FetchResult(url, 200, result, "2026-12-10T01:02:03+00:00", True)

    monkeypatch.setattr(PoliteClient, "get", get)
    return cfg, course, routes, calls


def test_filtered_discovery_and_bilingual_backfill(catalogue):
    cfg, course, _, calls = catalogue
    report = sync_institution(cfg, "uu", latest_only=True)
    assert not report.errors and report.written == 1
    record = read_yaml(course)
    assert record["syllabi"] == ["2026-HT"]
    assert record["discontinued"] is False
    assert record["discontinued_observed_on"] == "2026-12-10"
    latest, older = record["published_syllabi"]
    assert latest == {
        "id": UUID,
        "valid_from": "2026-HT",
        "variant": 1,
        "languages": {
            "sv": {"status": "fetched", "available": True},
            "en": {"status": "not_fetched"},
        },
    }
    assert older["id"] == "46607"
    assert older["languages"] == {lang: {"status": "not_fetched"} for lang in ("sv", "en")}
    assert read_yaml(course.parent / "syllabus/2026-HT.sv.yaml")["source"]["id"] == UUID

    calls.clear()
    report = sync_institution(cfg, "uu", backfill=True)
    assert not report.errors and report.written == 3
    assert len(calls) == 4 and SYLLABUS_PAGE["sv"].format(id=UUID) not in calls
    assert read_yaml(course)["syllabi"] == ["2026-HT", "2022-VT"]
    for version in read_yaml(course)["published_syllabi"]:
        assert version["languages"]["en"] == {"status": "fetched", "available": False}
    before = course.read_bytes()
    calls.clear()
    assert sync_institution(cfg, "uu", backfill=True).versions == 0
    assert calls == [COURSE_PAGE["sv"].format(code="1BG048")]
    assert course.read_bytes() == before
    assert validate_all(cfg).ok


def test_failure_survives_filters_and_retries_only_missing_language(catalogue):
    cfg, course, routes, calls = catalogue
    url = SYLLABUS_PAGE["en"].format(id="46607")
    good = routes[url]
    routes[url] = RuntimeError("HTTP 503")
    report = sync_institution(cfg, "uu", backfill=True)
    assert len(report.errors) == 1 and report.written == 3
    sync_institution(cfg, "uu", latest_only=True)
    older = read_yaml(course)["published_syllabi"][1]
    assert older["languages"]["en"] == {"status": "failed", "reason": "RuntimeError: HTTP 503"}
    assert validate_all(cfg).ok
    routes[url] = good
    calls.clear()
    assert sync_institution(cfg, "uu", backfill=True).written == 1
    assert calls[1:] == [url]
    assert validate_all(cfg).ok


def test_discontinued_listing_survives_missing_files_and_listing_failure(catalogue):
    cfg, course, routes, _ = catalogue
    page = COURSE_PAGE["sv"].format(code="1BG048")
    routes[page] = listing("1BG048") + state({"typeCode": "course", "isDiscontinued": True})
    for url in routes.keys() - {page}:
        routes[url] = OfflineMiss(url)
    sync_institution(cfg, "uu", backfill=True, offline=True)
    record = read_yaml(course)
    assert "syllabi" not in record and record["discontinued"] is True
    assert record["discontinued_observed_on"] == "2026-12-10"
    assert len(record["published_syllabi"]) == 2
    routes[page] = OfflineMiss(page)
    assert sync_institution(cfg, "uu", backfill=True, offline=True).errors
    assert read_yaml(course) == record


def test_syllabus_discontinued_fallback(catalogue):
    cfg, course, routes, _ = catalogue
    routes[COURSE_PAGE["sv"].format(code="1BG048")] = listing("1BG048")
    url = SYLLABUS_PAGE["sv"].format(id=UUID)
    routes[url] = routes[url].replace('"discontinued": false', '"discontinued": true')
    sync_institution(cfg, "uu", latest_only=True)
    assert read_yaml(course)["discontinued"] is True


def test_validator_detects_inconsistent_publications(catalogue):
    cfg, course, _, _ = catalogue
    sync_institution(cfg, "uu", backfill=True)
    record = read_yaml(course)
    current, older = record["published_syllabi"]
    current["id"] = older["id"]
    older["languages"]["sv"] = {"status": "failed"}
    write_yaml(course, record)
    assert any("languages/sv" in e for e in validate_all(cfg).errors)
    older["languages"]["sv"]["reason"] = "timeout"
    write_yaml(course, record)
    errors = validate_all(cfg).errors
    assert any("duplicate publication" in e for e in errors)
    assert any("inconsistent source id" in e for e in errors)
    assert any("not marked fetched" in e for e in errors)


def test_backfill_rejects_restrictive_filters():
    with pytest.raises(SystemExit, match="2"):
        main(["syllabi", "uu", "--backfill", "--latest-only"])


def test_amendment_keeps_original_file_and_source_id(catalogue):
    cfg, course, routes, calls = catalogue
    page = COURSE_PAGE["sv"].format(code="1BG048")
    urls = {lang: SYLLABUS_PAGE[lang].format(id=UUID) for lang in ("sv", "en")}
    routes[page] = listing("5AK250").splitlines()[1].replace("52334", "46607")
    sync_institution(cfg, "uu", backfill=True)
    original = course.parent / "syllabus/2026-HT.sv.yaml"
    before = original.read_bytes()
    routes[page] = (
        listing("5AK250").splitlines()[0].replace("0fd19c0a-1c81-11f1-84d1-4c27b6f345b5", UUID)
        + routes[page]
    )
    calls.clear()
    report = sync_institution(cfg, "uu", backfill=True)
    assert report.written == 2 and calls == [page, urls["sv"], urls["en"]]
    amendment = read_yaml(course.parent / "syllabus/2026-HT.v2.sv.yaml")
    assert amendment["variant"] == 2 and amendment["source"]["id"] == UUID
    assert original.read_bytes() == before
    assert read_yaml(course)["syllabi"] == ["2026-HT"]
    assert validate_all(cfg).ok


def test_empty_listing_is_distinct_from_a_broken_page(catalogue):
    cfg, course, routes, _ = catalogue
    page = COURSE_PAGE["sv"].format(code="1BG048")
    sync_institution(cfg, "uu", backfill=True)
    before = course.read_bytes()
    routes[page] = "<html>Temporary problem</html>"
    assert sync_institution(cfg, "uu", backfill=True).errors
    assert course.read_bytes() == before
    routes[page] = "<p>Kursplan saknas.</p>"
    assert not sync_institution(cfg, "uu", backfill=True).errors
    record = read_yaml(course)
    assert record["published_syllabi"] == []
    assert record["syllabi"] == ["2026-HT", "2022-VT"]
