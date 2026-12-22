"""A polite HTTP client: per-host rate limit, retries, and an on-disk snapshot cache.

Snapshots let the extraction pipeline re-run offline and make every extracted record
traceable to the exact bytes it came from (see `FetchResult.sha256`).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from .config import Config

RETRY_STATUS = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int
    text: str
    fetched_at: str
    from_cache: bool

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def json(self) -> Any:
        return json.loads(self.text)


class OfflineMiss(LookupError):
    """Raised in offline mode when a URL has no cached snapshot."""


class PoliteClient:
    def __init__(self, cfg: Config, *, offline: bool = False, max_retries: int = 4):
        self.cfg = cfg
        self.offline = offline
        self.max_retries = max_retries
        self.min_interval = 1.0 / cfg.requests_per_second if cfg.requests_per_second > 0 else 0
        self._last: dict[str, float] = {}
        self.requests = 0
        self._http = httpx.Client(
            event_hooks={"request": [self._before_request]},
            headers={"User-Agent": cfg.user_agent, "Accept-Language": "sv,en;q=0.8"},
            timeout=httpx.Timeout(60.0, connect=15.0),
            follow_redirects=True,
        )
        self.snapshot_dir = cfg.cache / "http"

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- public -----------------------------------------------------------------

    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        max_age: float | None = None,
        accept: str | None = None,
    ) -> FetchResult:
        """GET with caching. `max_age` seconds: reuse a snapshot younger than this.

        `None` means always revalidate (conditional request when the snapshot has an
        ETag/Last-Modified). Offline mode only ever reads snapshots.
        """
        full = full_url(url, params)
        snap_path = self._snap_path(full)
        snap = _read_snapshot(snap_path)
        if self.offline:
            if snap is None:
                raise OfflineMiss(full)
            return _result(snap, from_cache=True)
        if snap is not None and max_age is not None and _age(snap) < max_age:
            return _result(snap, from_cache=True)

        headers = {}
        if accept:
            headers["Accept"] = accept
        if snap is not None:
            if snap.get("etag"):
                headers["If-None-Match"] = snap["etag"]
            if snap.get("last_modified"):
                headers["If-Modified-Since"] = snap["last_modified"]

        resp = self._request(full, headers)
        if resp.status_code == 304 and snap is not None:
            snap["fetched_at"] = _now()
            _write_snapshot(snap_path, snap)
            return _result(snap, from_cache=True)
        resp.raise_for_status()
        snap = {
            "url": full,
            "status": resp.status_code,
            "fetched_at": _now(),
            "etag": resp.headers.get("etag"),
            "last_modified": resp.headers.get("last-modified"),
            "text": resp.text,
        }
        _write_snapshot(snap_path, snap)
        return _result(snap, from_cache=False)

    def get_json(self, url: str, params: dict[str, Any] | None = None, **kw: Any) -> Any:
        return self.get(url, params, accept="application/json", **kw).json()

    # -- internals --------------------------------------------------------------

    def _snap_path(self, full_url: str) -> Path:
        digest = hashlib.sha256(full_url.encode("utf-8")).hexdigest()
        host = urlsplit(full_url).netloc or "local"
        return self.snapshot_dir / host / digest[:2] / f"{digest}.json"

    def _before_request(self, request: httpx.Request) -> None:
        # HTTPX also calls this for redirects. Each hop counts towards the host limit.
        self._throttle(request.url.host)
        self.requests += 1

    def _throttle(self, host: str) -> None:
        wait = self._last.get(host, 0) + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()

    def _request(self, url: str, headers: dict[str, str]) -> httpx.Response:
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._http.get(url, headers=headers)
            except httpx.TransportError:
                if attempt == self.max_retries:
                    raise
            else:
                if resp.status_code not in RETRY_STATUS or attempt == self.max_retries:
                    return resp
                retry_after = resp.headers.get("retry-after")
                if retry_after and retry_after.isdigit():
                    delay = max(delay, float(retry_after))
            time.sleep(delay)
            delay *= 2
        raise RuntimeError("unreachable")


def full_url(url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return url
    items: list[tuple[str, str]] = []
    for key in sorted(params):
        value = params[key]
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            items.extend((key, str(v)) for v in value)
        else:
            items.append((key, str(value)))
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{urlencode(items)}" if items else url


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _age(snap: dict[str, Any]) -> float:
    fetched = datetime.fromisoformat(snap["fetched_at"])
    return (datetime.now(UTC) - fetched).total_seconds()


def _read_snapshot(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _write_snapshot(path: Path, snap: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _result(snap: dict[str, Any], *, from_cache: bool) -> FetchResult:
    return FetchResult(
        url=snap["url"],
        status=snap.get("status", 200),
        text=snap["text"],
        fetched_at=snap["fetched_at"],
        from_cache=from_cache,
    )
