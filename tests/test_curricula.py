import json
from datetime import date

from atlas.adapters import uu_plans as uu
from atlas.build import build
from atlas.config import Config
from atlas.curricula import filename, refresh, resolve
from atlas.http import FetchResult, PoliteClient
from atlas.store import read_yaml, write_yaml
from atlas.validate_data import validate_all

from .conftest import FIXTURES, load_fixture


def test_package_snapshot():
    card = (FIXTURES / "uu_MV001.html").read_text()

    def snapshot(day):
        page = FetchResult(
            "https://www.uu.se/utbildning/kurs?query=MV001",
            200,
            '<a href="/utbildning/kurs?query=9XX999">other</a>' + card,
            day + "T08:03:00Z",
            True,
        )
        return uu.package("MV001", page, None)

    a = snapshot("2026-12-10")
    assert a == snapshot("2026-12-10")
    assert filename(a) == "2026-12-10.yaml"
    assert filename(a) != filename(snapshot("2026-12-17"))
    rows = a["entries"]
    assert [r["code"] for r in rows] == ["1MV016", "1MV071", "1MV084"]
    assert rows[0]["credits"] == {"value": 7.5, "system": "hp"}
    assert rows[0]["title"] == {"sv": "Hållbarhetsutmaningar i Sverige"}
    assert resolve(rows, {"1MV016"}, set()) == {"resolved": 1, "unresolved": 2}
    assert rows[0]["ref"] == "se/uu/1MV016"
    assert rows[1]["unresolved"] and "ref" not in rows[1]


def test_catalogue_overview():
    assert "Första terminen" in uu.overview((FIXTURES / "uu_KUAPO.html").read_text())


def test_effective_terms():
    refs = [
        uu.revision("studieplan", str(i), term)
        for i, term in enumerate(
            ["HT 2025", "VT 2026", "VT 2026, version&nbsp;2", "HT 2026", "VT 2027"]
        )
    ]
    assert uu.active(refs, "2026-VT") == refs[1:]
    assert uu.active(refs, "2026-HT") == refs[3:]
    assert refs[2].variant == 2


def test_selma_period_and_shared_pool():
    period = list(uu.outline_groups(load_fixture("uu_selma_period.json"), ""))
    assert period[0]["semester"] == 1 and period[0]["period"] == "Period 1"
    assert period[0]["entries"][0]["status"] == "compulsory"
    pool = list(uu.outline_groups(load_fixture("uu_selma_pool.json"), ""))
    assert {e["status"] for g in pool for e in g["entries"]} == {"unspecified"}
    assert pool[0]["entries"][0]["title"]["en"] == "Fundamental and Molecular Systematics"
    assert "1BG393" in pool[0]["requirement"]["sv"]


def test_ladok():
    data = load_fixture("uu_ladok.json")
    html = '<h2>Termin 1</h2>       <h3>Obligatoriska kurser</h3> <ul class="semester-xjx4ic">'
    groups = list(uu.outline_groups(data, html))
    rows = {e["code"]: e for g in groups for e in g["entries"]}
    assert "1KB000" not in rows  # replaced course mentioned in prose
    assert rows["1KB016"]["status"] == "compulsory"
    assert rows["1KB210"]["status"] == "conditionally_compulsory"
    assert rows["1KB210"]["credits"]["value"] == 10
    assert sorted(a["period"] for a in rows["1KB210"]["allocations"]) == ["1", "2"]
    assert groups[-1]["semester"] == 10
    assert rows["TS002"]["status"] == "unspecified"
    resolve([rows["TS002"]], set(), {"TS002"})
    assert rows["TS002"]["kind"] == "package"
    assert next(uu.outline_groups(data, ""))["entries"][0]["status"] == "unspecified"


def test_track_index_and_weeks():
    index = load_fixture("uu_BASAR_index.json")
    refs = list(uu.linked(index, "2026-HT"))
    assert len(refs) == 5
    assert [r.kind for r in refs].count("studieplan") == 4
    outline = load_fixture("uu_BASAR_track.json")
    ref = next(r for r in refs if r.id == outline["id"])
    page = FetchResult(ref.url, 200, "", "2026-12-10", True)
    result = uu.plan(ref, page, {"outline": outline}, None)
    assert result["track"]["code"] == "AMNE"
    assert result["groups"][0]["track"] == "AMNE"
    assert result["groups"][0]["entries"][0]["credits"] == {"value": 2, "system": "weeks"}
    assert result["decided_on"] == "2026-01-14"
    assert result["status"] == "structured"


