"""Skolverket (the Swedish National Agency for Education) and its open APIs.

Every API lives under https://api.skolverket.se and is published under Skolverkets
källicens (CC0). Each API is one module here, subclassing `SkolverketSource`:

- `susa_navet.py`: Susa-navet, the national catalogue of education offerings;
- `syllabus.py`: the Syllabus API, national school syllabi.

Planned Educations or the School Unit Register would be added the same way: a module
with a `@register`ed subclass, and an entry in `atlas.sources.BUILTIN`.
"""

from __future__ import annotations

from ..api import JsonApi
from ..base import Source, SyncContext

API_ROOT = "https://api.skolverket.se"


class SkolverketSource(Source):
    """Shared metadata and client setup for Skolverket APIs. Not registered itself."""

    publisher = "Skolverket"
    license = "CC0-1.0"
    api_path: str  # path under API_ROOT, e.g. "syllabus/v1"
    max_age: float | None = 12 * 3600  # reuse snapshots within a working session

    @property
    def base_url(self) -> str:
        return f"{API_ROOT}/{self.api_path}"

    def api(self, ctx: SyncContext) -> JsonApi:
        return JsonApi(ctx.client, self.base_url, max_age=self.max_age)
