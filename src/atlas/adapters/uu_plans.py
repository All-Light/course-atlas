"""UU programme and package pages. Only structured membership nodes create entries."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ..extract.rules import NUM, to_float
from ..http import FetchResult
from ..store import prune
from ..terms import parse_term, sort_key
from ..text import html_to_markdown
from .uu import _STATE, _VARIANT, BASE, SOURCE_ID

Record = dict[str, Any]
_PLAN_LINK = re.compile(
    rf'<a[^>]+href="/utbildning/(utbildningsplan|studieplan)\?query=({SOURCE_ID})"[^>]*>'
    r"(.*?)</a>",
    re.S,
)
_MEMBER_LINK = re.compile(
    r'<a[^>]+href="/(?:utbildning/kurs|en/study/course)\?query=([A-Za-z0-9]+)"[^>]*>'
    r"(.*?)</a>",
    re.S,
)
# Selma labels use "5 av 10 hp" (also "av" in English) for a split course.
_PORTION = re.compile(rf",\s*({NUM})\s+(?:av|of)\s*$", re.I)
_AMOUNT = re.compile(rf"({NUM})\s*(hp|högskolepoäng|credits?|veckor?|weeks?|fup)\b", re.I)


def states(page: str, key: str) -> Iterator[Record]:
    for blob in _STATE.findall(page):
        if f'"{key}"' in blob:
            state = json.loads(blob)
            if key in state:
                yield state


@dataclass(frozen=True)
class Revision:
    kind: str
    id: str
    term: str
    variant: int

    @property
    def url(self) -> str:
        return f"{BASE}/utbildning/{self.kind}?query={self.id}"


def revision(kind: str, source_id: str, label: str) -> Revision:
    label = html_to_markdown(label)
    term = parse_term(label)
    if not term or not re.fullmatch(SOURCE_ID, source_id):
        raise ValueError(f"Unknown UU revision {source_id} {label}")
    match = _VARIANT.search(label)
    return Revision(kind, source_id, term, int(match[1]) if match else 1)


def active(revisions: Iterable[Revision], term: str) -> list[Revision]:
    """Select within one track and document type, including same-term amendments."""
    refs = list(dict.fromkeys(revisions))
    now = sort_key(term)
    current = max((sort_key(r.term) for r in refs if sort_key(r.term) <= now), default=now)
    return [r for r in refs if sort_key(r.term) >= current]


def listings(page: str, term: str) -> list[Revision]:
    refs = [revision(*m) for m in _PLAN_LINK.findall(page)]
    return [
        r
        for kind in ("utbildningsplan", "studieplan")
        for r in active((ref for ref in refs if ref.kind == kind), term)
    ]


def source(page: FetchResult) -> Record:
    return {"url": page.url, "sha256": page.sha256}


def amount(text: str) -> Record | None:
    if m := _AMOUNT.search(html_to_markdown(text)):
        unit = m[2].lower()
        system = "weeks" if unit.startswith(("veck", "week")) else "fup" if unit == "fup" else "hp"
        return {"value": to_float(m[1]), "system": system}
    return None


def title(text: str) -> str:
    label = html_to_markdown(text).strip()
    if match := _AMOUNT.search(label):
        label = _PORTION.sub("", label[: match.start()]).rstrip(" ,")
    return label


def entry(
    code: str,
    names: Record,
    credits: Record | None,
    order: int,
    location: str,
    status: str = "unspecified",
) -> Record:
    if not re.fullmatch("[A-ZÅÄÖ0-9]+", code):
        raise ValueError(f"Unexpected member code {code!r}")
    return prune(
        {
            "code": code,
            "title": names,
            "credits": credits,
            "status": status,
            "order": order,
            "location": location,
            "unresolved": True,
        }
    )


def package_members(page: str) -> list[tuple[str, str]]:
    _, marker, card = page.partition("education-courses-in-package-card")
    if not marker:
        return []
    return _MEMBER_LINK.findall(card.split("</div>", 1)[0])


def package(code: str, sv: FetchResult, en: FetchResult | None) -> Record:
    rows = package_members(sv.text)
    if not rows:
        raise ValueError("Missing or empty UU package card")
    english = dict(package_members(en.text)) if en else {}
    entries = []
    for i, (member, label) in enumerate(rows, 1):
        names = {"sv": title(label), "en": title(english.get(member, ""))}
        entries.append(
            entry(member, names, amount(label), i, f"education-courses-in-package-card/a[{i}]")
        )
    return prune(
        {
            "code": code,
            "institution": "uu",
            "kind": "package",
            "snapshot": sv.fetched_at[:10],
            "method": "rule",
            "source": source(sv),
            "english_source": source(en) if en else None,
            "entries": entries,
        }
    )


def catalogue(code: str, pages: dict[str, FetchResult]) -> Record:
    """Only import catalogue facts from a matching UU course, never a package."""
    record: Record = {
        "code": code,
        "kind": "course",
        "institution": "uu",
        "title": {},
        "description": {},
        "sources": {"uu": {}},
        "urls": {},
    }
    for lang, page in pages.items():
        header = next(
            (
                s
                for s in states(page.text, "typeCode")
                if s["typeCode"] == "course" and code in s.get("codes", [])
            ),
            None,
        )
        if not header:
            raise ValueError(f"No matching UU course header for {code} ({lang})")
        record["title"][lang] = html_to_markdown(header["name"])
        record["urls"][lang] = page.url
        record["sources"]["uu"][lang] = source(page)
        if lang == "sv":
            record["credits"] = amount(header.get("credits", ""))
            record["cycle"] = {
                "Grundnivå": "first",
                "Avancerad nivå": "second",
                "Förutbildning": "preparatory",
                "Forskarnivå": "third",
            }.get(header.get("level"))
        match = re.search(
            r"<h2>(?:Om kursen|About the course)</h2>\s*"
            r"<!-- HTML_TAG_START -->(.*?)<!-- HTML_TAG_END -->",
            page.text,
            re.S,
        )
        if match:
            record["description"][lang] = html_to_markdown(match[1])
    return prune(record)


def overview(page: str) -> str:
    """The unversioned programme overview, limited to its own content portlet."""
    match = re.search(
        r'<div id="(?:Programoversiktinnehall|Upplagginnehall|'
        r'Programmeoutlinecontent|Programmeoverviewcontent)">.*?'
        r'<div class="sv-text-portlet-content">(.*?)</div>',
        page,
        re.S | re.I,
    )
    return html_to_markdown(match[1]) if match else ""


def english_url(ref: Revision) -> str:
    path = "outline" if ref.kind == "studieplan" else "programme-syllabus"
    return f"{BASE}/en/study/{path}?query={ref.id}"


def document(page: FetchResult, ref: Revision, code: str) -> Record:
    key = "outline" if ref.kind == "studieplan" else "programmeSyllabus"
    state = next(states(page.text, key), {})
    data = state.get(key) or {}
    if str(data.get("id")) != ref.id or data.get("code") != code:
        raise ValueError(f"Expected {code} {ref.kind} {ref.id} at {page.url}")
    return state


def linked(state: Record, term: str) -> Iterator[Revision]:
    """The syllabus index lists all tracks, even when only one appears in Susa."""

    def select(kind: str, items: list[Record]) -> list[Revision]:
        return active((revision(kind, str(x["id"]), x["name"]) for x in items), term)

    if "programmeSyllabus" in state:
        yield from select("utbildningsplan", state["revisions"])
        for track in state["outlineRevisions"]:
            yield from select("studieplan", track["revisions"])
    else:
        yield from select("studieplan", state["revisions"])
        yield from select("utbildningsplan", state["programmeSyllabusRevisions"])


def bilingual(data: Record, key: str) -> Record:
    return prune({lang: html_to_markdown(data.get(key + lang.title())) for lang in ("sv", "en")})


def status_for(heading: str, requirement: str = "") -> str:
    """Only direct statements. A Ladok choice may itself be a compulsory track."""
    heading = heading.strip(" :.*").casefold()
    if re.fullmatch(r"(?:villkorligt |villkorat |val)obligatoriska kurser", heading):
        return "conditionally_compulsory"
    if re.fullmatch(r"obligatoriska kurser(?: inom (?:inriktningen|profilen))?", heading):
        return "compulsory"
    if re.fullmatch(
        r"(?:valbara|valfria) kurser(?:,? [\d,.]+ hp(?:\. exempel på kurser nedan)?)?", heading
    ):
        return "elective"
    if re.fullmatch(r"valbar kurs, [\d,.]+ hp\. föreslagen kurs nedan", heading):
        return "recommended"
    if re.fullmatch(r"obligatoriska kurser period [1-4]", heading):
        return "compulsory"
    if re.fullmatch(r"tillvalskurser(?: period [1-4])?", heading):
        return "elective"
    if re.fullmatch(r"välj (?:en|[\d,.]+ hp) av (?:dessa|följande) kurser", heading):
        return "elective"
    if re.match(
        r"^(?:valbara|valfria) kurser avancerad nivå \d+ hp\.", heading or requirement.casefold()
    ):
        return "elective"
    if heading == "rekommenderade kurser":
        return "recommended"
    if re.fullmatch(
        r"alla kurser inom (?:inriktningen|profilen) är obligatoriska\.?", requirement.strip(), re.I
    ):
        return "conditionally_compulsory"
    return "unspecified"


def selma(
    blocks: list[Record],
    path: str,
    marked: bool,
    semester: int | None,
    period: str | None = None,
    heading: Record | None = None,
) -> Iterator[Record]:
    notes = []
    for i, block in enumerate(blocks):
        here = f"{path}[{i}]"
        if block["type"] == "text":
            notes.append(bilingual(block, "text"))
        elif block["type"] == "period":
            yield from selma(
                block["content"],
                here + ".content",
                marked,
                semester,
                html_to_markdown(block["period"]["nameSv"]),
                heading,
            )
        elif block["type"] == "courses":
            rows = []
            requirement = join_text(notes)
            for j, item in enumerate(block["courses"]):
                labels = bilingual(item, "linkText")
                names = {lang: title(label) for lang, label in labels.items()}
                status = (
                    "compulsory"
                    if marked and item.get("compulsory")
                    else status_for(requirement.get("sv", ""))
                )
                rows.append(
                    entry(
                        item["code"],
                        names,
                        amount(labels.get("sv") or labels.get("en", "")),
                        j + 1,
                        f"{here}.courses[{j}]",
                        status,
                    )
                )
                label = labels.get("sv") or labels.get("en", "")
                total = _AMOUNT.search(label)
                if total and (portion := _PORTION.search(label[: total.start()])):
                    rows[-1]["allocated"] = to_float(portion[1])
            if rows:
                yield prune(
                    {
                        "semester": semester,
                        "period": period,
                        "heading": heading,
                        "requirement": requirement,
                        "entries": rows,
                    }
                )
            notes = []
        else:
            raise ValueError(f"Unknown Selma block at {here}: {block['type']}")


def join_text(parts: list[Record]) -> Record:
    return prune(
        {lang: "\n\n".join(p[lang] for p in parts if p.get(lang)) for lang in ("sv", "en")}
    )


def ladok(
    parts: list[Record], path: str, semester: int, heading: Record, requirement: Record
) -> Iterator[Record]:
    status = status_for(heading.get("sv", ""), requirement.get("sv", ""))
    group: Record = {}
    for i, part in enumerate(parts):
        if "education" not in part:
            continue
        edu = part["education"]
        allocations = [
            {"period": str(p["period"]), "value": p["credits"]}
            for session in edu.get("sessionPeriods") or []
            for p in session.get("periodCredits") or []
        ]
        period = ", ".join(dict.fromkeys(p["period"] for p in allocations))
        if not group or group.get("period", "") != period:
            if group:
                yield group
            group = prune(
                {
                    "semester": semester,
                    "period": period,
                    "heading": heading,
                    "requirement": requirement,
                }
            )
            group["entries"] = []
        row = entry(
            edu["code"],
            bilingual(edu, "name"),
            amount(edu.get("creditsNameSv") or edu.get("creditsNameEn", "")),
            len(group["entries"]) + 1,
            f"{path}[{i}].education",
            status,
        )
        if note := bilingual(part, "description"):
            row["note"] = note
            if re.fullmatch(
                r"Den som avser att avlägga magisterexamen ska välja kursen\.?",
                note.get("sv", "").strip(),
            ):
                row["status"] = "conditionally_compulsory"
        if allocations:
            row["allocations"] = allocations
        group["entries"].append(row)
    if group:
        yield group


def outline_groups(outline: Record, page: str) -> Iterator[Record]:
    # Scope the rendered compulsory heading to its semester. A choice is a separate group.
    rendered = re.split(r"<h2[^>]*>Termin (\d+)</h2>", page)
    sections = dict(zip(rendered[1::2], rendered[2::2], strict=True))
    for i, sem in enumerate(outline.get("semesters", [])):
        path = f"outline.semesters[{i}]"
        if not outline["isLadokOutline"]:
            heading = bilingual(sem, "name")
            number = re.fullmatch(r"Termin (\d+)", heading.get("sv", ""))
            yield from selma(
                sem["content"],
                path + ".content",
                outline["hasCompulsory"],
                int(number[1]) if number else None,
                heading=heading,
            )
            continue
        n = sem["number"]
        section = sections.get(str(n), "")
        mandatory = re.search(r"<h3[^>]*>Obligatoriska kurser</h3>\s*<ul", section)
        yield from ladok(
            sem["courses"],
            path + ".courses",
            n,
            {"sv": "Obligatoriska kurser"} if mandatory else {},
            {},
        )
        for j, choice in enumerate(sem["choices"]):
            yield from ladok(
                choice["parts"],
                f"{path}.choices[{j}].parts",
                n,
                bilingual(choice, "name"),
                bilingual(choice, "description"),
            )


def curriculum_text(data: Record, lang: str) -> str:
    parts = [html_to_markdown(data.get(k)) for k in ("layoutOfTheProgramme", "introductoryRemarks")]
    if not any(parts) and "instruction" in data:
        parts.append(html_to_markdown(data["instruction"]))

    def blocks(items: list[Record]) -> None:
        for b in items:
            if b["type"] == "text":
                parts.append(bilingual(b, "text").get(lang))
            if b["type"] == "period":
                parts.append(bilingual(b["period"], "name").get(lang))
                blocks(b["content"])

    for sem in data.get("semesters", []):
        if "content" in sem:
            parts.append(bilingual(sem, "name").get(lang))
            blocks(sem["content"])
        else:
            for item in sem["texts"] + sem["choices"]:
                for key in ("name", "description"):
                    parts.append(bilingual(item, key).get(lang))
    return "\n\n".join(x for x in parts if x)


def plan(ref: Revision, sv: FetchResult, state: Record, en: FetchResult | None) -> Record:
    from ..extract.rules import parse_date

    key = "outline" if ref.kind == "studieplan" else "programmeSyllabus"
    data = state[key]
    code = data["code"]
    other = document(en, ref, code)[key] if en else {}
    groups = list(outline_groups(data, sv.text))
    text = {"sv": curriculum_text(data, "sv"), "en": curriculum_text(other, "en")}
    if not groups and not any(text.values()):
        raise ValueError(f"No curriculum content in {ref.url}")
    track = None
    if track_code := data.get("specialisationCode"):
        track = {
            "code": track_code,
            "discontinued": data.get("specialisationDiscontinued"),
            "name": {"sv": data.get("specialisationName"), "en": other.get("specialisationName")},
        }
        for group in groups:
            group["track"] = track_code
    return prune(
        {
            "code": code,
            "institution": "uu",
            "kind": "program",
            "valid_from": ref.term,
            "variant": ref.variant,
            "decided_on": parse_date(html_to_markdown(data.get("finalisedDate"))),
            "track": track,
            "status": "structured" if groups else "course_list_not_available",
            "method": "rule",
            "source": {**source(sv), "type": ref.kind, "id": ref.id},
            "english_source": source(en) if en else None,
            "text": text,
            "groups": groups,
        }
    )
