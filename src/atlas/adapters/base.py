"""Institution adapters: where an institution's syllabi live and how to read them."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from ..extract.document import Document
from ..http import FetchResult, PoliteClient


@dataclass(frozen=True)
class SyllabusRef:
    """One version of one course's syllabus, in one language."""

    course_code: str
    institution: str
    lang: str
    url: str
    valid_from: str | None = None  # term key, when the listing says it
    variant: int | None = None  # "version 2" of the same term
    source_id: str | None = None


@dataclass(frozen=True)
class RawSyllabus:
    ref: SyllabusRef
    fetch: FetchResult

    @property
    def sha256(self) -> str:
        return self.fetch.sha256


def observe_discontinued(course: dict[str, Any], value: bool, fetched_at: str) -> None:
    """Keep the first observation of the current status, even on repeated refreshes."""
    date = fetched_at[:10]
    previous = course.get("discontinued_observed_on", "")
    if date < previous:
        return
    if not previous or course.get("discontinued") != value:
        course["discontinued"] = value
        if date:
            course["discontinued_observed_on"] = date


class Adapter(Protocol):
    id: str
    version: str
    # Languages addressable by stable source id and term, if the adapter lists versions.
    version_languages: tuple[str, ...]
    # Pattern for this institution's course codes (used to resolve prerequisites).
    course_code_re: re.Pattern[str] | None

    def list_versions(
        self, client: PoliteClient, course: dict[str, Any], langs: tuple[str, ...]
    ) -> list[SyllabusRef]: ...

    def fetch(self, client: PoliteClient, ref: SyllabusRef) -> RawSyllabus: ...

    def to_document(self, raw: RawSyllabus) -> Document: ...
