"""Exercise doctor through real provider adapters without sending requests."""

from unittest.mock import AsyncMock

import pytest

from freefall import cli
from freefall.config import DEFAULT_KEY_ENVS, Config
from freefall.providers import gemini, openai_compatible
from freefall.providers.base import ProviderError


@pytest.fixture(autouse=True)
def offline_doctor(monkeypatch):
    monkeypatch.setattr(cli, "_perm_checks", lambda: [])
    monkeypatch.setattr(cli, "_local_servers", AsyncMock(return_value=[]))
    monkeypatch.setattr(cli, "_port_open", lambda *args: True)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    monkeypatch.setattr(cli, "agent_accounts_check", lambda: [])
    for check in ("pointer_check", "voice_check", "chatgpt_plan_check"):
        monkeypatch.setattr(cli, check, lambda cfg: ("ok", None))

    from freefall.capture import displays

    monkeypatch.setattr(displays, "list_displays", lambda: [])
    monkeypatch.setattr(displays, "cursor_position", lambda: (0, 0))


@pytest.fixture
def doctor(monkeypatch, capsys):
    cfg = Config(provider="gemini:selected", decider="local", key_envs={"gemini": ["TEST_GEMINI_KEY"]})
    monkeypatch.setenv("TEST_GEMINI_KEY", "fixture")
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)

    def run(*args, parts=None, provider="gemini:selected", fail=False):
        cfg.provider = provider
        calls = []

        async def stream(url, **kwargs):
            calls.append(url.split("/models/")[-1].split(":")[0])
            if fail:
                raise ProviderError("model unavailable")
            yield {"candidates": [{"content": {"parts": parts if parts is not None else [{"text": "ok"}]}}]}

        monkeypatch.setattr(gemini, "sse_json", stream)
        assert cli.main(["doctor", *args]) == 0
        return calls, capsys.readouterr().out

    return run


@pytest.mark.parametrize("provider", ["gemini:selected", "google:selected"])
def test_ping_uses_configured_model_even_with_alias(doctor, provider):
    calls, output = doctor("--ping", provider=provider)
    assert calls == ["selected"]
    assert "All good" in output


@pytest.mark.parametrize("parts", [[], [{"text": "  "}], [{"thought": True, "text": "internal"}]])
def test_empty_or_thought_only_reply_is_not_a_success(doctor, parts):
    _, output = doctor("--ping", parts=parts)
    # The adapter may raise its own empty-reply error instead (Gemini does when
    # nothing came back); either way the ping must fail and reach the summary.
    assert "  gemini:selected" in output and "FAIL" in output
    assert "To fix" in output and "All good" not in output


def test_explicit_pings_replace_defaults_and_failures_reach_summary(doctor):
    calls, output = doctor("--ping", "--ping-spec", "gemini:first", "--ping-spec", "google:second", fail=True)
    assert calls == ["first", "second"]
    assert "model unavailable" in output
    assert "To fix" in output and "All good" not in output


def test_plain_doctor_does_not_ping(doctor):
    assert doctor()[0] == []


def test_shared_key_does_not_turn_a_text_ping_into_a_live_session(monkeypatch):
    cfg = Config(provider="gemini-live:voice", key_envs={"gemini": ["TEST_GEMINI_KEY"]})
    monkeypatch.setenv("TEST_GEMINI_KEY", "fixture")
    assert cli._ping_specs(cfg) == [cli.DEFAULT_PING_MODELS["gemini"]]


def test_only_selected_adapter_replaces_its_default(monkeypatch):
    cfg = Config(provider="claude:chosen", key_envs={"anthropic": ["TEST_A"], "gemini": ["TEST_G"]})
    monkeypatch.setenv("TEST_A", "fixture")
    monkeypatch.setenv("TEST_G", "fixture")
    assert cli._ping_specs(cfg) == ["claude:chosen", cli.DEFAULT_PING_MODELS["gemini"]]
    monkeypatch.delenv("TEST_A")
    assert cli._ping_specs(cfg) == [cli.DEFAULT_PING_MODELS["gemini"]]


