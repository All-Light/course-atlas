from atlas.extract import rules
from atlas.extract.document import HEADINGS, Document, Section
from atlas.extract.sections import classify_heading, segment_markdown


def doc_with(**sections: str) -> Document:
    doc = Document(lang="sv", structure=HEADINGS)
    for key, text in sections.items():
        doc.add(Section(key=key, text=text))
    return doc


def test_uu_structured_fields(uu_sv):
    assert rules.valid_from(uu_sv).value == "2025-HT"
    assert rules.credits(uu_sv, 10.0).value == 10.0
    assert rules.grading(uu_sv).value == "U-3-4-5"
    assert rules.decision(uu_sv).value == {
        "by": "Teknisk-naturvetenskapliga fakultetsnämnden",
        "on": "2024-10-31",
    }
    level = rules.level(uu_sv).value
    assert level == {
        "cycle": "first",
        "main_fields": [{"field": "Matematik", "progression": "G1F"}],
    }


def test_outcomes_from_star_paragraphs_and_html_lists(uu_sv, uu_en):
    sv = rules.learning_outcomes(uu_sv)
    en = rules.learning_outcomes(uu_en)
    assert len(sv.value) == len(en.value) == 11
    assert sv.value[0] == {
        "id": "LO1",
        "text": "redogöra för begreppen gränsvärde, kontinuitet, derivata och integral",
    }
    assert sv.confidence > 0.9 and en.confidence > 0.9


def test_outcomes_keep_hf_categories():
    doc = doc_with(
        learning_outcomes="Efter kursen ska studenten kunna\n\n**Kunskap och förståelse**\n"
        "- redogöra för A\n\n**Färdighet och förmåga**\n- tillämpa B\n- analysera C"
    )
    result = rules.learning_outcomes(doc)
    assert [(o["text"], o.get("category")) for o in result.value] == [
        ("redogöra för A", "knowledge"),
        ("tillämpa B", "skills"),
        ("analysera C", "skills"),
    ]


def test_prose_outcomes_get_low_confidence():
    doc = doc_with(
        learning_outcomes="Studenten ska kunna redogöra för A, analysera B och värdera C."
    )
    result = rules.learning_outcomes(doc)
    assert result.value == []
    assert result.confidence < 0.2  # nothing a rule can split: escalate


def test_grading_scales():
    cases = {
        "Underkänd (U), godkänd (G), väl godkänd (VG)": "U-G-VG",
        "Pass with distinction (5), Pass with credit (4), Pass (3), Fail (U)": "U-3-4-5",
        "A, B, C, D, E, Fx och F": "A-F",
        "Godkänd (G) eller Underkänd (U)": "U-G",
    }
    for text, scale in cases.items():
        assert rules.grading(doc_with(grading=text)).value == scale, text


def test_modules_simple(uu_sv):
    result = rules.modules(uu_sv, 10.0)
    assert result.value == [
        {"name": "Skriftligt prov vid kursens slut", "credits": 8.0},
        {"name": "Skriftliga och muntliga redovisningsuppgifter", "credits": 2.0},
    ]


def test_modules_nested_sentence():
    doc = doc_with(
        assessment="Teorin (6 hp) examineras genom skriftligt prov (5 hp) och seminarier "
        "(1 hp).\n\nGrupprojekt (4 hp) fordrar en presentation."
    )
    result = rules.modules(doc, 10.0)
    assert [m["name"] for m in result.value] == ["Teorin", "Grupprojekt"]
    assert [p["credits"] for p in result.value[0]["parts"]] == [5.0, 1.0]


def test_modules_overview_paragraph():
    doc = doc_with(
        assessment="Teori (7 hp); Praktik (8 hp)\n\n"
        "Teoridelen examineras genom skriftliga prov (7 hp). Praktikdelen fordrar journal (5 hp) "
        "samt muntlig redovisning (3 hp)."
    )
    result = rules.modules(doc, 15.0)
    assert [m["name"] for m in result.value] == ["Teori", "Praktik"]


def test_modules_none_listed_is_confident():
    doc = doc_with(assessment="Skriftlig tentamen.")
    result = rules.modules(doc, 7.5)
    assert result.value == [] and result.confidence >= 0.9


def test_heading_classifier():
    assert classify_heading("Förväntade studieresultat") == ("learning_outcomes", 1.0)
    assert classify_heading("Examinationsformer")[0] == "assessment"
    assert classify_heading("Intended learning outcomes")[0] == "learning_outcomes"
    assert classify_heading("Kontakt")[0] is None


def test_segment_markdown():
    md = "# Kursplan\n\nNivå: grund\n\n## Mål\n\n- A\n\n## Examination\n\nTentamen (7,5 hp)."
    doc = segment_markdown(md, "sv")
    assert doc.structure == HEADINGS
    assert doc.text("learning_outcomes") == "- A"
    assert doc.text("assessment") == "Tentamen (7,5 hp)."