def test_status_classification():
    assert uu.status_for("Valbara kurser") == "elective"
    assert uu.status_for("Rekommenderade kurser") == "recommended"
    assert uu.status_for("Villkorligt obligatoriska kurser") == "conditionally_compulsory"
    assert uu.status_for("Inriktning material", "Alla icke-obligatoriska kurser") == "unspecified"
    assert uu.status_for("Kurser inom basåret:") == "unspecified"


def test_refresh_import_and_build(tmp_path, monkeypatch):
    cfg = Config(root=tmp_path)
    (tmp_path / "schema").symlink_to(FIXTURES.parents[1] / "schema")
    inst = cfg.data_dir / "se/uu"
    write_yaml(
        inst / "institution.yaml",
        {
            "id": "uu",
            "country": "se",
            "adapter": "uu",
            "name": {"sv": "UU"},
            "syllabus_text_policy": "verbatim",
        },
    )
    code = "MV001"
    package = {"code": code, "title": {"sv": "Paket"}, "kind": "package", "institution": "uu"}
    write_yaml(inst / "programs" / code / "program.yaml", package)
    for member in ("1MV071", "1MV084"):
        write_yaml(
            inst / "courses" / member / "course.yaml",
            {"code": member, "kind": "course", "institution": "uu", "title": {"sv": member}},
        )
    page = (FIXTURES / "uu_MV001.html").read_text()

    def state(obj):
        return f"AppRegistry.registerInitialState('test', {json.dumps(obj)});"

    def get(self, url, **kwargs):
        if url.endswith("MV001"):
            body = page
        elif url.endswith("1MV016"):
            body = state(
                {
                    "typeCode": "course",
                    "codes": ["1MV016"],
                    "name": "Hållbarhet",
                    "isDiscontinued": False,
                    "credits": "7,5 hp",
                    "level": "Grundnivå",
                }
            )
            body += '<a href="/utbildning/kursplan?query=123">HT2026</a>'
        elif url.endswith("123"):
            data = load_fixture("uu_1MA013_sv.json")
            data.update(code="1MV016", appliesFrom="HT2026")
            body = state({"syllabus": data})
        else:
            raise AssertionError(url)
        return FetchResult(url, 200, body, "2026-12-09T12:00:00Z", True)

    monkeypatch.setattr(PoliteClient, "get", get)
    report = refresh(cfg, today=date(2026, 12, 10))
    assert not report.errors
    assert report.imported == 1 and report.before["unresolved"] == 1
    assert report.after["resolved"] == 3
    assert len(list((inst / "courses/1MV016/syllabus").glob("*.yaml"))) == 2
    assert not validate_all(cfg).errors
    snapshot = tmp_path / "atlas.sqlite"
    assert build(cfg, snapshot)["curriculum_entries"] == 3
    path = inst / "programs/MV001/curriculum/2026-12-09.yaml"
    doc = read_yaml(path)
    doc["entries"][0]["ref"] = "se/uu/other"
    write_yaml(path, doc)
    assert any("incorrect ref" in e for e in validate_all(cfg).errors)