@pytest.fixture
def compatible_doctor(monkeypatch, tmp_path, capsys):
    """A custom Chat Completions server is the only planner available."""
    cfg = tmp_path / "gateway.toml"
    cfg.write_text(
        'provider = "openai-compatible:vision"\n'
        'base_urls.openai-compatible = "https://gateway.example/v1"\n'
        'keys.openai-compatible = "MY_GATEWAY_KEY"\n',
        encoding="utf-8",
    )
    for names in DEFAULT_KEY_ENVS.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    for name in ("FREEFALL_PROVIDER", "FREEFALL_OPENAI_COMPATIBLE_BASE_URL", "MY_GATEWAY_KEY"):
        monkeypatch.delenv(name, raising=False)

    def run(*args, fail=False):
        calls = []

        async def stream(url, *, headers, payload, **kwargs):
            assert url == "https://gateway.example/v1/chat/completions"
            calls.append((payload["model"], headers.get("authorization")))
            if fail:
                raise ProviderError("access denied")
            yield {"choices": [{"delta": {"content": "ok"}}]}

        monkeypatch.setattr(openai_compatible, "sse_json", stream)
        assert cli.main(["doctor", "--config", str(cfg), *args]) == 0
        return calls, capsys.readouterr().out

    return run


def test_compatible_doctor_reports_custom_key_without_pinging(compatible_doctor, monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", "fixture-key")
    calls, out = compatible_doctor()
    assert calls == []
    assert "Selected model: openai-compatible:vision" in out and "needs no key" not in out
    assert "$MY_GATEWAY_KEY" in out and "fixture-key" not in out
    assert "No model is reachable" not in out


@pytest.mark.parametrize("key", [None, "fixture-key"])
def test_compatible_ping_counts_with_or_without_key(compatible_doctor, monkeypatch, key):
    if key:
        monkeypatch.setenv("MY_GATEWAY_KEY", key)
    calls, out = compatible_doctor("--ping", "--ping-spec", "openai-compatible:vision")
    assert calls == [("vision", "Bearer fixture-key" if key else None)]
    assert "All good" in out and "No model is reachable" not in out
    assert "fixture-key" not in out


def test_compatible_failed_ping_still_needs_a_fix(compatible_doctor):
    _, out = compatible_doctor("--ping", "--ping-spec", "openai-compatible:vision", fail=True)
    assert "access denied" in out and "Check the ping results" in out and "All good" not in out
    assert "To fix (1)" in out


def test_compatible_ping_of_a_different_model_does_not_verify_the_selection(compatible_doctor):
    _, out = compatible_doctor("--ping", "--ping-spec", "openai-compatible:other")
    assert "All good" not in out and "--ping --ping-spec openai-compatible:vision" in out


def test_compatible_key_cannot_hide_a_bad_url(compatible_doctor, monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", "fixture-key")
    monkeypatch.setenv("FREEFALL_OPENAI_COMPATIBLE_BASE_URL", "http://remote.example/v1")
    monkeypatch.delenv("FREEFALL_ALLOW_CLEARTEXT_BASE_URL", raising=False)
    calls, out = compatible_doctor()
    assert not calls and "cleartext" in out and "All good" not in out


def test_compatible_default_ping_explains_how_to_test_a_custom_model(compatible_doctor, monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", "fixture-key")
    calls, out = compatible_doctor("--ping")
    assert not calls and "--ping-spec openai-compatible:vision" in out


def test_keyless_compatible_server_can_match_a_local_probe(monkeypatch):
    monkeypatch.delenv("FREEFALL_OPENAI_COMPATIBLE_BASE_URL", raising=False)
    monkeypatch.delenv("FREEFALL_VLLM_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    cfg = Config(provider="openai-compatible:vision")
    assert cli.doctor_fixes([], set(), {"vllm"}, cfg) == []
    cfg.base_urls["openai-compatible"] = "https://gateway.example/v1"
    assert cli.doctor_fixes([], set(), {"vllm"}, cfg)
