"""Entry requirements: prose to a bounded normal form of resolvable requirements.

Shape (an OR of ANDs of ORs, three fixed levels, which covers nearly every syllabus):

    alternatives:              # one alternative suffices ("Alternativ 1: ... Alternativ 2: ...")
      - all_of:                # every group of the alternative is required
          - any_of: [leaf, leaf]   # "A or B"
          - any_of: [leaf]         # "and C"

Leaves name what is required: `course`, `school_course`, `credits`, `degree`,
`program`, `basic_eligibility`, `area_eligibility`, `language`, `other`. Codes are only
ever filled in by deterministic lookups against the catalogue, never by a model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..text import clean_text, normalize_for_match
from .fields import FieldResult

# fmt: off
CONNECTIVES = set(
    """och eller samt minst av en ett någon kurserna kursen kurser ska skall vara
    genomgången genomgångna genomgått godkänd godkända godkänt läsas läses parallellt med
    motsvarande kunskaper följande de den det inom i på från omfattande sammanlagt varav
    krävs även inklusive alternativt alternativ alt dessutom resultat grund nivå studier
    avklarade avklarad avklarat därutöver programmet behörighet
    the of and or one any course courses completed passed equivalent at least in parallel with
    be must to from credits including also required requirements entry admission plus following
    knowledge corresponding concurrently either taken alternative alternatively""".split()
)
# fmt: on
CONCURRENT = re.compile(r"parallellt|samtidigt|concurrently|in parallel", re.I)
EQUIVALENT = re.compile(r"motsvarande|or equivalent|equivalent", re.I)
ANY_OF_INTRO = re.compile(
    r"\b(?:en|ett|någon|one)\s+(?:av|of)\s+(?:följande\s+)?"
    r"(?:kurserna|kurser|the courses|the following(?: courses)?)\b",
    re.I,
)
# "En av kurserna A, B eller C ska vara genomgången": the list itself names the courses,
# so its items are course titles even when the catalogue no longer knows them.
ENUMERATION_END = re.compile(
    r"\s+(?:ska|skall|måste|krävs|is|are|must|should|has|have)\b|\.(?:\s|$)|$", re.I
)
ENUMERATION_SEP = re.compile(r",\s*|\s+(?:eller|or)\s+", re.I)
# "Alternativ 1: ...", "alt. 1) ...", "Alternative 2: ..."
ALT_MARKER = re.compile(r"\b(?:alternativ|alternative|alt\.?)\s*(\d)\s*[:)]\s*", re.I)
ALT_WORD = re.compile(r",?\s+(?:alternativt|alternatively)\s+", re.I)
PROGRAM = re.compile(r"(?:^|(?<=[:.]\s))(?:inom|within)\s+(?P<name>[^:]{4,80}?)\s*:", re.I)
BASIC = re.compile(r"grundläggande behörighet|general entry requirements|basic eligibility", re.I)
AREA = re.compile(r"områdesbehörighet\s+(A?\d+[a-z]?)", re.I)
DEGREE = re.compile(
    r"(?:kandidat|master|magister|yrkes|lärar|högskoleingenjörs|civilingenjörs)examen"
    r"(?:\s+(?:med inriktning mot|i|inom)\s+[^,.;()]+)?|"
    r"bachelor'?s degree|master'?s degree|degree of (?:bachelor|master)",
    re.I,
)
_CREDIT_TAIL = r"(?=[,.;()]|\s+(?:och|samt|and|eller|or|inklusive|including|varav|of which)\b|$)"
CREDITS = re.compile(
    r"(?:minst\s+|at least\s+)?(\d+(?:[.,]\d+)?)\s*(?:hp|högskolepoäng|credits|ects)\b"
    r"(?:\s+(?:avklarade\s+kurser\s+)?(?:(?:inom|i|in|within|from)\s+)?"
    r"(?!inklusive|including|varav|samt|och|eller|alternativt)"
    r"(?P<field>[a-zåäö][^,.;()]*?))?" + _CREDIT_TAIL,
    re.I,
)
SCHOOL_SUBJECTS = (
    r"Matematik|Fysik|Kemi|Biologi|Engelska|Svenska(?: som andraspråk)?|Samhällskunskap|"
    r"Historia|Naturkunskap|Teknik|Geografi|Religionskunskap|Moderna språk"
)
SCHOOL_GENERIC = re.compile(
    rf"\b(?P<subject>{SCHOOL_SUBJECTS})\s+(?:nivå\s+)?"
    r"(?P<level>\d[a-e]?\d?(?:\s*\+\s*\d[a-e]?\d?)*|[A-E])\b(?!\s*[-–])",
)
BARE_LEVEL = re.compile(r"(?<![\w+])(\d[a-c]\d?(?:\s*\+\s*\d[a-c]\d?)+|\d[a-c]\d?)(?![\w])")
TITLE_BEFORE_CREDITS = re.compile(
    r"(?P<title>[A-ZÅÄÖ][\wåäöÅÄÖ]*(?:\s+[\wåäöÅÄÖ-]+){0,7}?)\s*,?\s+"
    r"(?P<credits>\d+(?:[.,]\d+)?)\s*hp\b" + _CREDIT_TAIL
)


@dataclass
class Index:
    """Lookups that turn names into codes. Built from the catalogue and Skolverket data."""

    course_titles: dict[str, list[str]] = field(default_factory=dict)  # normalised -> codes
    course_code_re: re.Pattern[str] | None = None
    known_codes: set[str] = field(default_factory=set)
    school_courses: dict[str, str] = field(default_factory=dict)  # normalised name -> code
    _sorted: dict[str, list[tuple[str, Any]]] = field(default_factory=dict, repr=False)

    def longest_first(self, which: str) -> list[tuple[str, Any]]:
        """Titles or school course names, longest first, computed once per index."""
        if which not in self._sorted:
            table = self.course_titles if which == "titles" else self.school_courses
            self._sorted[which] = sorted(table.items(), key=lambda kv: -len(kv[0]))
        return self._sorted[which]


@lru_cache(maxsize=8192)
def _phrase(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")


@dataclass
class _Leaf:
    start: int
    end: int
    data: dict[str, Any]


def _course_leaf(title: str, index: Index) -> dict[str, Any]:
    leaf: dict[str, Any] = {"kind": "course", "title": title}
    codes = index.course_titles.get(normalize_for_match(title), [])
    if len(codes) == 1:
        leaf["code"] = codes[0]
    elif codes:
        leaf["candidates"] = sorted(codes)
    else:
        leaf["unresolved"] = True
    return leaf


def _find_leaves(text: str, index: Index) -> list[_Leaf]:
    leaves: list[_Leaf] = []
    taken = [False] * len(text)

    def claim(start: int, end: int, data: dict[str, Any]) -> None:
        if start >= end or any(taken[start:end]):
            return
        for i in range(start, end):
            taken[i] = True
        leaves.append(_Leaf(start, end, data))

    low = text.casefold()
    for m in PROGRAM.finditer(text):
        claim(m.start("name"), m.end("name"), {"kind": "program", "name": m.group("name")})
    for m in BASIC.finditer(text):
        claim(m.start(), m.end(), {"kind": "basic_eligibility"})
    for m in AREA.finditer(text):
        claim(m.start(), m.end(), {"kind": "area_eligibility", "code": m.group(1).upper()})
    if index.course_code_re:
        for m in index.course_code_re.finditer(text):
            code = m.group(0).upper()
            leaf: dict[str, Any] = {"kind": "course", "code": code}
            if index.known_codes and code not in index.known_codes:
                leaf["unresolved"] = True
            claim(m.start(), m.end(), leaf)
    # Longest names first, so "Algebra och geometri" wins over "Algebra".
    # Thousands of titles: a substring test first, a (cached) regex only for those present.
    for name, _codes in index.longest_first("titles"):
        if len(name) < 6 or name not in low:
            continue
        for m in _phrase(name).finditer(low):
            claim(m.start(), m.end(), _course_leaf(text[m.start() : m.end()], index))
    for intro in ANY_OF_INTRO.finditer(text):
        end = ENUMERATION_END.search(text, intro.end())
        stop = end.start() if end else len(text)
        pos = intro.end()
        for sep in [*ENUMERATION_SEP.finditer(text, pos, stop), None]:
            item_end = sep.start() if sep else stop
            raw = text[pos:item_end]
            start = pos + len(raw) - len(raw.lstrip())
            item = raw.strip()
            if 3 <= len(item) <= 80 and item[:1].isupper():
                claim(start, start + len(item), _course_leaf(item, index))
            if sep is None:
                break
            pos = sep.end()
    for name, code in index.longest_first("school"):
        if name not in low:
            continue
        for m in _phrase(name).finditer(low):
            claim(
                m.start(),
                m.end(),
                {"kind": "school_course", "code": code, "name": text[m.start() : m.end()]},
            )
    for m in SCHOOL_GENERIC.finditer(text):
        claim(m.start(), m.end(), {"kind": "school_course", "name": m.group(0)})
    _bare_levels(text, leaves, claim)
    for m in DEGREE.finditer(text):
        claim(m.start(), m.end(), {"kind": "degree", "name": m.group(0).strip()})
    for m in TITLE_BEFORE_CREDITS.finditer(text):
        title = m.group("title").strip()
        if not taken[m.start("title")] and not _is_school_subject(title):
            claim(m.start("title"), m.end("title"), _course_leaf(title, index))
    for m in CREDITS.finditer(text):
        leaf = {"kind": "credits", "min": float(m.group(1).replace(",", "."))}
        if m.group("field"):
            leaf["field"] = m.group("field").strip()
        claim(m.start(), m.end(), leaf)
    leaves.sort(key=lambda leaf: leaf.start)
    return _attach_course_credits(text, leaves)


def _is_school_subject(title: str) -> bool:
    return bool(re.fullmatch(rf"(?:{SCHOOL_SUBJECTS})(?:\s+\w+)?", title))


def _bare_levels(text: str, leaves: list[_Leaf], claim: Any) -> None:
    """'Fysik 1a eller 1b1+1b2': a bare level inherits the subject named just before it."""
    school = sorted(
        (lf for lf in leaves if lf.data["kind"] == "school_course"), key=lambda lf: lf.start
    )
    for m in BARE_LEVEL.finditer(text):
        before = [lf for lf in school if lf.end <= m.start() and m.start() - lf.end <= 40]
        if not before:
            continue
        subject = re.match(SCHOOL_SUBJECTS, before[-1].data["name"])
        if subject:
            claim(
                m.start(),
                m.end(),
                # `quote` is the exact source span; the name adds the inherited subject.
                {
                    "kind": "school_course",
                    "name": f"{subject.group(0)} {m.group(0)}",
                    "quote": m.group(0),
                },
            )


def _attach_course_credits(text: str, leaves: list[_Leaf]) -> list[_Leaf]:
    """'Organisk kemi I, 10 hp' is the size of the course, not a separate requirement."""
    out: list[_Leaf] = []
    for leaf in leaves:
        prev = out[-1] if out else None
        if (
            prev is not None
            and leaf.data["kind"] == "credits"
            and "field" not in leaf.data
            and prev.data["kind"] == "course"
            and re.fullmatch(r"[\s,]*", text[prev.end : leaf.start])
        ):
            prev.data["credits"] = leaf.data["min"]
            prev.end = leaf.end
            continue
        out.append(leaf)
    return out


def _residual_ratio(text: str, leaves: list[_Leaf]) -> float:
    mask = list(text)
    for leaf in leaves:
        for i in range(leaf.start, leaf.end):
            mask[i] = " "
    for m in ALT_MARKER.finditer(text):
        for i in range(m.start(), m.end()):
            mask[i] = " "
    rest = re.findall(r"[^\W\d_]+", "".join(mask).casefold())
    content = [w for w in rest if w not in CONNECTIVES and len(w) > 2]
    words = re.findall(r"[^\W\d_]+", text.casefold())
    return len(content) / max(len(words), 1)


def _alternative_spans(text: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Return (alternative spans, common spans). Common text applies to every alternative."""
    markers = list(ALT_MARKER.finditer(text))
    if len(markers) >= 2:
        spans = []
        for m, nxt in zip(markers, [*markers[1:], None], strict=False):
            spans.append((m.end(), nxt.start() if nxt else len(text)))
        common = [(0, markers[0].start())]
        inline = markers[-1].group(0).rstrip().endswith(")")
        if inline:  # "alt. 2) 90 hp biologi. Engelska 6." - the last one ends at the period
            last_start, last_end = spans[-1]
            period = re.search(r"\.\s+(?=[A-ZÅÄÖ(])", text[last_start:last_end])
            if period:
                cut = last_start + period.end()
                spans[-1] = (last_start, cut)
                common.append((cut, len(text)))
        return spans, common
    word = ALT_WORD.search(text)
    if word:
        return [(0, word.start()), (word.end(), len(text))], []
    return [(0, len(text))], []


