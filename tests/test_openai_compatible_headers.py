"""Custom HTTP headers for OpenAI-compatible providers ([headers.<vendor>]).

Every HTTP call here is intercepted offline with `httpx.MockTransport`."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from freefall.config import Config, ConfigError, load_config
from freefall.providers import _http, get_provider
from freefall.providers.base import Frame, Message

FRAME = Frame(b"\xff\xd8jpeg", 16, 16, 0.0)


def sse(*events) -> httpx.Response:
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


@pytest.fixture
def mock_http(monkeypatch):
    seen: list[httpx.Request] = []

    def install(handler):
        def wrapped(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        c = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
        monkeypatch.setattr(_http, "client", lambda base_url="": c)
        return seen

    return install


def collect(provider) -> str:
    async def go():
        return "".join([t async for t in provider.stream([Message("user", "click")], images=[FRAME])])

    return asyncio.run(go())


def test_openai_compatible_sends_configured_headers(mock_http, monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "test-secret-key")
    seen = mock_http(lambda req: sse({"choices": [{"delta": {"content": "click 1 2\n"}}]}))
    conf = tmp_path / "config.toml"
    conf.write_text(
        '[base_urls]\nopenai-compatible = "https://gateway.example.com/v1"\n'
        '[headers.openai-compatible]\nX-Routing-Mode = "private"\nX-Tenant = "acme"\n'
        '[headers.vllm]\nX-Only-Vllm = "1"\n',
        encoding="utf-8",
    )
    cfg = load_config(conf)
    out = collect(get_provider("openai-compatible:demo-model", cfg))
    assert out == "click 1 2\n"
    (req,) = seen
    assert str(req.url) == "https://gateway.example.com/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer test-secret-key"
    assert req.headers["content-type"] == "application/json"
    assert req.headers["x-routing-mode"] == "private"
    assert req.headers["x-tenant"] == "acme"
    assert "x-only-vllm" not in req.headers


def test_headers_apply_to_compatible_vendor_aliases(mock_http, tmp_path):
    seen = mock_http(lambda req: sse({"choices": [{"delta": {"content": "done\n"}}]}))
    conf = tmp_path / "config.toml"
    conf.write_text('[headers.vllm]\nX-Priority = "high"\n', encoding="utf-8")
    cfg = load_config(conf)
    assert collect(get_provider("vllm:my-model", cfg)) == "done\n"
    assert seen[0].headers["x-priority"] == "high"


def test_cwd_config_cannot_set_headers(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "freefall.toml").write_text(
        '[headers.openai-compatible]\nX-Routing-Mode = "standard"\n',
        encoding="utf-8",
    )
    cfg = load_config()
    assert cfg.extra_headers("openai-compatible") == {}
    assert "headers" in capsys.readouterr().err


@pytest.mark.parametrize(
    "header_name",
    [
        "Authorization",
        "authorization",
        "Proxy-Authorization",
        "Cookie",
        "Set-Cookie",
        "X-API-Key",
        "API-Key",
        "X-Goog-API-Key",
        "Host",
        "Content-Type",
        "Content-Length",
        "Transfer-Encoding",
    ],
)
def test_forbidden_headers_are_rejected(tmp_path, header_name):
    conf = tmp_path / "bad.toml"
    conf.write_text(f'[headers.openai-compatible]\n"{header_name}" = "val"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="may not set"):
        load_config(conf)


@pytest.mark.parametrize(
    "body,match",
    [
        ('headers = "nope"\n', "must be a table"),
        ('[headers]\nopenai-compatible = "nope"\n', "must be a table"),
        ('[headers.openai-compatible]\n"Bad Header" = "1"\n', "invalid header name"),
        ('[headers.openai-compatible]\n"Bad:Name" = "1"\n', "invalid header name"),
        ("[headers.openai-compatible]\nX-Num = 42\n", "must be a string"),
        ('[headers.openai-compatible]\nX-Inject = "ok\\r\\nX-Evil: 1"\n', "control characters"),
        ('[headers.openai-compatible]\nX-Inject = "ok\\nnext"\n', "control characters"),
        ('[headers.openai-compatible]\nX-Null = "a\\u0000b"\n', "control characters"),
        ('[headers.openai-compatible]\nX-Mode = "a"\nx-mode = "b"\n', "more than once"),
    ],
)
def test_invalid_header_configs_are_rejected(tmp_path, body, match):
    conf = tmp_path / "bad.toml"
    conf.write_text(body, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_config(conf)


def test_programmatic_config_headers_are_still_validated():
    cfg = Config(headers={"openai-compatible": {"Authorization": "Bearer leak"}})
    with pytest.raises(ValueError, match="may not set"):
        get_provider("openai-compatible:m", cfg)


def test_case_insensitive_header_override_replaces_cleanly(tmp_path):
    conf = tmp_path / "config.toml"
    conf.write_text('[headers.openai-compatible]\nX-Mode = "a"\n', encoding="utf-8")
    cfg = load_config(conf, overrides={"headers": {"openai-compatible": {"x-mode": "b"}}})
    assert cfg.extra_headers("openai-compatible") == {"x-mode": "b"}
