"""Source registry.

Built-in sources live in subpackages named after their publisher (`skolverket/`, one
module per API). Sources in other installed packages register through the
`atlas.sources` entry-point group, so a new source needs no change here:

    [project.entry-points."atlas.sources"]
    my-source = "my_package.my_module"   # importing the module runs @register
"""

from __future__ import annotations

import importlib
from importlib.metadata import entry_points
from typing import Any

from ..config import Config
from ..http import PoliteClient
from .base import Option, Output, Source, SourceError, SyncContext, SyncReport

BUILTIN = (
    "atlas.sources.skolverket.susa_navet",
    "atlas.sources.skolverket.syllabus",
)

SOURCES: dict[str, type[Source]] = {}
ALIASES: dict[str, str] = {}
_loaded = False


def register(cls: type[Source]) -> type[Source]:
    """Class decorator: make a source available as `atlas sync <id>`."""
    for name in (cls.id, *cls.aliases):
        owner = ALIASES.get(name) or (name if name in SOURCES else None)
        if owner and owner != cls.id:
            raise SourceError(f"source name {name!r} is taken by {owner!r}")
    SOURCES[cls.id] = cls
    for alias in cls.aliases:
        ALIASES[alias] = cls.id
    return cls


def load_sources() -> None:
    """Import built-in and installed sources once."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    for module in BUILTIN:
        importlib.import_module(module)
    for ep in entry_points(group="atlas.sources"):
        ep.load()


def all_sources() -> list[type[Source]]:
    load_sources()
    return [SOURCES[k] for k in sorted(SOURCES)]


def get_source(name: str) -> Source:
    load_sources()
    key = ALIASES.get(name, name)
    if key not in SOURCES:
        raise SourceError(f"no source named {name!r}; known: {', '.join(sorted(SOURCES))}")
    return SOURCES[key]()


def run(
    cfg: Config,
    name: str,
    *,
    offline: bool = False,
    client: PoliteClient | None = None,
    **options: Any,
) -> SyncReport:
    """Run one source with the given options (defaults for the rest)."""
    source = get_source(name)
    own = client is None
    client = client or PoliteClient(cfg, offline=offline)
    try:
        ctx = SyncContext(cfg, client, source.id)
        source.sync(ctx, source.resolve(options))
        return ctx.report
    finally:
        if own:
            client.close()


__all__ = [
    "ALIASES",
    "SOURCES",
    "Option",
    "Output",
    "Source",
    "SourceError",
    "SyncContext",
    "SyncReport",
    "all_sources",
    "get_source",
    "load_sources",
    "register",
    "run",
]
