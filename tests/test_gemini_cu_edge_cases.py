"""Edge-case tests for GeminiComputerUseProvider actions and SSE parsing."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from unittest.mock import patch

import httpx
import pytest

from freefall.commands import Command, parse_line
from freefall.providers import _http
from freefall.providers.base import Frame, Message, ProviderError
from freefall.providers.gemini_computer_use import GeminiComputerUseProvider, action_to_lines

FRAME = Frame(jpeg=b"\xff\xd8\xff\xd9", width=1280, height=800, t=1.0, seq=1)


@contextmanager
def _mock_http(events: list[dict]):
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for ev in events:
                yield f"data: {json.dumps(ev)}\n\n".encode("utf-8")

    orig = dict(_http._clients)
    _http._clients.clear()
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _req: httpx.Response(200, stream=Stream())))
    with patch.object(_http, "client", return_value=client):
        try:
            yield
        finally:
            asyncio.run(client.aclose())
            _http._clients.clear()
            _http._clients.update(orig)


def test_plus_key_and_plus_combos_round_trip_through_parser():
    for action, args, expected_keys in (
        ("key_combination", {"keys": "Control++"}, ["control", "+"]),
        ("key_combination", {"keys": "Meta+Shift++"}, ["cmd", "shift", "+"]),
        ("hotkey", {"keys": ["Meta", "+"]}, ["cmd", "+"]),
        ("press_key", {"key": "+"}, ["+"]),
    ):
        lines = action_to_lines(action, args, width=1280, height=800)
        assert len(lines) == 1, (action, args, lines)
        parsed = parse_line(lines[0], width=1280, height=800)
        assert isinstance(parsed, Command), (lines[0], parsed)
        assert parsed.verb == "press"
        assert parsed.args["keys"] == expected_keys


def test_type_with_partial_coordinates_does_not_type_blindly():
    for args in ({"x": 500, "text": "hello"}, {"y": 250, "text": "hello"}):
        lines = action_to_lines("type_text_at", args, width=1280, height=800)
        assert len(lines) == 1
        assert lines[0].startswith('say "Unsupported Gemini action type_text_at')
        assert isinstance(parse_line(lines[0], width=1280, height=800), Command)


def test_stream_tolerates_null_error_and_null_candidate_content():
    events = [
        {"error": None, "candidates": [{"finishReason": "OTHER", "content": None}]},
        {"candidates": [{"content": {"parts": [{"functionCall": {"name": "click", "args": {"x": 500, "y": 500}}}]}}]},
    ]

    async def _run():
        p = GeminiComputerUseProvider(api_key="test-key")
        return [c async for c in p.stream([Message("user", "click")], images=[FRAME])]

    with _mock_http(events):
        chunks = asyncio.run(_run())
    assert "".join(chunks).strip() == "click 640 400"


def test_stream_handles_string_error_as_provider_error():
    async def _run():
        p = GeminiComputerUseProvider(api_key="test-key")
        async for _ in p.stream([Message("user", "click")], images=[FRAME]):
            pass

    with _mock_http([{"error": "overloaded"}]):
        with pytest.raises(ProviderError, match="overloaded"):
            asyncio.run(_run())


def test_stream_raises_provider_error_on_blocked_prompt():
    async def _run():
        p = GeminiComputerUseProvider(api_key="test-key")
        async for _ in p.stream([Message("user", "click")], images=[FRAME]):
            pass

    with _mock_http([{"promptFeedback": {"blockReason": "SAFETY"}}]):
        with pytest.raises(ProviderError, match="SAFETY"):
            asyncio.run(_run())