def test_programme_documents_and_unversioned_overview(tmp_path, monkeypatch):
    cfg = Config(root=tmp_path)
    (tmp_path / "schema").symlink_to(FIXTURES.parents[1] / "schema")
    inst = cfg.data_dir / "se/uu"
    write_yaml(
        inst / "institution.yaml",
        {
            "id": "uu",
            "country": "se",
            "adapter": "uu",
            "name": {"sv": "UU"},
            "syllabus_text_policy": "verbatim",
        },
    )
    index = load_fixture("uu_BASAR_index.json")
    outline = load_fixture("uu_BASAR_track.json")
    index["outlineRevisions"] = [x for x in index["outlineRevisions"] if x["code"] == "AMNE"]
    for row in uu.outline_groups(outline, ""):
        for member in row["entries"]:
            code = member["code"]
            write_yaml(
                inst / "courses" / code / "course.yaml",
                {"code": code, "kind": "course", "institution": "uu", "title": member["title"]},
            )
    for code in ("BASAR", "KUAPO"):
        url = f"https://www.uu.se/utbildning/program?query={code}"
        write_yaml(
            inst / "programs" / code / "program.yaml",
            {
                "code": code,
                "kind": "program",
                "institution": "uu",
                "title": {"sv": code},
                "urls": {"sv": url + (",AMNE" if code == "BASAR" else "")},
            },
        )
    calls = []

    def get(self, url, **kwargs):
        calls.append(url)
        ident = url.split("=")[-1]
        if ident == "KUAPO":
            body = (FIXTURES / "uu_KUAPO.html").read_text() if "/utbildning/" in url else ""
        elif ident.startswith("BASAR"):
            sid = index["programmeSyllabus"]["id"]
            body = f'<a href="/utbildning/utbildningsplan?query={sid}">HT 2026</a>'
        else:
            state = (
                index
                if ident == index["programmeSyllabus"]["id"]
                else {
                    "outline": outline,
                    "programmeSyllabusRevisions": index["revisions"],
                    "revisions": index["outlineRevisions"][0]["revisions"],
                }
            )
            body = f"AppRegistry.registerInitialState('test', {json.dumps(state)});"
        return FetchResult(url, 200, body, "2026-12-10", True)

    monkeypatch.setattr(PoliteClient, "get", get)
    report = refresh(cfg, today=date(2026, 12, 10))
    assert not report.errors
    assert report.programs == {"structured": 1, "prose_only": 1}
    assert any(url.endswith("BASAR,AMNE") for url in calls)
    assert any(url.endswith("BASAR") for url in calls)
    assert not validate_all(cfg).errors
    snapshot = tmp_path / "atlas.sqlite"
    counts = build(cfg, snapshot)
    assert counts["curricula"] == 3
    assert counts["curriculum_groups"] == 1
    assert counts["curriculum_entries"] == 5


def test_redirects_count_against_rate_limit(tmp_path, monkeypatch):
    from unittest.mock import Mock

    import httpx

    with PoliteClient(Config(root=tmp_path)) as client:
        throttle = Mock()
        monkeypatch.setattr(client, "_throttle", throttle)

        def response(request):
            if request.url.path == "/listing":
                return httpx.Response(302, headers={"Location": "/canonical"})
            return httpx.Response(200, text="OK")

        monkeypatch.setattr(
            client._http, "_transport_for_url", lambda _: httpx.MockTransport(response)
        )
        for _ in range(2):
            assert client.get("https://www.uu.se/listing", max_age=86400).text == "OK"
        assert client.requests == throttle.call_count == 2


def test_selma_split_credits():
    # UU's English link also contains the Swedish word "av".
    course = {
        "code": "1MA351",
        "compulsory": False,
        "linkTextEn": "Real Analysis, 5&nbsp;av&nbsp;10&nbsp;credits (1MA351)",
        "linkTextSv": "Reell analys, 5&nbsp;av&nbsp;10&nbsp;hp (1MA351)",
    }
    group = next(uu.selma([{"type": "courses", "courses": [course]}], "content", False, 1))
    row = group["entries"][0]
    assert row["allocated"] == 5
    assert row["credits"] == {"value": 10, "system": "hp"}
    assert row["title"] == {"sv": "Reell analys", "en": "Real Analysis"}


def test_resume_only_incomplete_uu_imports(tmp_path):
    from atlas.curricula import needs_backfill

    path = tmp_path / "course.yaml"
    write_yaml(path, {"sources": {"susa_navet": {}}})
    assert not needs_backfill(path)
    course = {"sources": {"uu": {}}}
    write_yaml(path, course)
    assert needs_backfill(path)
    languages = {"sv": {"status": "fetched"}, "en": {"status": "failed"}}
    course["published_syllabi"] = [{"languages": languages}]
    write_yaml(path, course)
    assert needs_backfill(path)
    languages["en"]["status"] = "fetched"
    write_yaml(path, course)
    assert not needs_backfill(path)
