"""A brain control connection that stays open but never answers must not hang
an observation or task query (#837).

`observe`, `tasks` and `task_status` get one ten-second deadline covering both
the request drain and the response read. Expiry raises
`ValueError("Brain control query timed out")`, closes the writer, and neither
retries nor falls back to a local session. External cancellation still cancels.
`act`, `run_task`, `set_mode`, `stop` and `decide` keep their unbounded wait:
a short deadline there would cut a legitimate confirmation.
"""

from __future__ import annotations

import asyncio
import json
import sys

import pytest

from freefall.mcp import Bridge

QUERY_TIMEOUT = "Brain control query timed out"


class Gate:
    """A future that stands in for one stalled stream step."""

    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.get_running_loop().create_future()

    async def wait(self):
        self.entered.set()
        return await self.release


class ScriptedWriter:
    """Records what the bridge writes. `drain` either stalls or returns."""

    def __init__(self, drain):
        self.chunks = []
        self.closed = False
        self._drain = drain

    def write(self, data):
        self.chunks.append(data)

    async def drain(self):
        await self._drain()

    def close(self):
        self.closed = True


def stalled():
    """A step that never completes on its own."""
    return Gate().wait()


def fast_queries(monkeypatch):
    """Shrink the ten-second query deadline so a stalled query fails quickly.

    Applied only when the deadline exists, so a build without one fails these
    tests by hanging on the stalled read, not by missing the attribute.
    """
    if "query_timeout_s" in vars(Bridge):
        monkeypatch.setattr(Bridge, "query_timeout_s", 0.05)


def scripted_connection(monkeypatch, *, platform, drain, read):
    """Hand `Bridge.call` a fake control connection, on either channel path.

    The real openers are replaced, so nothing is bound and nothing is captured.
    `platform` selects the POSIX socket path or the Windows endpoint path.
    """
    writer = ScriptedWriter(drain)
    opened = asyncio.get_running_loop().create_future()

    async def open_unix(path, limit):
        opened.set_result(path)
        return read, writer

    async def open_windows(path):
        opened.set_result(path)
        return read, writer, "run-token"

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(asyncio, "open_unix_connection", open_unix)
    monkeypatch.setattr(Bridge, "_open_windows", staticmethod(open_windows))
    return writer, opened


def reply(payload):
    """A reader whose first line is one brain response."""
    reader = asyncio.StreamReader()
    reader.feed_data(json.dumps(payload).encode() + b"\n")
    return reader


def silent_reader():
    """A reader that receives neither data nor EOF."""
    return asyncio.StreamReader()


async def finishes(coro, bound):
    """True when `coro` settles inside `bound` seconds."""
    try:
        await asyncio.wait_for(asyncio.shield(coro), bound)
    except TimeoutError:
        return False
    return True


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_a_stalled_query_read_times_out_without_a_local_session(monkeypatch, platform):
    async def run():
        fast_queries(monkeypatch)
        writer, opened = scripted_connection(monkeypatch, platform=platform, drain=lambda: done(), read=silent_reader())
        bridge = Bridge()
        with pytest.raises(ValueError, match=QUERY_TIMEOUT):
            await bridge.call("tasks")
        assert writer.closed and bridge.local is None
        sent = json.loads(b"".join(writer.chunks))
        assert sent["op"] == "tasks"
        assert (sent.get("token") == "run-token") is (platform == "win32")
        assert opened.done()

    asyncio.run(run())


def done():
    """A step that has already finished."""
    finished = asyncio.get_running_loop().create_future()
    finished.set_result(None)
    return finished


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_a_stalled_query_drain_times_out_and_closes_the_writer(monkeypatch, platform):
    async def run():
        fast_queries(monkeypatch)
        gate = Gate()
        writer, _opened = scripted_connection(monkeypatch, platform=platform, drain=gate.wait, read=silent_reader())
        bridge = Bridge()
        with pytest.raises(ValueError, match=QUERY_TIMEOUT):
            await bridge.call("observe")
        assert gate.entered.is_set() and writer.closed and bridge.local is None

    asyncio.run(run())


@pytest.mark.parametrize("op", ["tasks", "observe", "task_status"])
def test_a_query_returns_the_brain_value(monkeypatch, op):
    async def run():
        value = {"tasks": [], "observe": {"mode": "background"}, "task_status": {"id": 7}}[op]
        writer, _opened = scripted_connection(monkeypatch, platform="linux", drain=done, read=reply({"value": value}))
        bridge = Bridge()
        assert await bridge.call(op) == value
        assert writer.closed and bridge.local is None

    asyncio.run(run())


def test_an_external_cancel_stays_a_cancel(monkeypatch):
    async def run():
        writer, _opened = scripted_connection(monkeypatch, platform="linux", drain=done, read=silent_reader())
        bridge = Bridge()
        task = asyncio.create_task(bridge.call("task_status", id=3))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert writer.closed and bridge.local is None

    asyncio.run(run())


def test_a_timed_out_query_is_not_sent_again(monkeypatch):
    async def run():
        fast_queries(monkeypatch)
        writer, _opened = scripted_connection(monkeypatch, platform="linux", drain=done, read=silent_reader())
        bridge = Bridge()
        with pytest.raises(ValueError, match=QUERY_TIMEOUT):
            await bridge.call("tasks")
        assert len(writer.chunks) == 1 and bridge.local is None

    asyncio.run(run())


@pytest.mark.parametrize("op", ["act", "run_task", "set_mode", "stop", "decide"])
def test_a_non_query_keeps_waiting_on_a_silent_brain(monkeypatch, op):
    async def run():
        scripted_connection(monkeypatch, platform="linux", drain=done, read=silent_reader())
        call = asyncio.create_task(Bridge().call(op))
        assert not await finishes(call, 0.2)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

    asyncio.run(run())
