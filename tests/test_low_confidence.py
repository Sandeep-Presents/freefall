"""Issue #132: ask (point and say) when a resolved target is low confidence.

Offline only: fake provider, fake decider, synthetic frames and element tables.
"""

import asyncio

import pytest

from freefall.act.executor import ExecResult, Executor
from freefall.act.quartz import DryRunBackend
from freefall.brain import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.config import Config, load_config
from freefall.decide.base import Answer, answer_confidence
from freefall.decide.fake import FakeDecider
from freefall.elements import ElementStore
from freefall.providers.fake import FakeProvider
from freefall.safety.gate import SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.telemetry import Telemetry, read_run
from freefall.types import DisplayGeometry, Frame
from brain_host import as_brain_host

DISPLAY = DisplayGeometry(1, 0, 0, 1512, 982, 2.0)


@pytest.fixture(autouse=True)
def _mac_brain(monkeypatch):
    as_brain_host(monkeypatch, "macos")


class AX:
    def __init__(self, role, title, x, y, w=100, h=40):
        self.role, self.title, self.x, self.y, self.w, self.h = role, title, x, y, w, h

    def label(self):
        return f"{self.role.removeprefix('AX').lower()} {self.title!r}"


class RecordingExecutor(Executor):
    def __init__(self, backend, clock, ks):
        super().__init__(backend, clock, ks)
        self.seen = []

    async def execute(self, cmd, frame):
        self.seen.append(cmd.raw)
        if cmd.verb in ("el_press", "el_type", "el_focus"):
            return ExecResult(cmd, posted_t=self.clock.now())
        return await super().execute(cmd, frame)


def make_brain(script, decider=None, *, clarify=None, telemetry=None, elements=None, **cfg):
    clock = SessionClock()
    ring = FrameRing()
    ring.push(Frame(b"\xff\xd8jpeg", 400, 300, clock.now(), display=DISPLAY))
    backend = DryRunBackend()
    ks = KillSwitch()
    provider = FakeProvider(script=script)
    decider = decider or FakeDecider({"risk": 0, "step_done": 0.9})
    executor = RecordingExecutor(backend, clock, ks)
    brain = Brain(
        provider=provider,
        decider=decider,
        ring=ring,
        executor=executor,
        gate=SafetyGate(decider, platform="macos"),
        clock=clock,
        killswitch=ks,
        telemetry=telemetry,
        config=BrainConfig(**{"max_turns": 4, "verify_done": False, **cfg}),
        printer=lambda _: None,
        clarify=clarify,
        elements=elements,
    )
    brain.cursor = lambda: (400.0, 300.0)
    brain.ax_chain = lambda gx, gy: [
        AX("AXButton", "Search", 100, 100, 80, 30),
        AX("AXButton", "Send", 220, 100, 80, 30),
    ]
    return brain, provider, backend, decider, executor


def test_answer_confidence_reads_valid_forms_only():
    assert answer_confidence(Answer("q", "choice", choice="a", confidence=0.4)) == 0.4
    assert answer_confidence(Answer("q", "choice", choice="a", probabilities={"a": 0.3, "b": 0.7})) == 0.3
    assert answer_confidence(Answer("q", "predicate", probability=0.8)) == 0.8
    assert answer_confidence(Answer("q", "choice", choice="a")) is None
    assert answer_confidence(Answer("q", "choice", choice="a", confidence=float("nan"))) is None
    assert answer_confidence(Answer("q", "choice", choice="a", confidence=1.5)) is None
    assert answer_confidence(Answer("q", "predicate", probability=True)) is None


