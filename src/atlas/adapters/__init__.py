"""Adapter registry. Add an institution: write `adapters/<id>.py`, register it here, and
set `adapter: <id>` in data/se/<id>/institution.yaml (see docs/adding-an-institution.md)."""

from __future__ import annotations

from .base import Adapter, RawSyllabus, SyllabusRef
from .generic_html import GenericHtmlAdapter
from .uu import UUAdapter

ADAPTERS: dict[str, type] = {
    "uu": UUAdapter,
    "generic-html": GenericHtmlAdapter,
}


# Institutions with a dedicated adapter; every other institution starts on generic-html.
INSTITUTION_ADAPTERS = {"uu": "uu"}


def default_adapter(institution: str) -> str:
    return INSTITUTION_ADAPTERS.get(institution, "generic-html")


def get_adapter(adapter_id: str) -> Adapter:
    try:
        return ADAPTERS[adapter_id]()
    except KeyError as exc:
        raise SystemExit(f"no adapter named {adapter_id!r}; known: {', '.join(ADAPTERS)}") from exc


__all__ = [
    "ADAPTERS",
    "INSTITUTION_ADAPTERS",
    "Adapter",
    "RawSyllabus",
    "SyllabusRef",
    "default_adapter",
    "get_adapter",
]