def _cnf(text: str, leaves: list[_Leaf], concurrent: bool) -> list[dict[str, Any]]:
    """Group neighbouring leaves: 'eller'/'or'/'/' joins alternatives into one any_of."""
    if not leaves:
        return []
    datas = []
    for leaf in leaves:
        d = dict(leaf.data)
        if concurrent and d["kind"] == "course":
            d["concurrent_ok"] = True
        datas.append(d)
    window = text[max(leaves[0].start - 60, 0) : leaves[-1].end]
    if ANY_OF_INTRO.search(window):
        courses = [d for d in datas if d["kind"] == "course"]
        rest = [[d] for d in datas if d["kind"] != "course"]
        groups = [courses, *rest] if courses else rest
    else:
        groups = [[datas[0]]]
        for prev, leaf, d in zip(leaves, leaves[1:], datas[1:], strict=False):
            between = text[prev.end : leaf.start]
            if re.search(r"\beller\b|\bor\b|/", between, re.I) and not re.search(
                r"\b(?:och|samt|and)\b|[;:]", between, re.I
            ):
                groups[-1].append(d)
            else:
                groups.append([d])
    return [{"any_of": g} for g in groups if g]


def structure(text: str, leaves: list[_Leaf]) -> dict[str, Any]:
    concurrent = bool(CONCURRENT.search(text))
    spans, common = _alternative_spans(text)

    def inside(leaf: _Leaf, regions: list[tuple[int, int]]) -> bool:
        return any(a <= leaf.start < b for a, b in regions)

    shared = [lf for lf in leaves if inside(lf, common)]
    alternatives = []
    for span in spans:
        own = [lf for lf in leaves if inside(lf, [span])]
        groups = _cnf(text, shared, concurrent) + _cnf(text, own, concurrent)
        if groups:
            alternatives.append({"all_of": groups})
    out: dict[str, Any] = {"alternatives": alternatives}
    if EQUIVALENT.search(text):
        out["equivalent_ok"] = True
    return out


