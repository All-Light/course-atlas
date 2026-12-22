from atlas.sources.skolverket.susa_navet import education_record
from atlas.sources.skolverket.syllabus import SyllabusSource

from .conftest import load_fixture


def info(term: str, edited: str, title: str = "Envariabelanalys") -> dict:
    return {
        "id": f"i.uoh.uu.1ma013.10019.{term}",
        "status": "ACTIVE",
        "content": {
            "code": "1MA013",
            "lastEdited": edited,
            "title": {"strings": [{"lang": "swe", "value": title}]},
            "credits": {"system": {"code": "hp"}, "credits": 10.0},
            "educationLevels": [{"code": "grund"}],
            "configuration": {"code": "kurs"},
            "subjects": [{"code": "389", "type": "UH_Subject"}],
        },
    }


def event(info_id: str, only_in_program: bool) -> dict:
    return {
        "content": {
            "education": info_id,
            "url": {
                "urls": [{"lang": "swe", "value": "https://www.uu.se/utbildning/kurs?query=1MA013"}]
            },
            "languageOfInstructions": ["swe"],
            "extensions": [
                {
                    "applicationDetails": {"onlyAsPartOfProgram": only_in_program},
                    "startPeriod": {"period": {"year": "2026", "semester": "HT"}},
                }
            ],
        }
    }


def test_education_record_merges_offerings_and_keeps_syllabi():
    infos = [
        info("20262", "2026-01-01T00:00:00"),
        info("20271", "2026-03-01T00:00:00", "Envariabelanalys!"),
    ]
    events = {i["id"]: [event(i["id"], True)] for i in infos}
    existing = {
        "syllabi": ["2025-HT"],
        "offerings": {"first_seen": "2025-HT"},
        "published_syllabi": [{"id": "50939"}],
        "discontinued": False,
        "discontinued_observed_on": "2026-12-10",
    }
    rec = education_record("uu", "1MA013", infos, events, existing)
    assert rec["title"] == {"sv": "Envariabelanalys!"}  # latest edit wins
    assert rec["offerings"] == {
        "first_seen": "2025-HT",
        "last_seen": "2027-VT",
        "only_in_program": True,
        "languages": ["sv"],
    }
    assert rec["cycle"] == "first"
    for key in ("syllabi", "published_syllabi", "discontinued", "discontinued_observed_on"):
        assert rec[key] == existing[key]


def test_delta_sync_accumulates_ids():
    existing = {"sources": {"susa_navet": {"info_ids": ["i.uoh.uu.1ma013.10019.20252"]}}}
    rec = education_record("uu", "1MA013", [info("20262", "x")], {}, existing, delta=True)
    assert rec["sources"]["susa_navet"]["info_ids"] == [
        "i.uoh.uu.1ma013.10019.20252",
        "i.uoh.uu.1ma013.10019.20262",
    ]


def test_skolverket_course_record():
    rec = SyllabusSource().course_record(load_fixture("skolverket_MATMAT01c.json"))
    assert rec["code"] == "MATMAT01c"
    assert rec["points"] == 100
    assert rec["subject"]["code"] == "MAT"
    assert [c["grade"] for c in rec["grading_criteria"]][:2] == ["E", "D"]
    assert "­" not in rec["central_content"][0]  # soft hyphens removed