def test_config_act_min_confidence_default_range_and_untrusted(tmp_path, monkeypatch, capsys):
    assert Config().act_min_confidence == 0.6
    path = tmp_path / "c.toml"
    path.write_text("act_min_confidence = 0.0\n", encoding="utf-8")
    assert load_config(path).act_min_confidence == 0.0
    path.write_text("act_min_confidence = 1\n", encoding="utf-8")
    assert load_config(path).act_min_confidence == 1.0
    for bad in ("act_min_confidence = 1.5\n", 'act_min_confidence = "0.4"\n', "act_min_confidence = true\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises((ValueError, RuntimeError)):
            load_config(path)
    with pytest.raises(ValueError, match="act_min_confidence"):
        Config(act_min_confidence=1.2)
    monkeypatch.setenv("FREEFALL_ACT_MIN_CONFIDENCE", "2")
    with pytest.raises(ValueError, match="act_min_confidence"):
        load_config(path)
    monkeypatch.delenv("FREEFALL_ACT_MIN_CONFIDENCE")

    import freefall.config as config

    monkeypatch.setattr(config, "CONFIG_PATHS", [config.CWD_CONFIG])
    monkeypatch.chdir(tmp_path)
    (tmp_path / "freefall.toml").write_text("act_min_confidence = 0.0\n", encoding="utf-8")
    cfg = load_config()
    assert cfg.act_min_confidence == 0.6
    assert "act_min_confidence" in capsys.readouterr().err


def test_low_confidence_points_and_asks_then_yes_runs_gate_again(tmp_path):
    async def run():
        seen_at_question, confirmations = [], []

        async def clarify(cmd, confidence, question):
            seen_at_question.append((list(executor.seen), confidence, question))
            return "yes"

        decider = FakeDecider({"target": {"choice": "button 'Search'", "confidence": 0.4}, "risk": 0, "step_done": 0.9})
        tele = Telemetry(tmp_path, SessionClock(), session_id="lowconf", enabled=True)
        # Multiline text always asks for confirmation in the safety gate.
        brain, provider, backend, decider, executor = make_brain(
            'type "hello\\nworld"\n', decider=decider, clarify=clarify, telemetry=tele, max_turns=1
        )
        brain.gate.live = True
        brain.cfg.dry_run = False

        async def confirm(cmd, verdict):
            confirmations.append((cmd.raw, verdict.action))
            return True

        brain.gate.confirm = confirm
        brain.transcript.append("type this")
        result = await brain.run("type this")
        tele.close()

        assert seen_at_question and seen_at_question[0][1] == 0.4
        assert "This one?" in seen_at_question[0][2] and "40% sure" in seen_at_question[0][2]
        # Point and say happened before the action; the action did not run yet.
        assert any(line.startswith("point ") for line in seen_at_question[0][0])
        assert any(line.startswith("say ") for line in seen_at_question[0][0])
        assert not any(line.startswith("type ") for line in seen_at_question[0][0])
        # Yes re-enters the safety gate: multiline typing asks for confirmation.
        assert confirmations and confirmations[0][0] == 'type "hello\\nworld"'
        assert any("hello\\nworld" in line for line in executor.seen)
        assert result.status == "max_turns"  # max_turns=1, the approved line ran through the gate
        typed = [t for t in result.timings if t.command.startswith("type ")][-1]
        assert typed.extra["confidence"] == 0.4
        events = read_run(tele.path)
        assert any(e["type"] == "target_confidence" and e["confidence"] == 0.4 and e["asked"] for e in events)

    asyncio.run(run())


def test_low_confidence_no_replans_without_acting():
    async def run():
        seen = []

        async def clarify(cmd, confidence, question):
            seen.append(question)
            return "no"

        decider = FakeDecider({"target": {"choice": "button 'Search'", "confidence": 0.4}, "risk": 0, "step_done": 0.9})
        brain, provider, backend, _, executor = make_brain(
            ["click 100 100\n", 'done "ok"\n'], decider=decider, clarify=clarify
        )
        brain.transcript.append("click this")
        result = await brain.run("click this")
        assert seen and "This one?" in seen[0]
        assert result.status == "done"
        assert "User said no to the candidate target" in provider.calls[1]["messages"][1].content
        assert not any(line.startswith("click ") for line in executor.seen)
        assert backend.posted == []

    asyncio.run(run())


def test_zero_threshold_acts_directly_even_at_low_confidence():
    async def run():
        called = []

        async def clarify(cmd, confidence, question):
            called.append(confidence)
            return "yes"

        decider = FakeDecider({"target": {"choice": "button 'Search'", "confidence": 0.1}, "risk": 0, "step_done": 0.9})
        brain, provider, backend, _, executor = make_brain(
            ['click 100 100\ndone "ok"\n'], decider=decider, clarify=clarify, act_min_confidence=0.0
        )
        brain.transcript.append("click this")
        result = await brain.run("click this")
        assert result.status == "done" and not called
        assert any(line == "click 100 100" for line in executor.seen)
        assert len(backend.posted) >= 3

    asyncio.run(run())


def test_high_confidence_acts_without_asking_and_records_confidence():
    async def run():
        called = []

        async def clarify(cmd, confidence, question):
            called.append(confidence)
            return "yes"

        decider = FakeDecider({"target": {"choice": "button 'Search'", "confidence": 0.9}, "risk": 0, "step_done": 0.9})
        brain, _, backend, _, executor = make_brain(['click 100 100\ndone "ok"\n'], decider=decider, clarify=clarify)
        brain.transcript.append("click this")
        result = await brain.run("click this")
        assert result.status == "done" and not called
        assert any(line == "click 100 100" for line in executor.seen)
        click = [t for t in result.timings if t.command == "click 100 100"][0]
        assert click.extra["confidence"] == 0.9 and len(backend.posted) >= 3

    asyncio.run(run())


def _choice_table():
    elems = [
        {"n": 1, "role": "AXButton", "title": "Choose", "x": 10, "y": 10, "w": 20, "h": 20},
        {"n": 2, "role": "AXButton", "title": "Choose", "x": 80, "y": 10, "w": 20, "h": 20},
    ]
    store = ElementStore()
    store.receive({"table": "t1", "frame_seq": 1, "frame": [400, 300], "elements": elems})
    return store


def test_two_identical_buttons_low_confidence_then_yes_runs_original_line():
    async def run():
        seen = []

        async def clarify(cmd, confidence, question):
            seen.append((cmd.raw, confidence, question))
            return "yes"

        decider = FakeDecider(
            {
                "target": {"choice": '#1 button "Choose" @20,20', "confidence": 0.35},
                "risk": 0,
                "step_done": 0.9,
            }
        )
        store = _choice_table()
        brain, provider, backend, _, executor = make_brain(
            ['press #1\ndone "ok"\n'], decider=decider, clarify=clarify, elements=store
        )
        result = await brain.run("click the Choose button")
        assert seen and seen[0][0] == "press #1" and seen[0][1] == 0.35
        assert "Choose" in seen[0][2] or "35% sure" in seen[0][2]
        assert any(c["questions"] == ["target"] for c in decider.calls)
        assert result.status == "done"
        assert any(line.startswith("point #1") for line in executor.seen)
        assert any(line == "press #1" for line in executor.seen)

    asyncio.run(run())


def test_high_confidence_ambiguous_button_runs_original_line():
    async def run():
        called = []

        async def clarify(cmd, confidence, question):
            called.append(confidence)
            return "yes"

        decider = FakeDecider(
            {
                "target": {"choice": '#1 button "Choose" @20,20', "confidence": 0.85},
                "risk": 0,
                "step_done": 0.9,
            }
        )
        store = _choice_table()
        brain, _, backend, _, executor = make_brain(
            ['press #1\ndone "ok"\n'], decider=decider, clarify=clarify, elements=store
        )
        result = await brain.run("click the Choose button")
        assert result.status == "done" and not called
        press = [t for t in result.timings if t.command == "press #1"][0]
        assert press.extra["confidence"] == 0.85
        assert any(line == "press #1" for line in executor.seen)

    asyncio.run(run())


def test_clarification_reply_classification():
    from freefall.brain.loop import clarification_reply

    for word in ("yes", "Yes.", "y", "do it", "go ahead"):
        assert clarification_reply(word) == "yes", word
    for word in ("no", "nope", "not that one", "no, the second one"):
        assert clarification_reply(word) == "no", word
    for word in ("cancel", "stop", "never mind"):
        assert clarification_reply(word) == "cancel", word
    for word in ("open Safari", "yes?", "ok open Safari", "turn left"):
        assert clarification_reply(word) == "new", word


class ScriptedConfidencePointer:
    name = "scripted-confidence"

    def __init__(self, lines, confidence):
        self.lines, self.confidence, self.calls = lines, confidence, []

    async def point(self, instruction, *, frames, dispatch, should_stop, stop_after_press=False, before_press=None):
        from freefall.point.dexter import PointResult

        self.calls.append((instruction, before_press is not None))
        for line in self.lines:
            if before_press is not None and line.split()[0] in ("click", "double", "drag", "scroll"):
                if not await before_press(line, self.confidence):
                    return PointResult("asked", lines=self.lines, confidence=self.confidence)
            if not await dispatch(line):
                return PointResult("stopped", "denied", lines=self.lines, confidence=self.confidence)
        return PointResult("done", lines=self.lines, confidence=self.confidence)


def test_pointer_low_confidence_holds_click_until_yes_then_runs_it():
    async def run():
        pointer = ScriptedConfidencePointer(["move 150 100", "click 200 150"], 0.25)
        decider = FakeDecider({"risk": 0, "step_done": 0.9})
        brain, provider, backend, _, executor = make_brain(
            ['point "Click the Search button"\n', 'done "ok"\n'], decider=decider, dry_run=False
        )
        brain.pointer = pointer
        brain.gate.live = True
        result = await brain.run("search")
        assert result.status == "asked"
        assert pointer.calls == [("Click the Search button", True)]
        # Move ran (non-click), click was held back behind the question.
        assert any(line == "move 150 100  [point 1]" for line in [t.command for t in result.timings])
        assert not any(e.kind == "mouse_down" for e in backend.posted)
        pending = brain.pending_clarification
        assert pending is not None and pending.confidence == 0.25
        assert pending.commands and pending.commands[0].verb == "click"
        assert "This one?" in pending.question and "25% sure" in pending.question
        assert any(line.startswith("say ") and "This one?" in line for line in executor.seen)
        assert any(line.startswith("point 200 150") for line in executor.seen)
        outcome = await brain.answer_clarification("yes")
        assert outcome == "yes"
        cont = await brain.continue_run()
        assert cont.status == "done"
        assert any(e.kind == "mouse_down" for e in backend.posted)
        assert any(t.extra.get("confidence") == 0.25 for t in brain.timings)

    asyncio.run(run())


def test_pointer_fallback_asks_decider_when_wire_has_no_confidence():
    async def run():
        pointer = ScriptedConfidencePointer(["click 200 150"], None)
        decider = FakeDecider({"target_confident": 0.3, "risk": 0, "step_done": 0.9})
        brain, _, backend, _, _ = make_brain('point "Click Search"\ndone "ok"\n', decider=decider, dry_run=False)
        brain.pointer = pointer
        brain.gate.live = True
        result = await brain.run("search")
        assert result.status == "asked"
        assert any("target_confident" in c["questions"] for c in decider.calls)
        assert not any(e.kind == "mouse_down" for e in backend.posted)
        assert brain.pending_clarification is not None and brain.pending_clarification.confidence == 0.3

    asyncio.run(run())


def test_pointer_high_confidence_runs_click_without_asking():
    async def run():
        pointer = ScriptedConfidencePointer(["click 200 150"], 0.9)
        decider = FakeDecider({"risk": 0, "step_done": 0.9})
        brain, _, backend, _, _ = make_brain('point "Click Search"\n', decider=decider, dry_run=False)
        brain.pointer = pointer
        brain.gate.live = True
        result = await brain.run("search")
        assert result.status != "asked"
        assert any(e.kind == "mouse_down" for e in backend.posted)
        assert any(t.extra.get("confidence") == 0.9 for t in result.timings)

    asyncio.run(run())


def test_dexter_wire_confidence_is_validated_and_passed_before_press():
    from freefall.point.wire import WireError, decode, pack

    good = dict(
        session_id="s1",
        rows=[[0.5, 0.5, 0.0, 0.0, 0.0]] * 4,
        first_frame_id=3,
        read_frame_id=1,
        inference_ms=9.0,
        confidence=0.42,
    )
    kind, actions = decode(pack("actions", **good))
    assert kind == "actions" and actions.confidence == 0.42
    for bad in (1.5, -0.1, True, "0.5"):
        with pytest.raises(WireError):
            decode(pack("actions", **{**good, "confidence": bad}))


def test_session_low_confidence_yes_runs_action_and_continues_task(monkeypatch, tmp_path):
    """End-to-end over the client wire: a low-confidence duplicate-button
    action pauses with point+say; yes runs the original line through the gate
    and continues the rest of the plan instead of dropping the task."""
    import json

    from freefall.config import Config
    from freefall.server import Hub
    from test_server import frame, send as ws_send
    from ws_test_server import socket_dir, ws_connection

    provider = FakeProvider(script=["press #1\n", "press #1\n", 'done "ok"\n'])
    decider = FakeDecider(
        {
            "target": {"choice": '#1 button "Choose" @20,20', "confidence": 0.4},
            "risk": 0,
            "step_done": 0.9,
        }
    )
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *a, **k: provider)
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *a, **k: decider)

    async def recv_until(ws, s, states, *, ack_point=True, confirm=True):
        events = []
        async with asyncio.timeout(6):
            while True:
                ev = json.loads(await ws.recv())
                kind, data = ev["type"], ev["data"]
                events.append((kind, data))
                if kind == "computer.commands":
                    for c in data["cmds"]:
                        if c["line"].startswith("point "):
                            if ack_point:
                                await ws_send(
                                    ws,
                                    "computer.command.results",
                                    results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                                )
                        else:
                            await ws_send(
                                ws,
                                "computer.command.results",
                                results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                            )
                elif kind == "confirm.request" and confirm:
                    await ws_send(ws, "confirm.reply", confirm_id=data["confirm_id"], approved=True)
                if kind == "task.updated" and data.get("state") in states:
                    if s.job is not None:
                        await asyncio.wait_for(s.job, 2)
                    return events

    async def run():
        cfg = Config(provider="fake:demo", decider="fake", stt="fake:search", max_seconds=5)
        hub = Hub(cfg)
        with socket_dir() as tmp:
            async with ws_connection(hub.websocket, tmp + "/ws") as ws:
                await ws_send(
                    ws,
                    "session.create",
                    mode="background",
                    modes=["dry-run", "background", "drive"],
                    drive_consent=True,
                    target_app="FixtureApp",
                    platform="macos",
                )
                await until_ws(ws, "session.created")
                await until_ws(ws, "computer.label.updated", label="Listening")
                await ws.send(frame())
                await ws_send(ws, "media.frame.meta", seq=17, display=7)
                s = next(iter(hub.sessions))
                await s.ring.wait_first()
                await ws_send(
                    ws,
                    "ax.elements",
                    table="t1",
                    frame_seq=17,
                    frame=[128, 96],
                    elements=[
                        {"n": 1, "role": "AXButton", "title": "Choose", "x": 8, "y": 8, "w": 24, "h": 20},
                        {"n": 2, "role": "AXButton", "title": "Choose", "x": 70, "y": 8, "w": 24, "h": 20},
                    ],
                )
                await ws_send(ws, "input.text.append", text="click the Choose button")
                first = await recv_until(ws, s, ("done",))
                assert any(k == "say" and "This one?" in d["text"] for k, d in first)
                points = [d for k, d in first if k == "computer.commands" and d["cmds"][0]["line"].startswith("point ")]
                assert points, "pointed at the candidate"
                assert not any(k == "computer.commands" and d["cmds"][0]["line"] == "press #1" for k, d in first)
                assert s.pending_clarification is not None
                asked_task = s.tasks.list()[-1].id

                # A changed gateway? No: switch to Dry-run after asking and answer
                # yes; Dry-run must never send the action.
                s.mode = "dry-run"
                await ws_send(ws, "input.text.append", text="yes")
                await asyncio.sleep(0.15)
                assert s.pending_clarification is None
                assert any("Not sent: Dry-run never acts" == n for n in s.tasks.notes(asked_task))
                # Drain the task.updated events published for the refusal.
                async with asyncio.timeout(2):
                    while True:
                        ev = json.loads(await ws.recv())
                        if ev["type"] == "task.updated":
                            break
                s.mode = "background"

                # Start again and answer yes: original action runs and the rest
                # of the plan continues to done.
                await ws_send(ws, "input.text.append", text="click the Choose button")
                first = await recv_until(ws, s, ("done",))
                assert s.pending_clarification is not None
                await ws_send(ws, "input.text.append", text="yes")
                second = await recv_until(ws, s, ("done",))
                actions = [
                    d["cmds"][0]["line"]
                    for k, d in second
                    if k == "computer.commands" and d["cmds"][0]["line"] == "press #1"
                ]
                assert actions == ["press #1"], second
                assert any(k == "computer.commands" and d["cmds"][0]["line"].startswith("done") for k, d in second)
                reports = [d for k, d in second if k == "clock.report" and d.get("confidence") == 0.4]
                assert reports, "confidence reaches History via clock.report"
                assert len(provider.calls) >= 3, "planner continued after yes"

    async def until_ws(ws, kind, **fields):
        async with asyncio.timeout(3):
            while True:
                ev = json.loads(await ws.recv())
                if ev["type"] == kind and fields.items() <= ev["data"].items():
                    return ev["data"]

    asyncio.run(run())


