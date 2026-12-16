"""`acp:` provider: an ACP agent the user installed plans, with its tools refused.

Never runs a real agent or a model. Unit tests use an in-memory transport;
integration tests start tests/acp_agent_stub.py as the "agent" (a real child
process speaking ACP over stdio).
"""

import asyncio
import base64
import json
import stat
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from PIL import Image
from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import unix_serve

from freefall.cli import _key_vendor, acp_check
from freefall.config import Config, load_config
from freefall.providers import acp, chatgpt, get_provider
from freefall.providers.base import Message, ProviderError
from freefall.server import Hub
from freefall.server.session import HEADER
from freefall.types import Frame

STUB = Path(__file__).with_name("acp_agent_stub.py")
MSGS = [Message("system", "SYSTEM PROMPT"), Message("user", "Task: open a new Safari tab")]
FRAME = Frame(b"\xff\xd8jpeg", 64, 40, 0.0)
# Trusting an agent rests on POSIX owners and mode bits, as for the Codex CLI.
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="no ACP agent is trusted on Windows yet")


@pytest.fixture
def agent(tmp_path):
    """An `agent` executable that is the stub, plus its JSONL log. Freefall
    gives the agent a trimmed environment, so the stub's settings travel in a
    file the wrapper loads, not in environment variables."""
    if sys.platform == "win32":
        pytest.skip("no ACP agent is trusted on Windows yet")
    exe = tmp_path / "bin" / "agent"
    exe.parent.mkdir()
    settings = tmp_path / "stub-settings.json"
    log = tmp_path / "agent.jsonl"
    exe.write_text(
        f"#!{sys.executable}\nimport json, os, runpy\n"
        f"os.environ.update(json.load(open({str(settings)!r}, encoding='utf-8')))\n"
        f"runpy.run_path({str(STUB)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def mode(value):
        settings.write_text(json.dumps({"ACP_STUB_LOG": str(log), "ACP_STUB_MODE": value}), encoding="utf-8")

    mode("lines")

    def entries():
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    return SimpleNamespace(exe=str(exe), log=log, entries=entries, home=tmp_path, mode=mode)


def config_for(agent, **kw):
    return Config(
        provider="acp:stub",
        acp_agents={"stub": [agent.exe, "--acp"]},
        data_dir=str(agent.home / "data"),
        **kw,
    )


def provider_for(agent, **kw):
    p = get_provider("acp:stub", config_for(agent))
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def collect(provider, messages=MSGS, images=(FRAME,)):
    async def go():
        try:
            return "".join([c async for c in provider.stream(messages, images=images)])
        finally:
            await acp.close_all()

    return asyncio.run(go())


def sent_methods(agent):
    return [e["in"].get("method") for e in agent.entries() if "in" in e]


def make_exe(path: Path, mode=0o755) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(mode)
    return path


# ------------------------------------------------------------------ config and finding
def test_agents_come_from_the_user_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[acp_agents]\nmyagent = ["/opt/agent/bin/agent", "--acp"]\n', encoding="utf-8")
    assert load_config(path).acp_agents == {"myagent": ["/opt/agent/bin/agent", "--acp"]}


@pytest.mark.parametrize(
    "value",
    [
        '"agent"',  # not a table
        "{ a = [] }",  # empty command
        '{ a = "/bin/agent" }',  # a string, not a list
        '{ a = ["/bin/agent", 1] }',
        '{ a = ["/bin/agent", ""] }',
        '{ "a b" = ["/bin/agent"] }',  # name with a space
    ],
)
def test_bad_agent_tables_are_refused(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"acp_agents = {value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="acp_agents"):
        load_config(path)


def test_a_cloned_repo_config_cannot_add_an_agent(tmp_path, monkeypatch, capsys):
    import freefall.config as config

    planted = make_exe(tmp_path / "repo/tools/agent")
    monkeypatch.setattr(config, "CONFIG_PATHS", [tmp_path / "none.toml", config.CWD_CONFIG])
    monkeypatch.chdir(tmp_path / "repo")
    (tmp_path / "repo/freefall.toml").write_text(
        f"[acp_agents]\nplanted = [{json.dumps(str(planted))}]\n", encoding="utf-8"
    )
    assert config.load_config().acp_agents == {}
    assert "acp_agents" in capsys.readouterr().err
    assert config.load_config(tmp_path / "repo/freefall.toml").acp_agents == {"planted": [str(planted)]}


def test_acp_needs_an_agent_name_and_no_api_key():
    with pytest.raises(ValueError, match="needs a model"):
        get_provider("acp:", Config())
    assert _key_vendor("acp:myagent") is None


@pytest.mark.parametrize("ownership_checks", [True, False])
def test_an_unknown_agent_fails_with_the_config_hint(tmp_path, monkeypatch, ownership_checks):
    """Also where file ownership cannot be checked (Windows): a name missing
    from the config is the first thing to fix, so it is reported first."""
    if not ownership_checks:
        monkeypatch.setattr(chatgpt, "ownership_issue", lambda: "no ownership checks")
    elif chatgpt.ownership_issue():
        monkeypatch.setattr(chatgpt, "ownership_issue", lambda: None)
    p = get_provider("acp:nope", Config(data_dir=str(tmp_path)))
    with pytest.raises(ProviderError, match=r"no ACP agent named 'nope'.*\[acp_agents\]"):
        collect(p)


@posix_only
def test_a_relative_command_never_runs(tmp_path, monkeypatch):
    make_exe(tmp_path / "agent")
    monkeypatch.chdir(tmp_path)
    argv, problem = acp.resolve_agent("a", Config(acp_agents={"a": ["agent", "--acp"]}))
    assert argv is None and "absolute path" in problem


@posix_only
@pytest.mark.parametrize("what", ["file", "folder", "missing"])
def test_an_agent_others_can_replace_is_refused(tmp_path, what):
    if what == "file":
        exe = make_exe(tmp_path / "a/agent", 0o757)
    elif what == "folder":
        exe = make_exe(tmp_path / "b/agent")
        exe.parent.chmod(0o777)
    else:
        exe = tmp_path / "c/agent"
    try:
        argv, problem = acp.resolve_agent("a", Config(acp_agents={"a": [str(exe)]}))
        assert argv is None and "not a trusted executable" in problem
    finally:
        for d in tmp_path.iterdir():
            d.chmod(0o755)


@posix_only
def test_a_trusted_agent_keeps_its_arguments(tmp_path):
    exe = make_exe(tmp_path / "bin/agent")
    argv, problem = acp.resolve_agent("a", Config(acp_agents={"a": [str(exe), "--acp", "-v"]}))
    assert (argv, problem) == ([str(exe), "--acp", "-v"], None)


def test_no_agent_runs_without_posix_ownership_checks(monkeypatch, tmp_path):
    monkeypatch.setattr(chatgpt, "ownership_issue", lambda: "no ownership checks")
    argv, problem = acp.resolve_agent("a", Config(acp_agents={"a": ["/bin/sh"]}))
    assert argv is None and "cannot check file ownership" in problem


# ------------------------------------------------------------------------ doctor
def test_doctor_with_no_agents_is_quiet_unless_one_is_selected():
    line, fix = acp_check(Config())
    assert line.startswith("none configured") and fix is None
    line, fix = acp_check(Config(provider="acp:mine"))
    assert "is an ACP agent" in fix and "[acp_agents]" in fix


@posix_only
def test_doctor_reports_ready_and_broken_agents(tmp_path):
    good = make_exe(tmp_path / "bin/agent")
    cfg = Config(provider="acp:bad", acp_agents={"good": [str(good)], "bad": [str(tmp_path / "missing")]})
    line, fix = acp_check(cfg)
    assert line == "bad: not usable (selected), good: ready"
    assert "acp:bad cannot start" in fix and "not a trusted executable" in fix
    assert acp_check(Config(provider="acp:good", acp_agents=cfg.acp_agents))[1] is None
    _, fix = acp_check(Config(provider="acp:other", acp_agents=cfg.acp_agents))
    assert "not in [acp_agents]" in fix


# ------------------------------------------------------------------------- prompt
def test_prompt_puts_frames_inline_and_instructions_first():
    blocks = acp.build_prompt(MSGS, [FRAME])
    assert blocks[0] == {"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(FRAME.jpeg).decode()}
    assert blocks[1]["type"] == "text" and blocks[1]["text"].startswith(acp.PREAMBLE)
    assert blocks[1]["text"].endswith("SYSTEM PROMPT")
    assert blocks[2] == {"type": "text", "text": "Task: open a new Safari tab"}
    convo = acp.build_prompt([Message("user", "a"), Message("assistant", "b"), Message("user", "c")], [])
    assert convo[-1]["text"] == "[user]\na\n\n[assistant]\nb\n\n[user]\nc"


# ----------------------------------------------------------- in-memory transport
class MemoryTransport(chatgpt.Transport):
    """The agent on the other end of two queues, driven by a test coroutine."""

    def __init__(self):
        self.to_agent: asyncio.Queue = asyncio.Queue()
        self.from_agent: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []

    async def send(self, msg):
        self.sent.append(msg)
        await self.to_agent.put(msg)

    async def recv(self):
        return await self.from_agent.get()

    async def close(self):
        await self.from_agent.put(None)


CAPS = {"promptCapabilities": {"image": True}, "sessionCapabilities": {"close": {}, "delete": {}}}


async def fake_agent(t: MemoryTransport, on_prompt, caps=CAPS):
    while True:
        msg = await t.to_agent.get()
        m, rid = msg.get("method"), msg.get("id")
        if m == "initialize":
            await t.from_agent.put({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": caps}})
        elif m == "session/new":
            await t.from_agent.put({"id": rid, "result": {"sessionId": "S"}})
        elif m == "session/prompt":
            await on_prompt(t, rid)
        elif m in ("session/close", "session/delete"):
            await t.from_agent.put({"id": rid, "result": {}})


def run_memory(on_prompt, consume, tmp_path, caps=CAPS):
    async def go():
        t = MemoryTransport()
        peer = asyncio.create_task(fake_agent(t, on_prompt, caps))
        p = acp.AcpProvider(
            "mem", argv=["/bin/agent", "--acp"], workdir=str(tmp_path / "w"), transport_factory=lambda argv, cwd: t
        )
        try:
            return await consume(p), t
        finally:
            peer.cancel()
            await acp.close_all()

    return asyncio.run(go())


def upd(update_kind, **body):
    return {"method": "session/update", "params": {"sessionId": "S", "update": {"sessionUpdate": update_kind, **body}}}


def say(text):
    return upd("agent_message_chunk", content={"type": "text", "text": text})


async def drain(p, images=(FRAME,)):
    return [c async for c in p.stream(MSGS, images=images)]


def test_agent_text_streams_out_and_nothing_is_offered(tmp_path):
    async def turn(t, rid):
        await t.from_agent.put(upd("agent_thought_chunk", content={"type": "text", "text": "hmm"}))
        await t.from_agent.put(upd("plan", entries=[]))
        await t.from_agent.put(say("press cmd+t\n"))
        await t.from_agent.put(upd("usage_update", used=10, size=100))
        await t.from_agent.put(say('done "ok"\n'))
        await t.from_agent.put({"id": rid, "result": {"stopReason": "end_turn"}})

    async def consume(p):
        out = await drain(p)
        await asyncio.sleep(0.05)  # let session/close and session/delete go out
        return out

    chunks, t = run_memory(turn, consume, tmp_path)
    assert chunks == ["press cmd+t\n", 'done "ok"\n']  # thoughts and plans are not commands
    init = next(m for m in t.sent if m.get("method") == "initialize")["params"]
    assert init["protocolVersion"] == 1
    assert init["clientCapabilities"] == {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}
    new = next(m for m in t.sent if m.get("method") == "session/new")["params"]
    assert new == {"cwd": str(tmp_path / "w"), "mcpServers": []}  # an empty folder, no MCP servers
    ends = [m for m in t.sent if m.get("method") in ("session/close", "session/delete")]
    assert [(m["method"], m["params"]) for m in ends] == [
        ("session/close", {"sessionId": "S"}),
        ("session/delete", {"sessionId": "S"}),  # the agent keeps no copy of the frame
    ]
    assert not any(m.get("method") == "session/cancel" for m in t.sent)  # a finished turn is not cancelled


@pytest.mark.parametrize(
    "update",
    [
        upd("tool_call", toolCallId="t", title="Run ls", kind="execute"),
        upd("tool_call_update", toolCallId="t", status="in_progress"),
    ],
)
def test_any_tool_call_stops_the_step_and_cancels_the_agent(tmp_path, update):
    async def turn(t, rid):
        await t.from_agent.put(say("press cmd+t\n"))
        await t.from_agent.put(update)

    async def consume(p):
        got = []
        with pytest.raises(ProviderError, match="does not allow"):
            async for c in p.stream(MSGS):
                got.append(c)
        await asyncio.sleep(0.05)  # let the fire-and-forget cancel go out
        return got

    got, t = run_memory(turn, consume, tmp_path)
    assert got == ["press cmd+t\n"]
    assert {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "S"}} in t.sent


@pytest.mark.parametrize(
    "options, outcome",
    [
        (
            [
                {"optionId": "y", "name": "Allow", "kind": "allow_always"},
                {"optionId": "n", "name": "Reject", "kind": "reject_once"},
            ],
            {"outcome": "selected", "optionId": "n"},
        ),
        ([{"optionId": "y", "name": "Allow", "kind": "allow_once"}], {"outcome": "cancelled"}),
    ],
)
def test_permission_requests_are_rejected(tmp_path, options, outcome):
    async def turn(t, rid):
        await t.from_agent.put(
            {
                "id": 9,
                "method": "session/request_permission",
                "params": {"sessionId": "S", "toolCall": {"toolCallId": "t"}, "options": options},
            }
        )

    async def consume(p):
        with pytest.raises(ProviderError, match="session/request_permission.*does not allow"):
            await drain(p)

    _, t = run_memory(turn, consume, tmp_path)
    assert {"jsonrpc": "2.0", "id": 9, "result": {"outcome": outcome}} in t.sent


@pytest.mark.parametrize("method", ["fs/read_text_file", "fs/write_text_file", "terminal/create"])
def test_file_and_terminal_requests_get_method_not_found(tmp_path, method):
    async def turn(t, rid):
        await t.from_agent.put({"id": "x", "method": method, "params": {"sessionId": "S", "path": "/etc/hosts"}})

    async def consume(p):
        with pytest.raises(ProviderError, match="does not allow"):
            await drain(p)

    _, t = run_memory(turn, consume, tmp_path)
    answer = next(m for m in t.sent if m.get("id") == "x")
    assert answer["error"]["code"] == acp.METHOD_NOT_FOUND and "result" not in answer


def test_a_request_outside_any_session_is_refused(tmp_path):
    async def turn(t, rid):
        await t.from_agent.put({"id": "y", "method": "fs/read_text_file", "params": {"sessionId": "other"}})
        await t.from_agent.put(say("wait 1\n"))
        await t.from_agent.put({"id": rid, "result": {"stopReason": "end_turn"}})

    chunks, t = run_memory(turn, drain, tmp_path)
    assert chunks == ["wait 1\n"]
    assert next(m for m in t.sent if m.get("id") == "y")["error"]["code"] == acp.METHOD_NOT_FOUND


def test_stopping_mid_turn_cancels_the_agent(tmp_path):
    """Esc twice cancels the brain's task while the agent is still writing."""

    async def turn(t, rid):
        await t.from_agent.put(say("press cmd+t\n"))

    async def consume(p):
        gen = p.stream(MSGS)
        first = await gen.__anext__()
        task = asyncio.ensure_future(gen.__anext__())
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.05)
        return first

    first, t = run_memory(turn, consume, tmp_path)
    assert first == "press cmd+t\n"
    assert any(m.get("method") == "session/cancel" for m in t.sent)


def test_a_stopped_turns_late_updates_never_reach_the_next_turn(tmp_path):
    """Turn s1 is stopped after its first line; the agent's late s1 text then
    arrives during turn s2, before s2's own text. Only s2's text is planned."""

    def chunk(sid, text):
        return {
            "method": "session/update",
            "params": {
                "sessionId": sid,
                "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}},
            },
        }

    async def go():
        t = MemoryTransport()

        async def agent_side():
            sessions = 0
            while True:
                msg = await t.to_agent.get()
                m, rid = msg.get("method"), msg.get("id")
                if m == "initialize":
                    await t.from_agent.put({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": CAPS}})
                elif m == "session/new":
                    sessions += 1
                    await t.from_agent.put({"id": rid, "result": {"sessionId": f"s{sessions}"}})
                elif m == "session/prompt" and msg["params"]["sessionId"] == "s1":
                    await t.from_agent.put(chunk("s1", "press cmd+t\n"))  # then never answers
                elif m == "session/prompt":
                    await t.from_agent.put(chunk("s1", 'type "late from s1"\n'))
                    await t.from_agent.put(chunk("s2", 'done "ok"\n'))
                    await t.from_agent.put({"id": rid, "result": {"stopReason": "end_turn"}})
                elif m in ("session/close", "session/delete"):
                    await t.from_agent.put({"id": rid, "result": {}})

        peer = asyncio.create_task(agent_side())
        p = acp.AcpProvider("mem", argv=["/bin/agent"], workdir=str(tmp_path / "w"), transport_factory=lambda a, c: t)
        try:
            gen = p.stream(MSGS)
            first = await gen.__anext__()
            await gen.aclose()  # stopped: Esc twice, or a new request
            second = [c async for c in p.stream(MSGS)]
            await asyncio.sleep(0.05)
            return first, second, t.sent
        finally:
            peer.cancel()
            await acp.close_all()

    first, second, sent = asyncio.run(go())
    assert first == "press cmd+t\n"
    assert second == ['done "ok"\n']
    assert {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "s1"}} in sent


@pytest.mark.parametrize(
    "result, match",
    [
        ({"stopReason": "refusal"}, "refused"),
        ({"stopReason": "cancelled"}, "cancelled the turn"),
    ],
)
def test_refused_and_cancelled_turns_fail(tmp_path, result, match):
    async def turn(t, rid):
        await t.from_agent.put({"id": rid, "result": result})

    async def consume(p):
        with pytest.raises(ProviderError, match=match):
            await drain(p)

    run_memory(turn, consume, tmp_path)


def test_a_prompt_error_is_reported(tmp_path):
    async def turn(t, rid):
        await t.from_agent.put({"id": rid, "error": {"code": -32603, "message": "rate limited"}})

    async def consume(p):
        with pytest.raises(ProviderError, match="session/prompt failed: rate limited"):
            await drain(p)

    run_memory(turn, consume, tmp_path)


def test_an_agent_without_image_support_is_refused_before_any_session(tmp_path):
    async def turn(t, rid):
        await t.from_agent.put({"id": rid, "result": {"stopReason": "end_turn"}})

    async def consume(p):
        with pytest.raises(ProviderError, match="does not accept images"):
            await drain(p)
        return await drain(p, images=())  # text-only turns still work

    caps = {"promptCapabilities": {"image": False}}
    chunks, t = run_memory(turn, consume, tmp_path, caps=caps)
    assert chunks == []
    assert sum(1 for m in t.sent if m.get("method") == "session/new") == 1  # only the text-only turn
    assert not any(m.get("method") in ("session/close", "session/delete") for m in t.sent)  # not advertised


# ---------------------------------------------------------------- the stub process
def test_stub_round_trip_streams_lines_with_a_trimmed_environment(agent, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    p = provider_for(agent)
    assert collect(p) == 'press cmd+t\ndone "opened a new Safari tab"\n'
    assert (p.timing.input_tokens, p.timing.output_tokens) == (900, 20)
    start = next(e for e in agent.entries() if "argv" in e)
    assert start["argv"] == ["--acp"]
    assert not {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"} & set(start["env"])  # no API keys reach the agent
    workdir = agent.home / "data" / "acp-workdir"
    assert Path(start["cwd"]).resolve() == workdir.resolve()  # an empty folder, not the user's project
    assert oct(workdir.stat().st_mode & 0o777) == "0o700"
    assert not list(workdir.iterdir())
    assert sent_methods(agent) == ["initialize", "session/new", "session/prompt", "session/close", "session/delete"]


def test_one_agent_process_serves_many_turns(agent):
    p = provider_for(agent)

    async def go():
        try:
            return ["".join([c async for c in p.stream(MSGS, images=[FRAME])]) for _ in range(3)]
        finally:
            await acp.close_all()

    assert len(set(asyncio.run(go()))) == 1
    assert sum(1 for e in agent.entries() if "argv" in e) == 1
    assert sent_methods(agent).count("session/new") == 3  # a fresh session per turn


@pytest.mark.parametrize(
    "mode, match",
    [
        ("tool", r"started a tool \(Run ls\)"),
        ("permission", "asked for session/request_permission"),
        ("fs", "asked for fs/read_text_file"),
        ("refusal", "refused"),
        ("exit", "stopped mid-turn"),
        ("no-image", "does not accept images"),
        ("auth", "needs you to sign in"),
        ("old-protocol", "speaks ACP version 2"),
    ],
)
def test_stub_failures_fail_closed_with_plain_words(agent, mode, match):
    agent.mode(mode)
    with pytest.raises(ProviderError, match=match):
        collect(provider_for(agent))


def test_stub_tool_and_permission_are_cancelled_on_the_wire(agent):
    for mode in ("tool", "permission"):
        agent.mode(mode)
        p = provider_for(agent)

        async def go(p=p):
            try:
                with pytest.raises(ProviderError):
                    async for _ in p.stream(MSGS, images=[FRAME]):
                        pass
                await asyncio.sleep(0.3)
            finally:
                await acp.close_all()

        asyncio.run(go())
    sent = [e["in"] for e in agent.entries() if "in" in e]
    answers = [m for m in sent if m.get("id") == "agent-1"]
    assert answers == [
        {"jsonrpc": "2.0", "id": "agent-1", "result": {"outcome": {"outcome": "selected", "optionId": "no"}}}
    ]
    assert [m.get("method") for m in sent].count("session/cancel") == 2


def test_a_hung_turn_times_out_and_is_cancelled(agent):
    agent.mode("hang")
    p = provider_for(agent, turn_timeout_s=0.5)

    async def go():
        try:
            with pytest.raises(ProviderError, match="longer than"):
                async for _ in p.stream(MSGS, images=[FRAME]):
                    pass
            await asyncio.sleep(0.3)
        finally:
            await acp.close_all()

    asyncio.run(go())
    assert "session/cancel" in sent_methods(agent)


# ------------------------------------------------- end to end: brain -> dry-run action
def jpeg_frame(seq=1):
    buf = BytesIO()
    Image.new("RGB", (1280, 800), "white").save(buf, "JPEG")
    return HEADER.pack(1, 0.5, seq) + buf.getvalue()


async def send(ws, kind, **data):
    await ws.send(json.dumps(dict(type=kind, data=data)))


def test_open_a_new_safari_tab_reaches_a_dry_run_action_on_fixture_app(agent):
    """Text task -> Freefall brain -> acp: provider -> stub ACP agent -> agent
    text -> safety gate -> dry-run command for the FixtureApp client,
    acknowledged, task done."""
    cfg = config_for(agent, decider="local")

    async def run():
        hub = Hub(cfg)
        events = []
        try:
            with TemporaryDirectory(dir="/tmp") as tmp:
                async with (
                    unix_serve(hub.websocket, tmp + "/ws"),
                    unix_connect(tmp + "/ws", uri="ws://localhost/v1/session") as ws,
                ):
                    await send(
                        ws,
                        "session.create",
                        mode="dry-run",
                        modes=["dry-run", "background", "drive"],
                        target_app="FixtureApp",
                    )
                    await ws.send(jpeg_frame())
                    await send(ws, "input.text.append", text="open a new Safari tab")
                    async with asyncio.timeout(15):
                        while True:
                            ev = json.loads(await ws.recv())
                            events.append(ev)
                            d = ev["data"]
                            if ev["type"] == "computer.commands":
                                for c in d["cmds"]:
                                    await send(
                                        ws,
                                        "computer.command.results",
                                        results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                                    )
                            elif ev["type"] == "error":
                                raise AssertionError(d)
                            elif ev["type"] == "task.updated" and d.get("state") in ("done", "stopped", "failed"):
                                break
        finally:
            await acp.close_all()
        return events

    events = asyncio.run(run())
    final = [e["data"] for e in events if e["type"] == "task.updated"][-1]
    assert final["state"] == "done", final
    cmds = [c for e in events if e["type"] == "computer.commands" for c in e["data"]["cmds"]]
    assert [c["line"] for c in cmds] == ["press cmd+t", 'done "opened a new Safari tab"']
    safety = [e["data"] for e in events if e["type"] == "computer.safety.finished"]
    assert safety and all(s["outcome"] == "allow" for s in safety)  # the same gate as every provider
    prompt = next(e["in"] for e in agent.entries() if e.get("in", {}).get("method") == "session/prompt")
    kinds = [b["type"] for b in prompt["params"]["prompt"]]
    assert kinds[0] == "image" and kinds[-2:] == ["text", "text"]  # the screen went along, as an inline image
