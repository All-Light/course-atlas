"""Repository configuration (atlas.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class TierConfig:
    name: str
    backend: str  # "openai-compatible" | "anthropic"
    model: str
    base_url: str | None = None
    effort: str | None = None
    api_key_env: str | None = None
    timeout: float = 120.0


@dataclass(frozen=True)
class RouterConfig:
    accept: float = 0.85
    provisional: float = 0.6


@dataclass(frozen=True)
class Config:
    root: Path
    user_agent: str = "course-atlas/0.1 (open course data project)"
    requests_per_second: float = 1.0
    cache_dir: Path = Path(".cache")
    router: RouterConfig = field(default_factory=RouterConfig)
    llm_enabled: bool = False
    tiers: tuple[TierConfig, ...] = ()

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def cache(self) -> Path:
        return self.cache_dir if self.cache_dir.is_absolute() else self.root / self.cache_dir


def find_root(start: Path | None = None) -> Path:
    """Walk up from `start` to the directory holding atlas.toml."""
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "atlas.toml").is_file():
            return candidate
    raise FileNotFoundError("atlas.toml not found; run inside a course-atlas checkout")


def load_config(root: Path | None = None) -> Config:
    root = root or find_root()
    raw = tomllib.loads((root / "atlas.toml").read_text(encoding="utf-8"))
    http = raw.get("http", {})
    router = raw.get("router", {})
    llm = raw.get("llm", {})
    tiers = tuple(
        TierConfig(
            name=t["name"],
            backend=t["backend"],
            model=t["model"],
            base_url=t.get("base_url"),
            effort=t.get("effort"),
            api_key_env=t.get("api_key_env"),
            timeout=float(t.get("timeout", 120.0)),
        )
        for t in llm.get("tiers", [])
    )
    return Config(
        root=root,
        user_agent=http.get("user_agent", Config.user_agent),
        requests_per_second=float(http.get("requests_per_second", 1.0)),
        cache_dir=Path(http.get("cache_dir", ".cache")),
        router=RouterConfig(
            accept=float(router.get("accept", 0.85)),
            provisional=float(router.get("provisional", 0.6)),
        ),
        llm_enabled=bool(llm.get("enabled", False)),
        tiers=tiers,
    )
