"""OpenRouter: one key, most models. Any model id OpenRouter lists works,
e.g. openrouter:google/gemini-3.1-flash-lite or openrouter:qwen/qwen2.5-vl-72b-instruct."""

from __future__ import annotations

from typing import AsyncIterator, Sequence

from .base import Frame, Message, ProviderError
from .openai_compatible import OpenAICompatibleProvider


class OpenRouterProvider(OpenAICompatibleProvider):
    vendor = "openrouter"
    # Set once the model has refused a request with reasoning switched off.
    _needs_reasoning = False

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError("no OpenRouter API key (set OPENROUTER_API_KEY)")
        h = super().headers()
        h["x-title"] = "Freefall"
        return h

    def payload(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict:
        p = super().payload(messages, images, max_tokens)
        # Keep latency low: no reasoning tokens unless the model requires them.
        p["reasoning"] = {"effort": "low"} if self._needs_reasoning else {"enabled": False}
        p["usage"] = {"include": True}
        return p

    async def stream(self, *args, **kwargs) -> AsyncIterator[str]:
        # Some models answer HTTP 400 "Reasoning is mandatory for this endpoint
        # and cannot be disabled". The refusal comes before any text, so the
        # request is sent once more with the lowest effort, and this provider
        # keeps asking that way.
        try:
            async for text in super().stream(*args, **kwargs):
                yield text
        except ProviderError as exc:
            if self._needs_reasoning or "reasoning is mandatory" not in str(exc).lower():
                raise
            self._needs_reasoning = True
            async for text in super().stream(*args, **kwargs):
                yield text


async def list_models(base_url: str = "https://openrouter.ai/api/v1") -> list[dict]:
    """Public model list (no key needed)."""
    from ._http import client

    resp = await client(base_url).get(f"{base_url}/models")
    resp.raise_for_status()
    return resp.json().get("data", [])


def create(model: str, config) -> OpenRouterProvider:
    return OpenRouterProvider(model, config.api_key("openrouter"), config.base_url("openrouter"))