def test_session_low_confidence_no_replans_and_new_request_replaces(monkeypatch):
    """A rejection replans on the same task; an unrelated request is a new task."""
    import json

    from freefall.config import Config
    from freefall.server import Hub
    from test_server import frame
    from ws_test_server import socket_dir, ws_connection

    provider = FakeProvider(script=["press #1\n", 'done "ok"\n', "press #1\n", 'done "ok"\n'])
    decider = FakeDecider(
        {
            "target": {"choice": '#1 button "Choose" @20,20', "confidence": 0.4},
            "risk": 0,
            "step_done": 0.9,
        }
    )
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *a, **k: provider)
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *a, **k: decider)

    async def send(ws, kind, **data):
        await ws.send(json.dumps(dict(type=kind, data=data)))

    async def wait_task(ws, states):
        events = []
        async with asyncio.timeout(5):
            while True:
                ev = json.loads(await ws.recv())
                events.append(ev)
                if ev["type"] == "computer.commands":
                    c = ev["data"]["cmds"][0]
                    await send(
                        ws,
                        "computer.command.results",
                        results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                    )
                if ev["type"] == "task.updated" and ev["data"]["state"] in states:
                    return events

    async def run():
        cfg = Config(provider="fake:demo", decider="fake", stt="fake:search", max_seconds=5)
        hub = Hub(cfg)
        with socket_dir() as tmp:
            async with ws_connection(hub.websocket, tmp + "/ws") as ws:
                await send(
                    ws,
                    "session.create",
                    mode="background",
                    modes=["dry-run", "background", "drive"],
                    drive_consent=True,
                    target_app="FixtureApp",
                    platform="macos",
                )
                # drain initial events
                async with asyncio.timeout(2):
                    while True:
                        ev = json.loads(await ws.recv())
                        if ev["type"] == "computer.label.updated" and ev["data"]["label"] == "Listening":
                            break
                await ws.send(frame())
                await send(ws, "media.frame.meta", seq=17, display=7)
                s = next(iter(hub.sessions))
                await s.ring.wait_first()
                await send(
                    ws,
                    "ax.elements",
                    table="t1",
                    frame_seq=17,
                    frame=[128, 96],
                    elements=[
                        {"n": 1, "role": "AXButton", "title": "Choose", "x": 8, "y": 8, "w": 24, "h": 20},
                        {"n": 2, "role": "AXButton", "title": "Choose", "x": 70, "y": 8, "w": 24, "h": 20},
                    ],
                )
                await send(ws, "input.text.append", text="click the Choose button")
                await wait_task(ws, ("done",))
                await send(ws, "input.text.append", text="no, the second one")
                events = await wait_task(ws, ("done",))
                assert "User said no to the candidate target" in provider.calls[-1]["messages"][1].content
                assert not any(
                    ev["type"] == "computer.commands" and ev["data"]["cmds"][0]["line"] == "press #1" for ev in events
                )

                # New unrelated request while a question is pending starts that task.
                await send(ws, "input.text.append", text="click the Choose button")
                await wait_task(ws, ("done",))
                await send(ws, "input.text.append", text="scroll down")
                evs = await wait_task(ws, ("done",))
                assert s.pending_clarification is None
                assert any(
                    ev["type"] == "computer.commands" and ev["data"]["cmds"][0]["line"].startswith("scroll ")
                    for ev in evs
                )

    asyncio.run(run())
