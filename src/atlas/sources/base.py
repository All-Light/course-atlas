"""What a data source is, and what every source gets for free.

A source fetches records from one upstream (an API, a set of web pages, a file dump)
and writes them as YAML under data/. It declares:

- `options`: its command-line options (`atlas sync <id> --help`);
- `outputs`: the files it writes and the JSON Schema each must satisfy, which is how
  `atlas validate` and `atlas build` find them;
- `sync(ctx, opts)`: the work, using `ctx.client` (rate-limited, retrying, cached HTTP)
  and `ctx.write` (stable YAML, only written when changed, counted in the report).

See docs/adding-a-source.md.
"""

from __future__ import annotations

import argparse
import re
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from ..config import Config
from ..http import PoliteClient
from ..store import prune, read_yaml_or, write_yaml


class SourceError(RuntimeError):
    """A problem the user can fix (bad option, unknown id); printed without a traceback."""


@dataclass(frozen=True)
class Option:
    """One command-line option of a source."""

    flags: tuple[str, ...]
    help: str
    repeat: bool = False  # may be given several times; the value is a list
    switch: bool = False  # on/off flag
    default: Any = None

    @property
    def dest(self) -> str:
        long = next((f for f in self.flags if f.startswith("--")), self.flags[0])
        return long.lstrip("-").replace("-", "_")

    def add_to(self, parser: argparse.ArgumentParser) -> None:
        kwargs: dict[str, Any] = {"dest": self.dest, "help": self.help}
        if self.switch:
            kwargs["action"] = "store_true"
        elif self.repeat:
            kwargs["action"] = "append"
        parser.add_argument(*self.flags, **kwargs)


@dataclass(frozen=True)
class Output:
    """A kind of file a source writes.

    `pattern` is a path under data/ in which `*` matches one path segment. Each matching
    file is validated against `schema` (a file in schema/), and its `id_field` must equal
    the file stem or its parent directory name (`id_from`). `index` names the snapshot
    table group the records go into (see build.py); None keeps them out of the snapshot.
    """

    pattern: str
    schema: str
    kind: str
    id_field: str | None = "code"
    id_from: str = "stem"  # "stem" | "parent"
    index: str | None = None

    def matches(self, rel: str) -> bool:
        return bool(_glob_re(self.pattern).fullmatch(rel))


def _glob_re(pattern: str) -> re.Pattern[str]:
    parts = (
        ".*" if p == "**" else re.escape(p).replace(r"\*", "[^/]*") for p in pattern.split("/")
    )
    return re.compile("/".join(parts))


@dataclass
class SyncReport:
    source: str
    written: Counter[str] = field(default_factory=Counter)
    unchanged: int = 0
    failed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed

    def summary(self) -> str:
        changed = ", ".join(f"{n} {kind}" for kind, n in sorted(self.written.items())) or "nothing"
        out = f"{self.source}: changed {changed}; {self.unchanged} unchanged"
        if self.failed:
            out += f"; {len(self.failed)} failed"
        return out


class SyncContext:
    """What a running source may touch: config, the HTTP client and the data directory."""

    def __init__(self, cfg: Config, client: PoliteClient, source_id: str):
        self.cfg = cfg
        self.client = client
        self.report = SyncReport(source_id)

    @property
    def data_dir(self) -> Path:
        return self.cfg.data_dir

    def existing(self, path: Path) -> dict[str, Any]:
        """The record currently on disk at `path`, or {} (to merge fields a source does not own)."""
        return read_yaml_or(path, {}) or {}

    def write(
        self, kind: str, path: Path, record: dict[str, Any], *, keep_empty: tuple[str, ...] = ()
    ) -> bool:
        """Prune empty values except fields where empty and unknown differ."""
        cleaned = prune(record)
        for key in keep_empty:
            if key in record and key not in cleaned:
                cleaned[key] = record[key]
        changed = write_yaml(path, cleaned)
        if changed:
            self.report.written[kind] += 1
        else:
            self.report.unchanged += 1
        return changed

    def failed(self, item: str, exc: BaseException | None = None) -> None:
        """Record one item that could not be synced; the sync carries on."""
        self.report.failed.append(f"{item}: {exc}" if exc else item)

    def note(self, message: str) -> None:
        self.report.notes.append(message)


class Source(ABC):
    """Subclass, fill in the class attributes, implement `sync`, decorate with @register."""

    id: ClassVar[str]  # command name: `atlas sync <id>`
    aliases: ClassVar[tuple[str, ...]] = ()
    title: ClassVar[str]
    publisher: ClassVar[str]
    license: ClassVar[str]  # SPDX id where there is one
    homepage: ClassVar[str]
    description: ClassVar[str] = ""
    options: ClassVar[tuple[Option, ...]] = ()
    outputs: ClassVar[tuple[Output, ...]] = ()

    def provenance(self, **extra: Any) -> dict[str, Any]:
        """The `source` block stored in each record this source writes."""
        return {
            "name": self.title,
            "publisher": self.publisher,
            "license": self.license,
            **extra,
        }

    def resolve(self, given: dict[str, Any]) -> dict[str, Any]:
        """Option values with defaults filled in for those not given."""
        unknown = set(given) - {opt.dest for opt in self.options}
        if unknown:
            raise SourceError(f"{self.id}: unknown option(s) {', '.join(sorted(unknown))}")
        out = {}
        for opt in self.options:
            value = given.get(opt.dest)
            if value is None:
                value = opt.default
            out[opt.dest] = bool(value) if opt.switch else value
        return out

    @abstractmethod
    def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None: ...
