"""Deterministic YAML storage and repository paths.

Files are written with a stable key order and only when their content changes, so a
refresh run produces a minimal, reviewable diff.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str_representer)


def dumps(data: Any) -> str:
    return yaml.dump(
        data,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        width=100,
        default_flow_style=False,
    )


def write_yaml(path: Path, data: Any) -> bool:
    """Write `data` to `path` if it differs. Returns True when the file changed."""
    text = dumps(data)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return True


def read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def prune(value: Any) -> Any:
    """Drop None/empty values recursively so records stay small and diffs stay quiet."""
    if isinstance(value, dict):
        out = {k: prune(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [prune(v) for v in value if v not in (None, "", [], {})]
    return value


def read_yaml_or(path: Path, default: Any) -> Any:
    try:
        return read_yaml(path)
    except FileNotFoundError:
        return default


# -- layout --------------------------------------------------------------------


def institution_dir(data: Path, country: str, inst: str) -> Path:
    return data / country / inst


def course_dir(data: Path, country: str, inst: str, code: str) -> Path:
    return institution_dir(data, country, inst) / "courses" / code.upper()


def program_dir(data: Path, country: str, inst: str, code: str) -> Path:
    return institution_dir(data, country, inst) / "programs" / code.upper()


def syllabus_path(course: Path, term: str | None, lang: str, variant: int | None = None) -> Path:
    stem = term or "undated"
    if variant and variant > 1:
        stem += f".v{variant}"
    return course / "syllabus" / f"{stem}.{lang}.yaml"


def national_dir(data: Path, country: str, authority: str) -> Path:
    """National curricula live apart from institutions: data/<country>/_national/<authority>."""
    return data / country / "_national" / authority


def iter_institutions(data: Path, country: str = "se") -> list[Path]:
    base = data / country
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if (p / "institution.yaml").is_file())
