"""Provider fallback (#137): retryable pre-token failures retry the same
turn on the next model; everything else behaves exactly as before.
Offline only: scripted failing providers, no network."""

import asyncio

import pytest

from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.brain import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.decide.fake import FakeDecider
from freefall.providers.base import ProviderError, StreamTiming
from freefall.providers.fake import FakeProvider
from freefall.safety.gate import SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.types import DisplayGeometry, Frame

DISPLAY = DisplayGeometry(1, 0, 0, 1512, 982, 2.0)


class FailingProvider:
    """Raises on open (before any token), like a 429 from _http."""

    supports_images = True
    supports_audio_in = False

    def __init__(self, name="openai:primary", *, retryable=True, mid_stream=False):
        self.name = name
        self.retryable = retryable
        self.mid_stream = mid_stream
        self.timing = StreamTiming()
        self.calls = 0

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        self.calls += 1
        self.timing = StreamTiming()
        if self.mid_stream:
            yield "click 10 10\n"
        err = ProviderError(f"HTTP 429 from {self.name}: rate limited")
        err.retryable = self.retryable
        raise err
        yield ""  # pragma: no cover - makes this an async generator


def make_brain(primary, fallbacks=()):
    clock = SessionClock()
    ring = FrameRing()
    ring.push(Frame(b"\xff\xd8jpeg", 1280, 831, clock.now(), display=DISPLAY))
    backend = DryRunBackend()
    ks = KillSwitch()
    decider = FakeDecider({"risk": 0, "step_done": 0.9})
    brain = Brain(
        provider=primary,
        decider=decider,
        ring=ring,
        executor=Executor(backend, clock, ks),
        gate=SafetyGate(decider),
        clock=clock,
        killswitch=ks,
        config=BrainConfig(max_turns=3, fallback=tuple(p.name for p in fallbacks)),
        printer=lambda msg: None,
        fallback_providers=list(fallbacks),
    )
    return brain, backend


def test_retryable_429_falls_back_and_the_task_continues():
    primary = FailingProvider()
    backup = FakeProvider(script='done "ok"\n', chunk=5)
    brain, backend = make_brain(primary, [backup])

    async def go():
        provider, stream = await brain._open_stream_with_fallback([], [])
        text = "".join([c async for c in stream])
        return provider, text

    provider, text = asyncio.run(go())
    assert provider is backup
    assert text == 'done "ok"\n'
    assert primary.calls == 1 and len(backup.calls) == 1


def test_fallback_runs_the_turn_end_to_end():
    primary = FailingProvider()
    backup = FakeProvider(script='click 10 10\ndone "ok"\n', chunk=5)
    brain, backend = make_brain(primary, [backup])
    result = asyncio.run(brain.run("test"))
    assert result.status == "done", result
    assert [e.kind for e in backend.posted][:3] == ["mouse_move", "mouse_down", "mouse_up"]


def test_non_retryable_error_does_not_fall_back():
    primary = FailingProvider(retryable=False)
    backup = FakeProvider(script='done "ok"\n')
    brain, _ = make_brain(primary, [backup])
    with pytest.raises(ProviderError):
        asyncio.run(brain._open_stream_with_fallback([], []))
    assert backup.calls == []


def test_mid_stream_failure_does_not_retry():
    # Tokens already streamed (and possibly dispatched): never re-ask.
    primary = FailingProvider(mid_stream=True)
    backup = FakeProvider(script='done "ok"\n')
    brain, _ = make_brain(primary, [backup])

    async def go():
        provider, stream = await brain._open_stream_with_fallback([], [])
        out = []
        with pytest.raises(ProviderError):
            async for chunk in stream:
                out.append(chunk)
        return provider, out

    provider, out = asyncio.run(go())
    assert provider is primary  # first chunk arrived, so no fallback was tried
    assert out == ["click 10 10\n"]
    assert backup.calls == []


def test_exhausted_fallbacks_surface_the_last_error():
    first = FailingProvider("openai:one")
    second = FailingProvider("openrouter:two")
    brain, _ = make_brain(first, [second])
    with pytest.raises(ProviderError, match="429"):
        asyncio.run(brain._open_stream_with_fallback([], []))
    assert first.calls == 1 and second.calls == 1


def test_no_fallback_configured_is_unchanged():
    primary = FailingProvider()
    brain, _ = make_brain(primary, [])
    with pytest.raises(ProviderError):
        asyncio.run(brain._open_stream_with_fallback([], []))
    assert primary.calls == 1
