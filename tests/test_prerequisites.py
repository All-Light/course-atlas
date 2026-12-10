import re

from atlas.extract.prerequisites import Index, extract, iter_leaves, resolve_leaf

UU_CODE = re.compile(r"\b\d[A-Z]{2}\d{3}\b")


def index(**titles: list[str]) -> Index:
    return Index(
        course_titles={k.replace("_", " "): v for k, v in titles.items()},
        course_code_re=UU_CODE,
        school_courses={"matematik 4": "MATMAT04"},
    )


def leaves(result):
    return [
        [
            [
                leaf.get("code") or leaf.get("title") or leaf.get("name") or leaf["kind"]
                for leaf in group["any_of"]
            ]
            for group in alt["all_of"]
        ]
        for alt in result.value["requirements"]["alternatives"]
    ]


def test_enumerated_courses_resolve_known_titles():
    text = (
        "En av kurserna Baskurs i matematik, Grundläggande algebra, Algebra och vektorgeometri "
        "eller Algebra och geometri ska vara genomgången eller läsas parallellt."
    )
    result = extract(text, index(grundläggande_algebra=["1MA348"]))
    assert leaves(result) == [
        [["Baskurs i matematik", "1MA348", "Algebra och vektorgeometri", "Algebra och geometri"]]
    ]
    first = next(iter_leaves(result.value["requirements"]))
    assert first["unresolved"] and first["concurrent_ok"]
    assert result.features["residual_ratio"] == 0.0


def test_school_courses_with_bare_levels_and_old_names():
    text = (
        "Grundläggande behörighet och Biologi 2, Fysik 1a eller 1b1+1b2, Kemi 2, "
        "Matematik 4/Matematik D"
    )
    result = extract(text, index())
    assert leaves(result) == [
        [
            ["basic_eligibility"],
            ["Biologi 2"],
            ["Fysik 1a", "Fysik 1b1+1b2"],
            ["Kemi 2"],
            ["MATMAT04", "Matematik D"],
        ]
    ]
    assert result.confidence > 0.9
    derived = [lf for lf in iter_leaves(result.value["requirements"]) if "quote" in lf]
    assert derived == [{"kind": "school_course", "name": "Fysik 1b1+1b2", "quote": "1b1+1b2"}]


def test_numbered_alternatives_share_common_text():
    text = (
        "120 hp, inklusive alt. 1) 60 hp biologi samt 30 hp kemi eller 30 hp geovetenskap, "
        "alt. 2) 90 hp biologi. Engelska 6."
    )
    result = extract(text, index())
    alts = result.value["requirements"]["alternatives"]
    assert len(alts) == 2
    for alt in alts:  # "120 hp" and "Engelska 6" apply to both
        names = [leaf.get("name") or leaf.get("min") for g in alt["all_of"] for leaf in g["any_of"]]
        assert 120.0 in names and "Engelska 6" in names


def test_alternativt_and_credit_fields():
    text = (
        "7,5 hp ledarskap för grundlärare, alternativt lärarexamen med inriktning mot grundskolan."
    )
    result = extract(text, index())
    first, second = result.value["requirements"]["alternatives"]
    assert first["all_of"][0]["any_of"][0] == {
        "kind": "credits",
        "min": 7.5,
        "field": "ledarskap för grundlärare",
    }
    assert second["all_of"][0]["any_of"][0]["kind"] == "degree"


def test_course_size_is_attached_not_a_requirement():
    text = "Organisk kemi I, 10 hp, och 1KB409."
    result = extract(text, index(organisk_kemi_i=["1KB408"]))
    first = result.value["requirements"]["alternatives"][0]["all_of"][0]["any_of"][0]
    assert first == {
        "kind": "course",
        "title": "Organisk kemi I",
        "code": "1KB408",
        "credits": 10.0,
    }


def test_programme_context():
    result = extract("Inom ämneslärarprogrammet: 60 hp i biologi.", index())
    assert leaves(result) == [[["ämneslärarprogrammet"], ["credits"]]]


def test_unexplained_text_lowers_confidence():
    result = extract(
        "Kunskaper motsvarande en kandidat med särskild inriktning mot fältarbete i Arktis.",
        index(),
    )
    assert result.confidence < 0.6


def test_model_leaves_get_codes_only_from_lookups():
    idx = index(grundläggande_algebra=["1MA348"])
    assert (
        resolve_leaf({"kind": "course", "quote": "Grundläggande algebra"}, idx)["code"] == "1MA348"
    )
    invented = resolve_leaf({"kind": "course", "quote": "Avancerad kvantmagi"}, idx)
    assert "code" not in invented and invented["unresolved"]
