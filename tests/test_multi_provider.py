import asyncio

import httpx
import pytest

from freefall.audio.stt import GnaniTranscription, OpenAITranscription, make_stt
from freefall.config import Config
from freefall.providers import ProviderError, get_provider

ALL_KEYS = ("OPENAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GNANI_API_KEY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ALL_KEYS:
        monkeypatch.delenv(k, raising=False)


def _mock(monkeypatch, handler):
    monkeypatch.setattr(
        "freefall.audio.stt.client", lambda base_url="": httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def test_gnani_request_shape(monkeypatch):
    monkeypatch.setenv("GNANI_API_KEY", "gk-test")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-api-key-id")
        seen["body"] = request.content
        return httpx.Response(200, json={"transcript": " namaste "})

    _mock(monkeypatch, handler)
    stt = make_stt("gnani", Config())
    assert isinstance(stt, GnaniTranscription)
    assert asyncio.run(stt.transcribe(b"\x00\x00" * 160, 16000)) == "namaste"
    assert seen["url"] == "https://api.vachana.ai/stt/v3"
    assert seen["key"] == "gk-test"
    body = seen["body"]
    assert b'name="model"' in body and b"prisma-v3.0" in body
    assert b'name="language_code"' in body and b"indic-auto" in body
    assert b'name="audio_file"' in body and b"RIFF" in body


def test_gnani_language_and_bad_response(monkeypatch):
    monkeypatch.setenv("GNANI_API_KEY", "gk-test")
    cfg = Config(stt_language="hi")
    assert make_stt("gnani:prisma-v3.0", cfg).form()["language_code"] == "hi"
    _mock(monkeypatch, lambda r: httpx.Response(200, json={"nope": 1}))
    with pytest.raises(RuntimeError, match="no transcript"):
        asyncio.run(make_stt("gnani", Config()).transcribe(b"\x00\x00" * 160, 16000))
    _mock(monkeypatch, lambda r: httpx.Response(200, content=b"not json"))
    with pytest.raises(RuntimeError, match="not JSON"):
        asyncio.run(make_stt("gnani", Config()).transcribe(b"\x00\x00" * 160, 16000))


@pytest.mark.parametrize(
    "spec,model",
    [
        ("openai", "gpt-4o-mini-transcribe"),
        ("openai:", "gpt-4o-mini-transcribe"),
        ("groq", "whisper-large-v3-turbo"),
        ("groq:", "whisper-large-v3-turbo"),
        ("gnani:", "prisma-v3.0"),
        ("groq:whisper-large-v3", "whisper-large-v3"),
    ],
)
def test_bare_spec_defaults(spec, model):
    assert make_stt(spec, Config()).model == model


def test_custom_openai_compatible_stt(monkeypatch):
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "ck")
    cfg = Config()
    cfg.base_urls["openai-compatible"] = "https://stt.example.com/v1"
    stt = make_stt("openai-compatible:my-whisper", cfg)
    assert isinstance(stt, OpenAITranscription)
    assert stt.base_url == "https://stt.example.com/v1" and stt.model == "my-whisper" and stt._key == "ck"


def test_groq_key_and_base_url(monkeypatch):
    cfg = Config()
    assert cfg.key_envs["groq"] == ["GROQ_API_KEY"]
    assert cfg.base_url("groq") == "https://api.groq.com/openai/v1"
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    p = get_provider("groq:llama-3.3-70b-versatile", cfg)
    assert p.base_url == "https://api.groq.com/openai/v1" and p._key == "gsk-test"
    assert p.name == "groq:llama-3.3-70b-versatile"


def test_groq_missing_key_errors():
    with pytest.raises(ProviderError, match="GROQ_API_KEY"):
        get_provider("groq:llama-3.3-70b-versatile", Config())
