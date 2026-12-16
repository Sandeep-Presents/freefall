import asyncio
import json

import httpx
import pytest

from freefall.providers import _http
from freefall.providers.base import Message, ProviderError
from freefall.providers.openrouter import OpenRouterProvider

OK = 'data: {"choices": [{"delta": {"content": "done"}}]}\n\ndata: [DONE]\n\n'
MANDATORY = {"error": {"message": "Reasoning is mandatory for this endpoint and cannot be disabled.", "code": 400}}


def run(monkeypatch, handler, calls: int = 1):
    seen: list[dict] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["reasoning"])
        return handler(len(seen))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as client:
            monkeypatch.setattr(_http, "client", lambda base_url: client)
            provider = OpenRouterProvider("test/model", "test-key", "https://example.invalid")
            out = []
            for _ in range(calls):
                out.append([s async for s in provider.stream([Message("user", "hello")])])
            return out

    return asyncio.run(go()), seen


def test_reasoning_stays_off_for_a_model_that_allows_it(monkeypatch):
    out, seen = run(monkeypatch, lambda n: httpx.Response(200, text=OK))
    assert out == [["done"]]
    assert seen == [{"enabled": False}]


def test_a_model_that_requires_reasoning_is_asked_again_with_low_effort(monkeypatch):
    def handler(n: int) -> httpx.Response:
        return httpx.Response(400, json=MANDATORY) if n == 1 else httpx.Response(200, text=OK)

    out, seen = run(monkeypatch, handler, calls=2)
    assert out == [["done"], ["done"]]
    # One refused request, its retry, then the next call goes straight to low effort.
    assert seen == [{"enabled": False}, {"effort": "low"}, {"effort": "low"}]


def test_another_error_is_not_retried(monkeypatch):
    with pytest.raises(ProviderError, match="HTTP 400"):
        run(monkeypatch, lambda n: httpx.Response(400, json={"error": {"message": "bad request"}}))


def test_a_second_refusal_is_reported(monkeypatch):
    with pytest.raises(ProviderError, match="(?i)reasoning is mandatory"):
        run(monkeypatch, lambda n: httpx.Response(400, json=MANDATORY))
