"""Windows push-to-talk uses synthetic key states and audio on every host."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from freefall import audio, cli
from freefall.audio import push_to_talk as ptt
from freefall.config import Config
from freefall.decide.fake import FakeDecider

SPEECH = b"\x00\x20" * 4800


@pytest.mark.parametrize("stop", ["release", "escape", "kill"])
def test_only_release_returns_audio_and_always_closes_the_mic(monkeypatch, stop):
    held = {0x77}
    closed = []

    async def chunks(rate):
        try:
            yield SPEECH, rate
            if stop == "release":
                held.clear()
            if stop == "escape":
                held.add(0x1B)
            yield SPEECH, rate
            pytest.fail("microphone read after release or cancellation")
        finally:
            closed.append(True)

    monkeypatch.setattr(ptt, "key_down", held.__contains__)
    monkeypatch.setattr(ptt, "mic_chunks", chunks)
    cancelled = Mock(side_effect=[False, stop == "kill", stop == "kill"])
    result = asyncio.run(ptt.record(cancelled=cancelled))
    assert result == (SPEECH * 2 if stop == "release" else b"")
    assert closed == [True]


@pytest.mark.parametrize("stall", [True, False])
def test_mic_stall_or_hold_limit_discards_the_clip_and_closes(monkeypatch, stall):
    closed = []

    async def chunks(rate):
        try:
            if stall:
                await asyncio.Event().wait()
            yield SPEECH, rate
        finally:
            closed.append(True)

    monkeypatch.setattr(ptt, "mic_chunks", chunks)
    monkeypatch.setattr(ptt, "key_down", lambda key: key == 0x77)
    monkeypatch.setattr(ptt, "MAX_SECONDS", 0.25)
    with pytest.raises(RuntimeError, match="microphone stopped" if stall else "Recording discarded"):
        asyncio.run(ptt.record())
    assert closed == [True]


def test_escape_before_f8_does_not_open_mic(monkeypatch):
    monkeypatch.setattr(ptt, "key_down", lambda key: key == 0x1B)
    monkeypatch.setattr(ptt, "mic_chunks", Mock(side_effect=AssertionError))
    assert asyncio.run(ptt.record()) == b""


@pytest.mark.parametrize("silent", [True, False])
def test_cli_transcribes_once_after_release_even_with_a_pause(monkeypatch, silent):
    pcm = bytes(32000) if silent else SPEECH + bytes(32000) + SPEECH
    stt = SimpleNamespace(name="fake", transcribe=AsyncMock(return_value="read this window"))
    monkeypatch.setattr(audio, "make_stt", lambda *args: stt)
    monkeypatch.setattr(ptt, "record", AsyncMock(return_value=pcm))
    args = cli.build_parser().parse_args(["run", "--push-to-talk"])
    brain = SimpleNamespace(killswitch=SimpleNamespace(stopped=False), add_utterance=Mock())
    decider = FakeDecider()

    async def run():
        text = await asyncio.wait_for(cli._voice_start(args, Config(), decider, brain, print), 2)
        await brain._voice_task
        return text

    if silent:
        assert asyncio.run(run()) is None
        stt.transcribe.assert_not_awaited()
    else:
        assert asyncio.run(run()) == "read this window"
        stt.transcribe.assert_awaited_once_with(pcm, 16000)
        brain.add_utterance.assert_called_once_with("read this window")
        assert len(decider.calls) == 1


def test_windows_flag_selects_voice_and_defaults_to_dry_run(monkeypatch):
    monkeypatch.setattr(cli.sys, "platform", "win32")
    start = AsyncMock(return_value=0)
    monkeypatch.setattr(cli, "_run_async", start)
    assert cli.main(["run", "--push-to-talk", "--provider", "fake:demo", "--stt", "fake:test"]) == 0
    request, cfg = start.await_args.args
    assert request.voice and request.push_to_talk and cfg.dry_run


@pytest.mark.parametrize("other", [["--text", "hi"], ["--voice-file", "input.wav"]])
def test_conflicting_inputs_stop_before_session_setup(monkeypatch, other):
    monkeypatch.setattr(cli.sys, "platform", "win32")
    start = AsyncMock()
    monkeypatch.setattr(cli, "_run_async", start)
    assert cli.main(["run", "--push-to-talk", *other]) == 2
    start.assert_not_awaited()
