"""LLM tiers. Every call is schema-constrained, cached by input hash, and its output is
checked by the same validators as the rules, so a model can only *select* source text.

Backends:
- openai-compatible: a local small model (Ollama, llama.cpp server, vLLM, LM Studio)
  through the OpenAI-style /chat/completions endpoint with a JSON-schema response format.
- anthropic: Claude through the official SDK, for the few fields the small model and
  the rules could not settle.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Protocol

import httpx

from ..config import Config, TierConfig


class LLMError(RuntimeError):
    pass


class Backend(Protocol):
    label: str

    def complete_json(self, *, task: str, system: str, user: str, schema: dict) -> dict: ...


class OpenAICompatibleBackend:
    def __init__(self, tier: TierConfig):
        if not tier.base_url:
            raise LLMError(f"tier {tier.name}: base_url is required")
        self.label = f"{tier.name}:{tier.model}"
        self.model = tier.model
        self.url = tier.base_url.rstrip("/") + "/chat/completions"
        headers = {}
        if tier.api_key_env and (key := os.environ.get(tier.api_key_env)):
            headers["Authorization"] = f"Bearer {key}"
        self._http = httpx.Client(timeout=tier.timeout, headers=headers)

    def complete_json(self, *, task: str, system: str, user: str, schema: dict) -> dict:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": task, "strict": True, "schema": schema},
            },
        }
        try:
            resp = self._http.post(self.url, json=body)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return json.loads(content)
        except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
            raise LLMError(f"{self.label}: {exc}") from exc


class AnthropicBackend:
    def __init__(self, tier: TierConfig):
        try:
            import anthropic
        except ImportError as exc:
            raise LLMError("the anthropic tier needs: uv sync --extra claude") from exc
        self._anthropic = anthropic
        self.label = f"{tier.name}:{tier.model}"
        self.model = tier.model
        self.effort = tier.effort or "medium"
        # Credentials: ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        self.client = anthropic.Anthropic(timeout=tier.timeout)

    def complete_json(self, *, task: str, system: str, user: str, schema: dict) -> dict:
        a = self._anthropic
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                # If the model declines, the API re-runs the request on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except a.RateLimitError as exc:
            raise LLMError(f"{self.label}: still rate limited after retries") from exc
        except a.APIStatusError as exc:
            raise LLMError(f"{self.label}: API error {exc.status_code}: {exc.message}") from exc
        except a.APIConnectionError as exc:
            raise LLMError(f"{self.label}: network error") from exc
        if resp.stop_reason == "refusal":
            raise LLMError(f"{self.label}: declined")
        if resp.stop_reason == "max_tokens":
            raise LLMError(f"{self.label}: output truncated")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise LLMError(f"{self.label}: no text in response")
        return json.loads(text)


class CachedBackend:
    """Same input, same model, same prompt version -> same answer, without a new call."""

    def __init__(self, inner: Backend, cache_dir: Path):
        self.inner = inner
        self.label = inner.label
        self.dir = cache_dir / "llm"

    def complete_json(
        self, *, task: str, system: str, user: str, schema: dict, version: str = "1"
    ) -> dict:
        key = hashlib.sha256(
            json.dumps(
                [self.label, task, version, system, user, schema],
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        path = self.dir / key[:2] / f"{key}.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        out = self.inner.complete_json(task=task, system=system, user=user, schema=schema)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out


def tiers_from_config(cfg: Config) -> list[CachedBackend]:
    if not cfg.llm_enabled:
        return []
    out: list[CachedBackend] = []
    for tier in cfg.tiers:
        backend: Any
        if tier.backend == "openai-compatible":
            backend = OpenAICompatibleBackend(tier)
        elif tier.backend == "anthropic":
            backend = AnthropicBackend(tier)
        else:
            raise LLMError(f"unknown backend {tier.backend!r} in tier {tier.name}")
        out.append(CachedBackend(backend, cfg.cache))
    return out
