"""Windows Drive long-line typing keeps its 15 ms pause; the brain waits for it (#939)."""

import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from freefall import platforms, server
from freefall.commands import MAX_TYPE_CHARS, Command
from freefall.config import Config
from freefall.server import WS_PING_TIMEOUT_S
from freefall.server.dispatch import (
    COMMAND_TIMEOUT_S,
    MAX_COMMAND_TIMEOUT_S,
    WINDOWS_DRIVE_TYPE_GAP_S,
    WireSink,
    command_timeout_s,
)
from freefall.server.session import Session
from freefall.types import Frame

ROOT = Path(__file__).resolve().parents[1]
KEYS_RS = ROOT / "clients/windows/src/keys.rs"


def test_windows_drive_type_gap_matches_rust_client():
    src = KEYS_RS.read_text(encoding="utf-8")
    match = re.search(r"pub const TYPE_GAP_MS:\s*u64\s*=\s*(\d+);", src)
    assert match is not None, "TYPE_GAP_MS constant missing from clients/windows/src/keys.rs"
    assert int(match.group(1)) == round(WINDOWS_DRIVE_TYPE_GAP_S * 1000)
    assert "TYPE_BUDGET_MS" not in src, "long lines must not squeeze below TYPE_GAP_MS"
    assert WS_PING_TIMEOUT_S >= MAX_COMMAND_TIMEOUT_S


def test_command_timeout_extends_only_for_windows_drive_type(monkeypatch):
    def type_cmd(text: str) -> Command:
        return Command("type", {"text": text}, f'type "{text}"', 0)

    assert command_timeout_s(type_cmd(""), "drive", "windows") == COMMAND_TIMEOUT_S
    assert command_timeout_s(type_cmd("a"), "drive", "windows") == COMMAND_TIMEOUT_S
    assert command_timeout_s(type_cmd("a" * 100), "drive", "windows") == pytest.approx(
        COMMAND_TIMEOUT_S + 99 * WINDOWS_DRIVE_TYPE_GAP_S
    )
    assert command_timeout_s(type_cmd("a" * 1000), "drive", "windows") == pytest.approx(
        COMMAND_TIMEOUT_S + 999 * WINDOWS_DRIVE_TYPE_GAP_S
    )
    assert command_timeout_s(type_cmd("a" * MAX_TYPE_CHARS), "drive", "windows") == pytest.approx(MAX_COMMAND_TIMEOUT_S)
    # CRLF collapses to one Return key in keys::pace_typing.
    assert command_timeout_s(type_cmd("\r\n" * 100), "drive", "windows") == pytest.approx(
        COMMAND_TIMEOUT_S + 99 * WINDOWS_DRIVE_TYPE_GAP_S
    )
    # Defensive cap if a caller constructs an oversized Command directly.
    assert command_timeout_s(type_cmd("a" * (MAX_TYPE_CHARS + 500)), "drive", "windows") == pytest.approx(
        MAX_COMMAND_TIMEOUT_S
    )

    long_type = type_cmd("a" * MAX_TYPE_CHARS)
    for mode in ("dry-run", "guide", "background"):
        assert command_timeout_s(long_type, mode, "windows") == COMMAND_TIMEOUT_S
    for platform in ("macos", "linux"):
        assert command_timeout_s(long_type, "drive", platform) == COMMAND_TIMEOUT_S

    click = Command("click", {"x": 10, "y": 20}, "click 10 20", 0)
    el_type = Command("el_type", {"el": 1, "element": {"x": 0, "y": 0, "w": 10, "h": 10}, "text": "a" * 2000}, "", 0)
    assert command_timeout_s(click, "drive", "windows") == COMMAND_TIMEOUT_S
    assert command_timeout_s(el_type, "drive", "windows") == COMMAND_TIMEOUT_S

    monkeypatch.setattr(platforms, "local_platform", lambda: "windows")
    assert command_timeout_s(long_type, "drive", None) == pytest.approx(MAX_COMMAND_TIMEOUT_S)
    monkeypatch.setattr(platforms, "local_platform", lambda: "macos")
    assert command_timeout_s(long_type, "drive", None) == COMMAND_TIMEOUT_S


@pytest.mark.parametrize(
    "mode, platform, expected",
    [
        ("drive", "windows", MAX_COMMAND_TIMEOUT_S),
        ("drive", "macos", COMMAND_TIMEOUT_S),
        ("background", "windows", COMMAND_TIMEOUT_S),
    ],
)
def test_wiresink_passes_expected_timeout(mode, platform, expected):
    async def run():
        s = Session(Config(provider="fake", decider="fake"), ws=object())
        s.emit = AsyncMock()
        s.mode = mode
        s.modes = {mode}
        s.consent = mode == "drive"
        s.platform = platform
        s.local = False
        s.cmd_id = "c_1"
        frame = Frame(b"\xff\xd8jpeg", 64, 40, s.clock.now())
        s.ring.push(frame)

        seen_timeouts = []

        async def fake_request(key, kind, timeout, **data):
            seen_timeouts.append((key, kind, timeout))
            return {"ok": True, "at": s.clock.now()}

        s.request = fake_request
        try:
            sink = WireSink(s)
            cmd = Command("type", {"text": "a" * MAX_TYPE_CHARS}, f'type "{"a" * MAX_TYPE_CHARS}"', 0)
            res = await sink.execute(cmd, frame)
            assert res.error is None
            assert seen_timeouts == [("c_1", "computer.commands", pytest.approx(expected))]
        finally:
            await s.close()

    asyncio.run(run())


def test_serve_sets_ping_timeout_for_long_commands(monkeypatch, tmp_path):
    captured = {}

    class _StopServe(BaseException):
        pass

    @asynccontextmanager
    async def fake_listen(handler, host, port, **kwargs):
        captured.update(kwargs)
        yield

    @asynccontextmanager
    async def fake_control(*args, **kwargs):
        raise _StopServe()
        yield  # pragma: no cover

    async def fake_start_windows_control(hub, path):
        return fake_control()

    async def fake_start_unix_server(cb, path):
        return fake_control()

    monkeypatch.setattr(server, "listen", fake_listen)
    monkeypatch.setattr(server, "socket_path", lambda port: tmp_path / f"control-{port}.sock")
    monkeypatch.setattr(server, "_start_windows_control", fake_start_windows_control)
    monkeypatch.setattr(asyncio, "start_unix_server", fake_start_unix_server, raising=False)

    async def run():
        with pytest.raises(_StopServe):
            await server.serve("127.0.0.1", 0, Config(provider="fake", decider="fake"))

    asyncio.run(run())
    assert captured["ping_timeout"] == WS_PING_TIMEOUT_S
    assert captured["ping_timeout"] >= MAX_COMMAND_TIMEOUT_S
