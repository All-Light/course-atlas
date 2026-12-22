"""Fallback adapter for institutions without a dedicated one.

Fetches the official page Susa-navet links to and segments it by headings. It knows
nothing about the site, so it only reads the current version and the router trusts its
output less; a dedicated adapter replaces it once someone writes one.
"""

from __future__ import annotations

import re
from typing import Any

from ..extract.document import Document
from ..extract.sections import segment_markdown
from ..http import PoliteClient
from ..text import html_to_markdown
from .base import RawSyllabus, SyllabusRef

_MAIN = re.compile(r"<main\b.*?</main>|<article\b.*?</article>", re.S | re.I)
_TITLE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)


class GenericHtmlAdapter:
    id = "generic-html"
    version = "1"
    version_languages = ()
    course_code_re = None

    def list_versions(
        self, client: PoliteClient, course: dict[str, Any], langs: tuple[str, ...]
    ) -> list[SyllabusRef]:
        urls = course.get("urls") or {}
        refs = []
        for lang in langs:
            if url := urls.get(lang):
                refs.append(SyllabusRef(course["code"], course["institution"], lang, url))
        return refs

    def fetch(self, client: PoliteClient, ref: SyllabusRef) -> RawSyllabus:
        return RawSyllabus(ref, client.get(ref.url, max_age=7 * 86400))

    def to_document(self, raw: RawSyllabus) -> Document:
        page = raw.fetch.text
        main = _MAIN.search(page)
        markdown = html_to_markdown(main.group(0) if main else page)
        doc = segment_markdown(markdown, raw.ref.lang)
        if m := _TITLE.search(page):
            doc.title = html_to_markdown(m.group(1)) or None
        doc.code = raw.ref.course_code
        return doc
