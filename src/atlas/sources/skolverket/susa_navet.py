"""Susa-navet (Skolverket): the national catalogue of education offerings, CC0.

Susa-navet gives every higher-education course and programme code with titles, credits,
level, eligibility prose and a link to the official page. It does not carry syllabus
content; that comes from institution adapters. Here it is the index (what exists), the
fetch list (where the syllabus lives) and the change feed (`--since`).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from ...adapters import default_adapter
from ...store import course_dir, institution_dir, iter_institutions, program_dir
from ...terms import from_susa, sort_key
from ...text import LANG_CODES, lang_strings
from .. import register
from ..base import Option, Output, SourceError, SyncContext
from . import SkolverketSource

PAGE_SIZE = 2000
INFO_ID = re.compile(
    r"^i\.uoh\.(?P<inst>[a-z0-9]+)\.(?P<code>[^.]+)\.(?P<app>[^.]+)\.(?P<term>\d{5})$"
)
CYCLES = {
    "grund": "first",
    "avancerad": "second",
    "forskar": "third",
    "grundavancerad": "first-second",  # integrated programmes, e.g. civilingenjör
    "förutbildning": "preparatory",  # bastermin, basår
}
KINDS = {"kurs": "course", "program": "program", "kurspaket": "package"}


@register
class SusaNavetSource(SkolverketSource):
    id = "susa-navet"
    aliases = ("susa",)
    title = "Susa-navet"
    homepage = "https://api.skolverket.se/susa-navet/swagger-ui/index.html"
    description = "Higher-education catalogue: institutions, courses, programmes."
    api_path = "susa-navet/emil3"
    max_age = 6 * 3600
    options = (
        Option(
            ("--institution", "-i"),
            "institution id, e.g. uu (repeatable; default: those already in data/)",
            repeat=True,
        ),
        Option(("--all-institutions",), "every higher-education institution", switch=True),
        Option(("--since",), "only records changed since this date (YYYY-MM-DD)"),
    )
    outputs = (
        Output(
            "se/*/institution.yaml",
            "institution.schema.json",
            "institution",
            id_field="id",
            id_from="parent",
        ),
        Output("se/*/courses/*/course.yaml", "course.schema.json", "course", id_from="parent"),
        Output(
            "se/*/programs/*/program.yaml", "program.schema.json", "programme", id_from="parent"
        ),
    )

    def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None:
        api = self.api(ctx)
        since = opts["since"]
        providers = {
            p["id"].split(".")[-1]: p
            for p in api.items(
                "educationProviders",
                "educationProviders",
                {"schoolType": "HS"},
                first_page={"page": 0, "size": PAGE_SIZE},
            )
            if p["id"].startswith("p.uoh.")
        }
        if opts["all_institutions"]:
            targets = sorted(providers)
        else:
            targets = sorted(
                opts["institution"] or [p.name for p in iter_institutions(ctx.data_dir)]
            )
        if not targets:
            raise SourceError("susa-navet: name institutions with -i, or use --all-institutions")
        unknown = [t for t in targets if t not in providers]
        if unknown:
            raise SourceError(f"susa-navet: unknown institution(s): {', '.join(unknown)}")

        events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for inst in targets:
            for ev in api.items(
                "educationEvents",
                "educationEvents",
                {"providerId": f"p.uoh.{inst}", "updatedSince": since},
                first_page={"page": 0, "size": PAGE_SIZE},
            ):
                events[ev["content"]["education"]].append(ev)

        # /educationInfos ignores providerId: page through all, keep the wanted ones.
        grouped: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        wanted = set(targets)
        skipped = 0
        for info in api.items(
            "educationInfos",
            "educationInfos",
            {"schoolType": "HS", "updatedSince": since},
            first_page={"page": 0, "size": PAGE_SIZE},
        ):
            m = INFO_ID.match(info["id"])
            if not m:
                skipped += 1
            elif m["inst"] in wanted and info.get("status", "ACTIVE") == "ACTIVE":
                grouped[m["inst"]][info["content"]["code"].upper()].append(info)
        if skipped:
            ctx.note(f"{skipped} record(s) with unrecognised ids skipped")

        data = ctx.data_dir
        for inst in targets:
            path = institution_dir(data, "se", inst) / "institution.yaml"
            ctx.write("institution", path, institution_record(providers[inst], ctx.existing(path)))
            for code, infos in sorted(grouped[inst].items()):
                kind = KINDS.get(
                    (infos[0]["content"].get("configuration") or {}).get("code"), "course"
                )
                if kind == "course":
                    path = course_dir(data, "se", inst, code) / "course.yaml"
                else:
                    path = program_dir(data, "se", inst, code) / "program.yaml"
                record = education_record(
                    inst, code, infos, events, ctx.existing(path), delta=bool(since)
                )
                ctx.write(
                    "course" if kind == "course" else "programme",
                    path,
                    record,
                    keep_empty=("published_syllabi",),
                )


# -- mapping (pure) ---------------------------------------------------------------------


def institution_record(provider: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    content = provider["content"]
    inst = provider["id"].split(".")[-1]
    body = ((content.get("responsibleBody") or {}).get("type") or {}).get("code")
    urls = _lang_urls(content.get("url"))
    return {
        "id": inst,
        "country": "se",
        "name": lang_strings(content.get("name")),
        "responsible_body": body,
        "website": urls.get("sv") or urls.get("en"),
        "adapter": existing.get("adapter") or default_adapter(inst),
        # Syllabi of state universities are decisions of a public authority (URL 9 §) and
        # not covered by copyright; for other bodies keep structured facts and link out.
        "syllabus_text_policy": existing.get("syllabus_text_policy")
        or ("verbatim" if body == "statlig" else "facts-only"),
        "sources": {"susa_navet": {"provider_id": provider["id"]}},
    }


def education_record(
    inst: str,
    code: str,
    infos: list[dict[str, Any]],
    events: dict[str, list[dict[str, Any]]],
    existing: dict[str, Any],
    *,
    delta: bool = False,
) -> dict[str, Any]:
    """Merge every Susa-navet offering of one code into a single catalogue record.

    In delta mode (`--since`) only changed offerings arrive, so ids accumulate with the
    existing record instead of replacing it; a full sync resets them.
    """
    infos = sorted(infos, key=lambda i: (i["content"].get("lastEdited") or "", i["id"]))
    latest = infos[-1]["content"]
    terms = sorted(
        {from_susa(m["term"]) for i in infos if (m := INFO_ID.match(i["id"]))}, key=sort_key
    )
    evs = sorted(
        (e for i in infos for e in events.get(i["id"], [])),
        key=lambda e: _event_term(e) or "",
    )
    old_offer = existing.get("offerings") or {}
    seen = [t for t in (old_offer.get("first_seen"), old_offer.get("last_seen"), *terms) if t]
    seen.sort(key=sort_key)

    flags = [
        details.get("onlyAsPartOfProgram")
        for e in evs
        for ext in e["content"].get("extensions") or []
        if (details := ext.get("applicationDetails")) is not None
    ]
    known = [f for f in flags if f is not None]
    languages = sorted(
        {
            LANG_CODES.get(lang, lang)
            for e in evs
            for lang in e["content"].get("languageOfInstructions") or []
        }
    )
    urls = _lang_urls(evs[-1]["content"].get("url")) if evs else {}
    credits = latest.get("credits") or {}
    levels = [lvl.get("code") for lvl in latest.get("educationLevels") or []]
    kind = KINDS.get((latest.get("configuration") or {}).get("code"), "course")

    record: dict[str, Any] = {
        "code": code,
        "institution": inst,
        "kind": kind,
        "title": lang_strings(latest.get("title")),
        "credits": {
            "value": credits.get("credits"),
            "system": ((credits.get("system") or {}).get("code")),
        }
        if credits.get("credits") is not None
        else None,
        "cycle": CYCLES.get(levels[0], levels[0]) if levels else None,
        "subject_codes": [
            f"{s.get('type')}:{s.get('code')}"
            for s in latest.get("subjects") or []
            if s.get("code")
        ],
        "description": lang_strings(latest.get("description")),
        "eligibility": lang_strings(latest.get("eligibility")),
        "urls": urls or existing.get("urls"),
        "offerings": {
            "first_seen": seen[0] if seen else None,
            "last_seen": seen[-1] if seen else None,
            "only_in_program": all(known) if known else old_offer.get("only_in_program"),
            "languages": languages or old_offer.get("languages"),
        },
    }
    if kind != "course":
        record["degrees"] = [lang_strings(d) for d in latest.get("degrees") or []]
        extent = latest.get("extent") or {}
        if extent.get("length"):
            record["extent"] = {
                "length": extent.get("length"),
                "unit": (extent.get("unit") or {}).get("code"),
            }
    else:
        # Owned by `atlas syllabi`, including explicit false observations.
        for key in ("discontinued", "discontinued_observed_on", "published_syllabi", "syllabi"):
            if key in existing:
                record[key] = existing[key]
    previous_ids = set((existing.get("sources") or {}).get("susa_navet", {}).get("info_ids", []))
    record["sources"] = {
        "susa_navet": {
            "info_ids": sorted({i["id"] for i in infos} | (previous_ids if delta else set())),
            "last_edited": latest.get("lastEdited"),
        }
    }
    return record


def _event_term(event: dict[str, Any]) -> str | None:
    for ext in event["content"].get("extensions") or []:
        period = (ext.get("startPeriod") or {}).get("period") or {}
        if period.get("year") and period.get("semester"):
            return f"{period['year']}-{period['semester']}"
    return None


def _lang_urls(value: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in (value or {}).get("urls", []):
        lang = LANG_CODES.get(item.get("lang", ""), item.get("lang", ""))
        if lang and item.get("value") and lang not in out:
            out[lang] = item["value"]
    return dict(sorted(out.items(), key=lambda kv: kv[0] != "sv"))
