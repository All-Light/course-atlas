import pytest

from atlas.terms import from_susa, parse_term, sort_key
from atlas.text import html_to_markdown, is_grounded, lang_strings


@pytest.mark.parametrize(
    ("text", "term"),
    [
        ("Hösten 2025", "2025-HT"),
        ("Kursplan giltig från och med höstterminen 2013, version 2", "2013-HT"),
        ("Vårterminen 2026", "2026-VT"),
        ("VT 2024", "2024-VT"),
        ("HT25", "2025-HT"),
        ("Autumn 2025", "2025-HT"),
        ("Spring semester 2027", "2027-VT"),
        ("no term here", None),
    ],
)
def test_parse_term(text, term):
    assert parse_term(text) == term


def test_susa_term_codes_and_order():
    assert from_susa("20262") == "2026-HT"
    assert from_susa("20271") == "2027-VT"
    assert sorted(["2027-VT", "2026-HT", "2026-VT"], key=sort_key) == [
        "2026-VT",
        "2026-HT",
        "2027-VT",
    ]
    with pytest.raises(ValueError):
        from_susa("20263")


def test_html_to_markdown_lists_and_cleanup():
    html = (
        "<p>Efter kursen ska studenten kunna</p><ul><li>an&shy;vän&shy;da A;</li><li>B.</li></ul>"
    )
    md = html_to_markdown(html)
    assert md == "Efter kursen ska studenten kunna\n\n- använda A;\n- B."


def test_html_to_markdown_headings_and_emphasis():
    md = html_to_markdown("<h3>Betyget E</h3><p>Eleven <strong>beskriver</strong> x.</p>")
    assert md.startswith("### Betyget E")
    assert "**beskriver**" in md


def test_grounding_ignores_case_whitespace_and_edges():
    source = "* Redogöra för begreppen  gränsvärde och derivata;"
    assert is_grounded("redogöra för begreppen gränsvärde och derivata", source)
    assert not is_grounded("redogöra för integraler", source)
    assert not is_grounded("", source)


def test_lang_strings_maps_susa_codes():
    value = {
        "strings": [
            {"lang": "swe", "value": "Envariabelanalys"},
            {"lang": "eng", "value": "Calculus"},
        ]
    }
    assert lang_strings(value) == {"sv": "Envariabelanalys", "en": "Calculus"}