def extract(text: str, index: Index) -> FieldResult:
    text = clean_text(re.sub(r"[*_#]", "", text or "")).strip()
    if not text:
        return FieldResult("prerequisites", None, "rule", 0.9, notes=["no entry requirements"])
    leaves = _find_leaves(text, index)
    bare = text.rstrip(".").strip()
    if not leaves and len(bare.split()) <= 7 and re.fullmatch(r"[A-ZÅÄÖ][^\d,;:()]{2,70}", bare):
        # The whole requirement is one name, e.g. "Baskurs i matematik".
        leaves = [_Leaf(0, len(bare), _course_leaf(bare, index))]
    residual = _residual_ratio(text, leaves)
    value = {"text": text, "requirements": structure(text, leaves)}
    unresolved = sum(
        1 for leaf in leaves if leaf.data["kind"] == "course" and "code" not in leaf.data
    )
    if not leaves:
        conf = 0.1
    else:
        # Unresolvable titles are still correct requirements; they cost little confidence.
        conf = 0.95 - 1.5 * residual - 0.05 * min(unresolved, 3)
    return FieldResult(
        "prerequisites",
        value,
        "rule",
        max(conf, 0.0),
        evidence=[text[leaf.start : leaf.end] for leaf in leaves],
        features={
            "residual_ratio": round(residual, 3),
            "leaves": float(len(leaves)),
            "unresolved": float(unresolved),
            "alternatives": float(len(value["requirements"]["alternatives"])),
        },
    )


