"""OrcaRouter provider, catalog parsing and offline verified-seed fallback.

Every network peer is an httpx.MockTransport; no real request leaves the test.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from freefall import catalog
from freefall.cli import main
from freefall.config import Config
from freefall.providers import _http, get_provider
from freefall.providers.base import Message, ProviderError
from freefall.server.dispatch import MissingKey

ORCA_KEY = "sk-orca-" + "x" * 24  # synthetic, built at runtime
KEY_ENVS = ("ORCAROUTER_API_KEY", "ORCA_API_KEY", "ORCA_KEY")
BASE_ENVS = ("FREEFALL_ORCAROUTER_BASE_URL", "ORCA_API_BASE_URL", "ORCA_BASE_URL")


def clear_env(monkeypatch):
    for name in (*KEY_ENVS, *BASE_ENVS):
        monkeypatch.delenv(name, raising=False)


def sse(events) -> httpx.Response:
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


@pytest.fixture
def mock(monkeypatch):
    seen: list[httpx.Request] = []

    def install(handler):
        def wrapped(request):
            seen.append(request)
            return handler(request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
        monkeypatch.setattr(_http, "client", lambda base_url="": client)
        return seen

    return install


def collect(provider, messages=None, images=()):
    async def go():
        return [c async for c in provider.stream(messages or [Message("user", "click Apply")], images=images)]

    return asyncio.run(go())


def test_orcarouter_streams_through_relay_with_bearer_key(mock, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv("ORCAROUTER_API_KEY", ORCA_KEY)
    seen = mock(
        lambda r: sse(
            [
                {"choices": [{"delta": {"content": "click 1 "}}]},
                {"choices": [{"delta": {"content": "2\n"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
            ]
        )
    )
    p = get_provider("orcarouter:openai/gpt-5.5", Config())
    assert p.name == "orcarouter:openai/gpt-5.5"
    assert collect(p, images=()) == ["click 1 ", "2\n"]
    req = seen[0]
    assert str(req.url) == "https://api.orcarouter.ai/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {ORCA_KEY}"
    body = json.loads(req.content)
    assert body["model"] == "openai/gpt-5.5" and body["stream"] is True
    assert (p.timing.input_tokens, p.timing.output_tokens) == (7, 2)


@pytest.mark.parametrize("env", KEY_ENVS)
def test_orcarouter_key_env_aliases(env, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv(env, ORCA_KEY)
    cfg = Config()
    assert cfg.api_key("orcarouter") == ORCA_KEY and cfg.api_key_source("orcarouter") == env


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ("FREEFALL_ORCAROUTER_BASE_URL", "https://custom.example/v1"),
        ("ORCA_API_BASE_URL", "https://api.example/v1"),
        ("ORCA_BASE_URL", "https://shared.example/v1"),
    ],
)
def test_orcarouter_base_url_overrides(env, expected, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv(env, expected)
    assert Config().base_url("orcarouter") == expected


def test_orcarouter_base_url_precedence(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv("ORCA_BASE_URL", "https://shared.example/v1")
    monkeypatch.setenv("ORCA_API_BASE_URL", "https://api.example/v1")
    assert Config().base_url("orcarouter") == "https://api.example/v1"
    monkeypatch.setenv("FREEFALL_ORCAROUTER_BASE_URL", "https://freefall.example/v1")
    assert Config().base_url("orcarouter") == "https://freefall.example/v1"


def test_orcarouter_needs_a_named_model_and_a_key(monkeypatch):
    clear_env(monkeypatch)
    with pytest.raises(ValueError, match="needs a model"):
        get_provider("orcarouter:", Config())
    p = get_provider("orcarouter:openai/gpt-5.5", Config())
    assert p.base_url == "https://api.orcarouter.ai/v1"
    with pytest.raises(ProviderError, match="ORCAROUTER_API_KEY"):
        collect(p)


def test_orcarouter_errors_never_carry_the_key(mock, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv("ORCAROUTER_API_KEY", ORCA_KEY)
    echo = {"error": {"message": f"invalid key {ORCA_KEY} (Authorization: Bearer {ORCA_KEY})", "type": "auth"}}
    mock(lambda r: httpx.Response(401, json=echo))
    p = get_provider("orcarouter:openai/gpt-5.5", Config())
    with pytest.raises(ProviderError) as exc:
        collect(p)
    assert ORCA_KEY not in str(exc.value) and "401" in str(exc.value)
    mock(lambda r: sse([{"error": echo["error"]}]))
    with pytest.raises(ProviderError) as exc:
        collect(p)
    assert ORCA_KEY not in str(exc.value)


def test_orcarouter_missing_key_names_provider():
    err = MissingKey("orcarouter", "ORCAROUTER_API_KEY")
    assert str(err).startswith("No key for OrcaRouter.") and "ORCAROUTER_API_KEY" in str(err)


def test_orcarouter_key_shape_is_redacted():
    from freefall.redact import redact

    assert redact(f"bad key {ORCA_KEY} here") == "bad key [redacted] here"


ORCA_BODY = {
    "object": "list",
    "data": [
        {
            "id": "openai/gpt-5.5",
            "name": "GPT-5.5",
            "context_length": 400000,
            "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            "supported_parameters": ["tools", "max_tokens"],
        },
        {
            "id": "text/only",
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "supported_parameters": ["tools"],
        },
        {
            "id": "vision/no-tools",
            "architecture": {"input_modalities": ["image", "text"], "output_modalities": ["text"]},
            "supported_parameters": [],
        },
        {
            "id": "image/maker",
            "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["image"]},
            "supported_parameters": ["tools"],
        },
        {
            "id": "capability/flags",
            "modalities": {"input": ["text", "image"], "output": ["text"]},
            "capabilities": {"tools": True},
            "context_window": 128000,
            "tags": ["vision"],
        },
    ],
}


def test_orcarouter_catalog_filters_and_marks_tested(monkeypatch, tmp_path):
    clear_env(monkeypatch)
    monkeypatch.setenv("ORCAROUTER_API_KEY", ORCA_KEY)
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=ORCA_BODY)

    cfg = Config(data_dir=str(tmp_path))
    tested = tmp_path / "tested.json"
    tested.write_text(json.dumps({"models": {"orcarouter": ["openai/gpt-5.5"]}}))
    cat = catalog.load("orcarouter", cfg, transport=httpx.MockTransport(handler), tested_path=tested)
    assert cat.source == "network"
    assert [m.id for m in cat.models] == [
        "capability/flags",
        "openai/gpt-5.5",
        "text/only",
        "vision/no-tools",
    ]
    m = next(m for m in cat.models if m.id == "openai/gpt-5.5")
    assert m.vision and m.tools and m.context == 400000 and m.tested
    assert [m.id for m in cat.filtered(vision=True, tools=True)] == ["capability/flags", "openai/gpt-5.5"]
    req = seen[0]
    assert str(req.url) == "https://api.orcarouter.ai/v1/models"
    assert "authorization" not in {k.lower() for k in req.headers}
    assert ORCA_KEY not in json.dumps(dict(req.headers))


def test_orcarouter_catalog_falls_back_to_verified_seed(monkeypatch, tmp_path):
    clear_env(monkeypatch)

    def offline(request):
        raise httpx.ConnectError("offline", request=request)

    cat = catalog.load(
        "orcarouter",
        Config(data_dir=str(tmp_path)),
        transport=httpx.MockTransport(offline),
    )
    # The fallback reports the exception type, keeping the original message private.
    assert cat.source == "verified seed (network failed: ConnectError)"
    assert [m.id for m in cat.models] == [
        "openai/gpt-5.5",
        "anthropic/claude-opus-4.8",
        "google/gemini-3.5-flash",
        "deepseek/deepseek-v4-pro",
        "orcarouter/auto",
    ]
    gpt = next(m for m in cat.models if m.id == "openai/gpt-5.5")
    assert gpt.vision and gpt.tools and not gpt.tested


def test_models_command_accepts_orcarouter(monkeypatch, tmp_path, capsys):
    seen = {}

    def fake_load(vendor, cfg, refresh=False):
        seen["vendor"] = vendor
        return catalog.Catalog(
            vendor,
            [catalog.Model("openai/gpt-5.5", "GPT-5.5", True, True, 400000)],
            0.0,
            "verified seed",
        )

    monkeypatch.setattr(catalog, "load", fake_load)
    conf = tmp_path / "c.toml"
    conf.write_text(f'data_dir = "{tmp_path.as_posix()}"\n')
    assert main(["models", "--config", str(conf), "--provider", "orcarouter", "--vision", "--tools", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert seen["vendor"] == "orcarouter"
    assert data["vendor"] == "orcarouter" and [m["id"] for m in data["models"]] == ["openai/gpt-5.5"]
