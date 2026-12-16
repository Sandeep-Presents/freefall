"""Keep an instant action paired with the pointer on its own request."""

import asyncio
from types import SimpleNamespace

import pytest

from freefall.server.session import HEADER

from test_server import ack, client, send, until


@pytest.mark.parametrize("first", [dict(pointer=dict(x=10, y=20)), {}])
def test_busy_request_cannot_redirect_a_pending_click(monkeypatch, first):
    async def run():
        async with client(displays=[dict(id=7, width_pt=128, height_pt=96, origin=[0, 0])]) as (ws, s):
            # Hold the first click until the second request has been rejected.
            ready = asyncio.Event()
            monkeypatch.setattr(s, "fresh", ready.wait)
            await send(ws, "input.text.append", text="click", **first)
            await send(ws, "input.text.append", text="click", pointer=dict(x=90, y=80))
            await until(ws, "error", code="bad_event")
            ready.set()
            if first:
                c = (await until(ws, "computer.commands"))["cmds"][0]
                assert c["line"] == "click 10 20"
                await ack(ws, c)
            else:
                # The rejected request cannot supply a missing pointer either.
                assert "pointer" in (await until(ws, "error", code="instant"))["message"]
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())


def test_spoken_click_keeps_its_pointer_during_transcription(monkeypatch):
    async def run():
        started, finish = asyncio.Event(), asyncio.Event()

        async def transcribe(self, pcm, rate):
            started.set()
            await finish.wait()
            return "click"

        monkeypatch.setattr("freefall.audio.stt.FakeSTT.transcribe", transcribe)
        async with client(displays=[dict(id=7, width_pt=64, height_pt=48, origin=[100, 50])]) as (ws, s):
            await ws.send(HEADER.pack(2, 0, 1) + b"\x00\x10\x00\xf0" * 40)
            await send(ws, "input.audio.end", pointer=dict(x=110, y=65))
            await asyncio.wait_for(started.wait(), 1)
            await send(ws, "input.text.append", text="scroll down", pointer=dict(x=140, y=80))
            scroll = (await until(ws, "computer.commands"))["cmds"][0]
            assert scroll["line"] == "scroll 80 60 0 360"
            await ack(ws, scroll)
            await asyncio.wait_for(s.job, 1)
            finish.set()
            click = (await until(ws, "computer.commands"))["cmds"][0]
            assert click["line"] == "click 20 30"
            assert s.current in s.user_tasks
            await ack(ws, click)
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())


def test_valid_early_transcript_keeps_the_release_pointer_after_interleaved_text(monkeypatch):
    async def run():
        started, finish = asyncio.Event(), asyncio.Event()

        class SlowEarly:
            def __init__(self, stt, rate):
                self.stats = SimpleNamespace(wait_ms=1.0)

            def feed(self, chunk, audio):
                pass

            async def take(self):
                started.set()
                await finish.wait()
                return "click"

            def cancel(self):
                pass

        monkeypatch.setattr("freefall.server.session.EarlyTranscriber", SlowEarly)
        async with client(displays=[dict(id=7, width_pt=64, height_pt=48, origin=[100, 50])]) as (ws, s):
            s.cfg.stt_early = "on"
            await ws.send(HEADER.pack(2, 0, 1) + b"\x00\x10\x00\xf0" * 40)
            await send(ws, "input.audio.end", pointer=dict(x=110, y=65))
            await asyncio.wait_for(started.wait(), 1)

            # Typed text arrives while the valid early transcript is still
            # waiting. It must not replace the spoken request's pointer.
            await send(ws, "input.text.append", text="scroll down", pointer=dict(x=140, y=80))
            scroll = (await until(ws, "computer.commands"))["cmds"][0]
            assert scroll["line"] == "scroll 80 60 0 360"
            await ack(ws, scroll)
            await asyncio.wait_for(s.job, 1)

            finish.set()
            click = (await until(ws, "computer.commands"))["cmds"][0]
            assert click["line"] == "click 20 30"
            assert s.current in s.user_tasks
            await ack(ws, click)
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())


def test_request_pointer_is_not_shared_session_state():
    async def run():
        async with client() as (_, session):
            assert not hasattr(session, "request_pointer")

    asyncio.run(run())


def test_run_task_does_not_inherit_a_previous_pointer():
    async def run():
        async with client(displays=[dict(id=7, width_pt=128, height_pt=96, origin=[0, 0])]) as (ws, s):
            await send(ws, "input.text.append", text="scroll down", pointer=dict(x=10, y=20))
            scroll = (await until(ws, "computer.commands"))["cmds"][0]
            assert scroll["line"] == "scroll 10 20 0 360"
            await ack(ws, scroll)
            await asyncio.wait_for(s.job, 1)

            await s.call("run_task", text="click")
            assert "pointer" in (await until(ws, "error", code="instant"))["message"]
            await asyncio.wait_for(s.job, 1)
            await s.call("run_task", text="scroll down")
            centered = (await until(ws, "computer.commands"))["cmds"][0]
            assert centered["line"] == "scroll 64 48 0 360"
            assert s.current not in s.user_tasks
            await ack(ws, centered)
            await asyncio.wait_for(s.job, 1)

            # A control request cannot supply a pointer either.
            await s.call("run_task", text="scroll down", pointer=dict(x=10, y=20))
            centered = (await until(ws, "computer.commands"))["cmds"][0]
            assert centered["line"] == "scroll 64 48 0 360"
            await ack(ws, centered)
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())
