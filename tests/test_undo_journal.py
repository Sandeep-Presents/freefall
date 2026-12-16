"""#133: "undo that" takes back the last Freefall edit, once, in the same app."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from freefall import instant
from freefall.config import Config
from freefall.server import Hub

from test_server import frame, send, until
from ws_test_server import APP_OWNER_TOKEN, owner_fields, socket_dir, ws_connection
from brain_host import as_brain_host


@pytest.fixture(autouse=True)
def _mac_brain(monkeypatch):
    as_brain_host(monkeypatch, "macos")


@asynccontextmanager
async def client(mode="background", target="FixtureApp", platform="macos"):
    cfg = Config(provider="fake", decider="local", stt="fake:search", max_seconds=10)
    hub = Hub(cfg, owner_token=APP_OWNER_TOKEN)
    with socket_dir() as tmp:
        async with ws_connection(hub.websocket, tmp + "/ws") as ws:
            create = dict(mode=mode, modes=["dry-run", "background", "drive"], drive_consent=True, platform=platform, **owner_fields())
            if target:
                create["target_app"] = target
            await send(ws, "session.create", **create)
            await until(ws, "session.created")
            await until(ws, "computer.label.updated", label="Listening")
            await ws.send(frame())
            await send(ws, "media.frame.meta", seq=17, display=7)
            s = next(iter(hub.sessions))
            await s.ring.wait_first()
            yield ws, s


async def run_text(ws, s, text, *, ack_ok=True, via="ax-insert"):
    await send(ws, "input.text.append", text=text)
    cmds, says, modes, errors = [], [], [], []
    async with asyncio.timeout(6):
        while True:
            event = json.loads(await ws.recv())
            kind, data = event["type"], event["data"]
            if kind == "say":
                says.append(data["text"])
            elif kind == "error":
                errors.append(data)
            elif kind == "confirm.request":
                await send(ws, "confirm.reply", confirm_id=data["confirm_id"], approved=True)
            elif kind == "computer.commands":
                for c in data["cmds"]:
                    cmds.append(c["line"])
                    modes.append(c["mode"])
                    result = dict(cmd_id=c["cmd_id"], at=1, ok=ack_ok)
                    if ack_ok:
                        if via is not None:
                            result["observed"] = {"via": via}
                    else:
                        result["error"] = "failed"
                    await send(ws, "computer.command.results", results=[result])
            elif kind == "task.updated" and data.get("state") in ("done", "stopped", "failed"):
                await asyncio.wait_for(s.job, 2)
                return cmds, says, modes, errors


def actionable(lines):
    return [line for line in lines if not line.startswith("say ")]


def test_take_that_back_is_an_undo_that_only_session_resolves():
    for phrase in ("undo", "undo that", "take that back", "Please take that back.", "Deshacer"):
        m = instant.match(phrase, platform="macos")
        assert m is not None and m.kind == "press" and m.keys == ("cmd", "z") and m.undo, phrase
    assert instant.match("press cmd+z", platform="macos").undo is False
    assert instant.match("undo the last three edits", platform="macos") is None


@pytest.mark.parametrize("phrase", ["undo", "undo that", "take that back"])
def test_undo_after_typing_targets_the_bound_app_even_when_another_app_is_in_front(phrase):
    async def run():
        async with client() as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Notes")
            cmds, _, _, _ = await run_text(ws, s, "type hello")
            assert cmds == ['type "hello"']
            assert s.journal and s.journal[-1]["app"] == "FixtureApp"
            cmds, says, _, _ = await run_text(ws, s, phrase)
            assert cmds == ["press cmd+z"] and says == []
            assert s.journal == []
            # Nothing left: a spoken reply, no key press.
            cmds, says, _, _ = await run_text(ws, s, "undo")
            assert actionable(cmds) == [] and says == ["Nothing to undo yet."]
            assert s.journal == []

    asyncio.run(run())


@pytest.mark.parametrize("action", ["scroll down", "zoom in", "press cmd+t"])
def test_undo_after_a_non_editing_action_says_cannot_and_does_nothing(action):
    async def run():
        async with client() as (ws, s):
            cmds, _, _, _ = await run_text(ws, s, "type hello")
            assert cmds == ['type "hello"']
            cmds, _, _, _ = await run_text(ws, s, action)
            assert len(cmds) == 1
            cmds, says, _, _ = await run_text(ws, s, "take that back")
            assert actionable(cmds) == [] and len(says) == 1
            assert "cannot undo" in says[0].lower()
            assert action.split()[0] in says[0] or "press" in says[0]

    asyncio.run(run())


def test_undo_refuses_typing_that_contained_a_line_break():
    async def run():
        async with client() as (ws, s):
            s.note_action(SimpleNamespace(verb="type", args={"text": "hello\nworld"}, raw='type "hello\\nworld"'))
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and "line break" in says[0]

    asyncio.run(run())


def test_undo_after_a_failed_ack_does_not_press_again():
    async def run():
        async with client() as (ws, s):
            cmds, _, _, errors = await run_text(ws, s, "type hello", ack_ok=False)
            assert cmds == ['type "hello"'] and errors and s.journal == []
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and says == ["Nothing to undo yet."]

    asyncio.run(run())


def test_dry_run_undo_plans_the_press_and_keeps_the_journal():
    async def run():
        async with client() as (ws, s):
            await run_text(ws, s, "type hello")
            s.mode = "dry-run"
            cmds, _, modes, _ = await run_text(ws, s, "undo that")
            assert cmds == ["press cmd+z"] and modes == ["dry-run"] and len(s.journal) == 1
            s.mode = "background"
            s.fresh_after = None
            cmds, _, modes, _ = await run_text(ws, s, "undo that")
            assert cmds == ["press cmd+z"] and modes == ["background"] and s.journal == []

    asyncio.run(run())


def test_drive_undo_refuses_when_another_app_is_in_front():
    async def run():
        async with client("drive") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="FixtureApp")
            await run_text(ws, s, "type hello")
            assert s.journal and s.journal[-1]["app"] == "FixtureApp"
            await send(ws, "client.state", held=[], frontmost_app="Notes")
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and "FixtureApp" in says[0] and "Notes" in says[0]
            assert len(s.journal) == 1
            await send(ws, "client.state", held=[], frontmost_app="FixtureApp")
            cmds, _, _, _ = await run_text(ws, s, "undo that")
            assert cmds == ["press cmd+z"] and s.journal == []

    asyncio.run(run())


def test_client_state_without_frontmost_app_clears_the_old_name():
    async def run():
        async with client("drive") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Mail")
            await run_text(ws, s, "type hello")
            assert s.journal[-1]["app"] == "Mail"
            await send(ws, "client.state", held=[])
            await asyncio.sleep(0.05)
            assert s.frontmost_app() is None
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and "in front now" in says[0]
            assert len(s.journal) == 1

    asyncio.run(run())


def test_user_takeover_nack_clears_the_journal():
    async def run():
        async with client() as (ws, s):
            await run_text(ws, s, "type hello")
            assert len(s.journal) == 1
            await send(ws, "computer.input.nack", scope="user-input", cmd_ids=[], released=[])
            await until(ws, "computer.label.updated", label="Paused")
            assert s.journal == []
            await asyncio.sleep(0.05)  # let the stop time pass before a fresh frame
            await ws.send(frame(18))
            await send(ws, "media.frame.meta", seq=18, display=7)
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and says == ["Nothing to undo yet."]

    asyncio.run(run())


def test_unbound_background_typing_records_no_recipient():
    async def run():
        async with client(target=None) as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Mail")
            await run_text(ws, s, "type hello")
            assert s.journal and s.journal[-1]["app"] is None
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and "got the last edit" in says[0]

    asyncio.run(run())


def test_bundle_id_target_matches_its_display_name_for_element_typing():
    from freefall.server.session import Session

    s = Session(Config(provider="fake", decider="local", stt="fake:search"))
    s.mode = "drive"
    s.target_app = "com.apple.TextEdit"
    s.state["frontmost_app"] = "TextEdit"
    assert s.same_recipient("com.apple.TextEdit", "TextEdit")
    assert s.same_recipient("Mail.app", "mail")
    assert not s.same_recipient("Mail", "Mailspring")


@pytest.mark.parametrize("via", ["ax-value", None, "", "workspace", "unknown"])
def test_undo_refuses_direct_value_writes_and_unknown_entry_methods(via):
    async def run():
        async with client() as (ws, s):
            cmds, _, _, _ = await run_text(ws, s, "type hello", via=via)
            assert cmds == ['type "hello"']
            assert s.journal and not s.journal[-1]["undoable"]
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and len(says) == 1
            if via == "ax-value":
                assert "straight into the field" in says[0]
            else:
                assert "how the text was entered" in says[0]
            assert len(s.journal) == 1

    asyncio.run(run())


@pytest.mark.parametrize("via", ["ax-insert", "pid-events", "hid-events"])
def test_undo_accepts_keyboard_and_ax_insert_entry_methods(via):
    async def run():
        async with client() as (ws, s):
            await run_text(ws, s, "type hello", via=via)
            assert s.journal and s.journal[-1]["undoable"]
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert cmds == ["press cmd+z"] and says == []

    asyncio.run(run())


def test_undo_window_is_45_seconds_and_only_one_step():
    async def run():
        async with client() as (ws, s):
            await run_text(ws, s, "type one")
            await run_text(ws, s, "type two")
            assert len(s.journal) == 1 and s.journal[-1]["app"] == "FixtureApp"
            s.journal[-1]["t"] = s.clock.now() - 46
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert actionable(cmds) == [] and "45 seconds ago" in says[0]
            s.journal[-1]["t"] = s.clock.now() - 44
            cmds, says, _, _ = await run_text(ws, s, "undo that")
            assert cmds == ["press cmd+z"] and says == [] and s.journal == []
            cmds, says, _, _ = await run_text(ws, s, "undo")
            assert actionable(cmds) == [] and says == ["Nothing to undo yet."]

    asyncio.run(run())


def test_ctrl_z_skips_the_risk_check_only_on_linux(monkeypatch):
    from freefall.commands import parse_line
    from freefall.safety.gate import SafetyGate

    combo = parse_line("press control+z", width=640, height=400)
    mac = parse_line("press cmd+z", width=640, height=400)
    as_brain_host(monkeypatch, "macos")
    assert SafetyGate(platform="macos").needs_risk_check(combo) is True
    assert SafetyGate(platform="macos").needs_risk_check(mac) is False
    as_brain_host(monkeypatch, "linux")
    assert SafetyGate(platform="linux").needs_risk_check(combo) is False
    as_brain_host(monkeypatch, "windows")
    assert SafetyGate(platform="windows").needs_risk_check(combo) is True
