"""`fill login "name"` grammar, always-on confirmation, prompt and dispatch."""

from __future__ import annotations

import asyncio

from freefall.brain.prompt import system_prompt
from freefall.commands import GUIDE_VERBS, MUTATING, Rejected, describe_command, parse_line
from freefall.providers.fake import FakeProvider
from freefall.safety.gate import SafetyGate
from freefall.server.dispatch import recoverable
from test_elements import client
from test_server import send, until


def test_fill_login_grammar():
    c = parse_line('fill login "expense-site"')
    assert c.verb == "fill_login" and c.args == {"name": "expense-site"}
    assert c.raw == 'fill login "expense-site"'
    assert c.verb in MUTATING and c.verb not in GUIDE_VERBS
    # Case, colon, smart quotes and outer whitespace are tolerated; the canonical line is quoted.
    for line in ["Fill login 'expense-site'", "fill login: “expense-site”", 'fill login "  expense-site  "']:
        p = parse_line(line)
        assert p.verb == "fill_login" and p.args["name"] == "expense-site", line
        assert p.raw == 'fill login "expense-site"'
    assert parse_line("Fill the login form") is None  # prose
    for bad in ['fill login ""', "fill login expense", 'fill login "a b', 'fill login "' + "x" * 65 + '"']:
        assert isinstance(parse_line(bad), Rejected), bad
    assert isinstance(parse_line("fill password"), Rejected)
    # Only the name is ever in the line; no values exist brain-side.
    assert describe_command(c) == 'fill login "expense-site"'


def test_fill_login_always_confirms_even_with_confirmations_off():
    async def run():
        cmd = parse_line('fill login "expense-site"')
        gate = SafetyGate(None, confirmations=False)
        v = await gate.assess(cmd)
        assert v.action == "confirm" and "credentials" in v.reason
        assert gate.ordered_verdict(cmd, v).action == "confirm"
        # mode=off does not skip the credential rule either.
        off = SafetyGate(None, mode="off", confirmations=False)
        assert (await off.assess(cmd)).action == "confirm"
        # Other confirmations still turn off as before.
        other = parse_line("press cmd+delete")
        assert other.verb == "press"
        other_v = await gate.assess(other)
        assert other_v.action == "confirm" and gate.ordered_verdict(other, other_v).action == "allow"

        seen = []

        async def confirm(c, _v):
            seen.append(c.raw)
            return True

        live = SafetyGate(None, live=True, confirm=confirm, confirmations=False)
        v = await live.check(cmd)
        assert v.action == "allow" and "confirmed by user" in v.reason and seen == [cmd.raw]

        async def refuse(c, _v):
            return False

        denied = await SafetyGate(None, live=True, confirm=refuse, confirmations=False).check(cmd)
        assert denied.action == "deny" and "not confirmed" in denied.reason

    asyncio.run(run())


def test_fill_login_is_advertised_only_for_the_macos_app():
    mac_app = system_prompt(platform="macos", app_client=True)
    assert 'fill login "name"' in mac_app
    assert 'fill login "name"' not in system_prompt(platform="macos", app_client=False)
    assert 'fill login "name"' not in system_prompt(platform="windows", app_client=True)
    assert 'fill login "name"' not in system_prompt(platform="macos", app_client=True, guide=True)


def test_login_refusals_are_recoverable_client_errors():
    for code in ("login_not_found", "login_scope_mismatch", "login_fields_not_found", "login_fill_failed"):
        assert recoverable(code, "background") and recoverable(code, "dry-run")
        assert recoverable(code, "drive") is None
    # User-presence denial and Esc stop the task; the planner is not told to retry.
    for code in ("login_auth_denied", "login_cancelled"):
        assert recoverable(code, "background") is None and recoverable(code, "dry-run") is None


def test_fill_login_reaches_the_client_with_only_its_name_even_with_confirmations_off(monkeypatch):
    planner = FakeProvider(script=['fill login "expense-site"\ndone "filled"\n'])
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)

    async def run():
        async with client(mode="background", decider="fake") as (ws, s):
            s.confirmations = False  # credentials still ask
            await send(ws, "input.text.append", text="log in to expenses")
            conf = await until(ws, "confirm.request")
            assert 'fill login "expense-site"' in conf["summary"]
            assert "password" not in conf["summary"].lower() and "username" not in conf["summary"].lower()
            await send(ws, "confirm.reply", confirm_id=conf["confirm_id"], approved=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'fill login "expense-site"'
            assert "expense-site" in c["line"] and c["mode"] == "background"
            await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
            c2 = (await until(ws, "computer.commands"))["cmds"][0]
            assert c2["line"] == 'done "filled"'
            await send(ws, "computer.command.results", results=[dict(cmd_id=c2["cmd_id"], at=1, ok=True)])
            await until(ws, "task.updated", state="done")

    asyncio.run(run())
