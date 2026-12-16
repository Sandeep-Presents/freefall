"""Doubao realtime ASR adapter against a local fake server (no network)."""
from __future__ import annotations

import asyncio
import base64
import json

import pytest
from websockets.asyncio.server import serve

from freefall.audio import stt as stt_mod
from freefall.config import Config


def silence(seconds: float, rate: int) -> bytes:
    return b"\x00\x00" * int(seconds * rate)


def run_against(handler, pcm: bytes, rate: int, monkeypatch, app_id="app-1", token="tok-1"):
    """Serve `handler` on 127.0.0.1 and transcribe `pcm` through make_stt."""
    if app_id:
        monkeypatch.setenv("DOUBAO_ASR_APP_ID", app_id)
    if token:
        monkeypatch.setenv("DOUBAO_ASR_ACCESS_TOKEN", token)

    async def go():
        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("FREEFALL_DOUBAO_BASE_URL", f"http://127.0.0.1:{port}/api/v3")
            rec = stt_mod.make_stt("doubao:seed-asr-realtime-2.0", Config())
            return await asyncio.wait_for(rec.transcribe(pcm, rate), 5)

    return asyncio.run(go())


def test_doubao_transcribes_one_utterance(monkeypatch):
    seen: dict = {"types": [], "audio": b""}

    async def handler(ws):
        seen["path"] = ws.request.path
        seen["app"] = ws.request.headers.get("X-Api-App-Key")
        seen["token"] = ws.request.headers.get("X-Api-Access-Key")
        async for raw in ws:
            ev = json.loads(raw)
            seen["types"].append(ev["type"])
            if ev["type"] == "session.create":
                seen["session"] = ev["session"]
                await ws.send(json.dumps({"type": "session.created"}))
            elif ev["type"] == "input_audio_buffer.append":
                seen["audio"] += base64.b64decode(ev["audio"])
            elif ev["type"] == "session.close":
                await ws.send(json.dumps({"type": "conversation.item.input_audio_transcription.completed",
                                          "transcript": "打开浏览器"}))
                await ws.send(json.dumps({"type": "session.closed"}))

    # The app streams 24 kHz; the adapter sends 16 kHz.
    text = run_against(handler, silence(0.5, 24_000), 24_000, monkeypatch)

    assert text == "打开浏览器"
    assert seen["path"] == "/api/v3/speech-to-text/realtime"
    assert (seen["app"], seen["token"]) == ("app-1", "tok-1")
    assert seen["types"][0] == "session.create"
    assert seen["types"][-2:] == ["input_audio_buffer.commit", "session.close"]
    fmt = seen["session"]["audio"]["input"]
    assert fmt["format"] == {"type": "pcm", "rate": 16_000}
    assert fmt["transcription"]["model"] == "seed-asr-realtime-2.0"
    # 0.5 s at 16 kHz, 16-bit, plus the trailing silence that keeps the last word
    assert abs(len(seen["audio"]) - 16_000 - 2 * 16_000 * stt_mod.DoubaoTranscription.tail_ms // 1000) <= 4


def test_doubao_skips_audio_too_short_to_commit(monkeypatch):
    async def handler(ws):  # pragma: no cover - must not be reached
        raise AssertionError("no connection expected")

    assert run_against(handler, silence(0.1, 16_000), 16_000, monkeypatch) == ""


def test_doubao_needs_both_credentials(monkeypatch):
    monkeypatch.delenv("DOUBAO_ASR_APP_ID", raising=False)
    monkeypatch.delenv("DOUBAO_ASR_ACCESS_TOKEN", raising=False)
    rec = stt_mod.make_stt("doubao:seed-asr-realtime-2.0", Config())
    assert stt_mod.missing_key(rec)  # reported before recording, like the other vendors
    with pytest.raises(stt_mod.MissingSTTKey) as info:
        asyncio.run(rec.transcribe(silence(0.5, 16_000), 16_000))
    assert info.value.vendor_label == "Doubao"


def test_doubao_reports_server_errors_without_the_token(monkeypatch):
    async def handler(ws):
        await ws.recv()
        await ws.send(json.dumps({"type": "session.failed",
                                  "error": {"type": "invalid_request_error", "code": "auth_failed",
                                            "message": "bad credentials"}}))

    with pytest.raises(RuntimeError) as info:
        run_against(handler, silence(0.5, 16_000), 16_000, monkeypatch, token="tok-secret")
    assert "session.failed" in str(info.value) and "auth_failed" in str(info.value)
    assert "tok-secret" not in str(info.value)
