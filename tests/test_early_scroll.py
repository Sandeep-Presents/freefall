"""Offline voice decisions and the opt-in bounded early scroll."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall import audio, cli
from freefall.audio.voice import VoicePipeline, voice_scroll
from freefall.decide.base import Answer
from freefall.decide.fake import FakeDecider
from freefall.decide.local import LocalDecider
from test_voice_local import _fake_capture

SPEECH = b"\x40\x1f" * 1440


def replay(texts, decider, scroll=True):
    async def run():
        accepted = []
        pipe = VoicePipeline(
            SimpleNamespace(transcribe=AsyncMock(side_effect=texts)),
            decider,
            partial_every_s=0,
            early_scroll=scroll,
            on_intent=accepted.append,
        )

        async def chunks():
            yield SPEECH, 16000
            for _ in texts[:-1]:
                yield SPEECH, 16000
                await asyncio.sleep(0)
            yield bytes(16000), 16000

        return await pipe.run(chunks()), accepted

    return asyncio.run(run())


def test_scroll_needs_two_matching_directions_and_fires_once():
    events, accepted = replay(["scroll down", "Прокрути вверх.", "Прокрутим вверх!", "листай вверх"], LocalDecider())
    assert [e.kind for e in events] == ["partial"] * 3 + ["intent", "final"]
    assert accepted == ["Прокрутим вверх!"]
    assert voice_scroll(accepted[0]).dy < 0


@pytest.mark.parametrize("text", ["не листай вниз", "scroll down and send", "scroll down?", "open the notes app", ""])
def test_other_requests_never_start_early_in_scroll_mode(text):
    events, _ = replay(["scroll down", text, text, "scroll down", "scroll up"], LocalDecider())
    assert not any(e.kind == "intent" for e in events)
    assert events[-1].text == "scroll up"


def test_repeated_partial_is_judged_once_but_final_is_independent():
    decider = FakeDecider({"addressed_to_agent": 0.9, "intent_complete": 0.1})
    events, accepted = replay(["open the notes app"] * 5, decider, scroll=False)
    assert len(decider.calls) == 2
    assert len(decider.calls[0]["questions"]) == 2
    assert len(decider.calls[1]["questions"]) == 1
    assert accepted == ["open the notes app"]
    assert events[-1].kind == "final"


@pytest.mark.parametrize("bad", [None, float("nan"), 1.1, True])
def test_partial_requires_both_valid_votes_and_retries(bad):
    yes = Answer("addressed_to_agent", "predicate", probability=0.99)
    broken = [yes] if bad is None else [yes, Answer("intent_complete", "predicate", probability=bad)]
    good = [yes, Answer("intent_complete", "predicate", probability=0.95)]
    decide = AsyncMock(side_effect=[broken, good])
    events, _ = replay(["scroll up"] * 4, SimpleNamespace(decide=decide))
    assert decide.await_count == 2
    assert [e.kind for e in events] == ["partial"] * 3 + ["intent", "final"]


@pytest.mark.parametrize("revised", [False, True])
def test_scroll_dry_run_uses_dispatch_without_planning(tmp_path, monkeypatch, capsys, revised):
    from freefall.safety import SafetyGate

    assessing = asyncio.Event()
    release = asyncio.Event()
    original = SafetyGate.assess

    async def assess(*args, **kwargs):
        assessing.set()
        if revised:
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(SafetyGate, "assess", assess)
    _fake_capture(monkeypatch)
    monkeypatch.setattr("freefall.brain.Brain.run", AsyncMock(side_effect=AssertionError("planner called")))
    stt = audio.FakeSTT("scroll down")
    monkeypatch.setattr(audio, "make_stt", lambda *_: stt)

    async def chunks(*args, **kwargs):
        yield SPEECH * 10, 16000
        for _ in range(2):
            yield SPEECH, 16000
            await asyncio.sleep(0)
        await assessing.wait()
        if revised:
            stt.text = "scroll up"
            yield bytes(16000), 16000
            release.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(audio, "wav_chunks", chunks)
    cfg = cli.Config(
        provider="fake:demo",
        decider="local",
        stt="parakeet:v3",
        partial_every_s=0,
        data_dir=str(tmp_path),
        runs_dir=str(tmp_path / "runs"),
    )
    args = cli.build_parser().parse_args(["run", "--voice-file", "test.wav", "--no-tap", "--early-scroll"])
    code = asyncio.run(asyncio.wait_for(cli._run_async(args, cfg), 5))
    out = capsys.readouterr().out
    assert assessing.is_set()
    if revised:
        assert code == 1 and "would post" not in out and "voice final" in out
    else:
        assert code == 0 and "would post" in out and "1 command(s)" in out and "voice final" not in out


def test_early_scroll_never_increases_cloud_stt_frequency(capsys):
    assert cli.main(["run", "--early-scroll", "--voice", "--stt", "openai:whisper-1"]) == 2
    assert "local speech recognition" in capsys.readouterr().err
