"""Helpers for sources built on HTTP APIs and web pages."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from ..http import PoliteClient
from ..text import html_to_markdown

_UNSET: Any = object()

# Given the last response and the params that produced it, return the params for the next
# page, or None when there are no more pages.
Paging = Callable[[dict[str, Any], dict[str, Any]], "dict[str, Any] | None"]


def spring_paging(data: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    """`?page=N&size=M` with `{"page": {"totalPages": T}}` in the response (Skolverket)."""
    page = int(params.get("page", 0)) + 1
    if page >= (data.get("page") or {}).get("totalPages", 0):
        return None
    return {**params, "page": page}


class JsonApi:
    """A JSON API under one base URL, through the shared polite client.

    The client supplies rate limiting, retries and on-disk snapshots; `max_age` (seconds)
    lets repeated runs reuse snapshots instead of refetching.
    """

    def __init__(
        self,
        client: PoliteClient,
        base_url: str,
        *,
        max_age: float | None = None,
        accept: str = "application/json",
    ):
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.max_age = max_age
        self.accept = accept

    def url(self, path: str = "") -> str:
        return f"{self.base_url}/{path.lstrip('/')}" if path else self.base_url

    def get(
        self, path: str = "", params: dict[str, Any] | None = None, *, max_age: Any = _UNSET
    ) -> Any:
        age = self.max_age if max_age is _UNSET else max_age
        return self.client.get(self.url(path), params, max_age=age, accept=self.accept).json()

    def items(
        self,
        path: str,
        key: str,
        params: dict[str, Any] | None = None,
        *,
        paging: Paging | None = spring_paging,
        first_page: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield the objects under `key` from every page of a list endpoint."""
        query: dict[str, Any] | None = {**(params or {}), **(first_page or {})}
        while query is not None:
            data = self.get(path, query)
            yield from data.get(key) or []
            query = paging(data, query) if paging else None


def page_markdown(client: PoliteClient, url: str, *, max_age: float | None = 86400) -> str:
    """Fetch an HTML page and return it as Markdown: the starting point for scraped sources."""
    return html_to_markdown(client.get(url, max_age=max_age).text)