def iter_leaves(requirements: dict[str, Any] | None):
    for alt in (requirements or {}).get("alternatives", []):
        for group in alt.get("all_of", []):
            yield from group.get("any_of", [])


def resolve_leaf(leaf: dict[str, Any], index: Index) -> dict[str, Any]:
    """Fill codes into a model-produced leaf from its quote (models never supply codes)."""
    quote = leaf.get("quote", "").strip()
    kind = leaf.get("kind")
    if kind == "course":
        if index.course_code_re and (m := index.course_code_re.search(quote)):
            out: dict[str, Any] = {"kind": "course", "code": m.group(0).upper()}
            if index.known_codes and out["code"] not in index.known_codes:
                out["unresolved"] = True
        else:
            out = _course_leaf(quote, index)
        if leaf.get("concurrent_ok"):
            out["concurrent_ok"] = True
        return out
    if kind == "school_course":
        out = {"kind": kind, "name": quote}
        if code := index.school_courses.get(normalize_for_match(quote)):
            out["code"] = code
        return out
    if kind == "credits":
        out = {"kind": kind}
        if m := re.search(r"(\d+(?:[.,]\d+)?)", quote):
            out["min"] = float(m.group(1).replace(",", "."))
        if f := re.search(r"(?:hp|credits)\s+(?:(?:inom|i|in|within)\s+)?(.+)$", quote, re.I):
            out["field"] = f.group(1).strip(" .,")
        return out
    if kind == "area_eligibility":
        m = AREA.search(quote)
        return {"kind": kind, "code": m.group(1).upper() if m else quote}
    if kind == "basic_eligibility":
        return {"kind": kind}
    if kind == "other":
        return {"kind": kind, "text": quote}
    return {"kind": kind, "name": quote}
