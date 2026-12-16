"""Multi-display frames, `dN` prefixes and per-display command dispatch."""

from __future__ import annotations

import asyncio

from freefall.brain.prompt import build_context
from freefall.capture.ring import FrameRing
from freefall.commands import Command, LineParser, Rejected
from freefall.providers.fake import FakeProvider
from freefall.types import DisplayGeometry, Frame
from test_elements import client
from test_server import frame, send, until


def disp(id=1, x=0, w=100, h=50, scale=1.0):
    return DisplayGeometry(display_id=id, x=x, y=0, width_pt=w, height_pt=h, scale=scale)


def fake_frame(seq, display_id, width=100, height=50, **meta):
    m = {"display": display_id, **meta}
    return Frame(b"jpeg", width, height, float(seq), seq=seq, display=disp(display_id), meta=m)


def test_ring_keeps_the_newest_frame_per_display():
    ring = FrameRing(8)
    ring.push(fake_frame(1, 1, display_index=1, pointer=True))
    ring.push(fake_frame(2, 2, display_index=2, pointer=False))
    ring.push(fake_frame(3, 1, display_index=1, pointer=True))
    ring.push(fake_frame(4, 2, display_index=2, pointer=False))
    latest = ring.latest_per_display()
    assert [(f.seq, f.meta["display"]) for f in latest] == [(3, 1), (4, 2)]
    assert ring.newest_for_display(1).seq == 3 and ring.newest_for_display(2).seq == 4
    assert ring.newest_for_display(9).seq == 4  # unknown display falls back to newest


def test_line_parser_accepts_display_prefix_and_checks_that_displays_size():
    p = LineParser(width=100, height=100, displays={1: (100, 100), 2: (200, 150)})
    out = p.feed('d2 click 150 120\nd1 click 50 60\nclick 10 20\nd2 done "both"\nd3 click 1 1\n')
    assert isinstance(out[0], Command) and out[0].verb == "click"
    assert (out[0].args["x"], out[0].args["y"], out[0].args["display"]) == (150, 120, 2)
    assert out[0].raw == "click 150 120" and out[0].as_written == "d2 click 150 120"
    assert out[1].args["display"] == 1 and out[2].args.get("display") is None
    assert out[3].verb == "done" and out[3].args["display"] == 2
    assert isinstance(out[4], Rejected) and "no display 3" in out[4].reason
    # A line that only looks like a prefix is prose, not a rejected command.
    assert LineParser(width=100, height=100).feed("d2 is a note\n") == []


def test_line_parser_grid_conversion_uses_the_selected_displays_size():
    p = LineParser(width=100, height=100, space="norm1000", displays={1: (100, 100), 2: (200, 150)})
    cmd, second = p.feed("d2 click 500 500\nd1 click 500 500\n")
    assert second.args["display"] == 1 and (second.args["x"], second.args["y"]) == (50, 50)
    assert (cmd.args["x"], cmd.args["y"]) == (100, 75) and cmd.args["display"] == 2
    assert cmd.as_written == "d2 click 500 500"


def test_context_labels_each_display_and_keeps_single_display_unchanged():
    f1 = fake_frame(1, 1, 100, 50, display_index=1, pointer=False)
    f2 = fake_frame(2, 2, 200, 100, display_index=2, pointer=True)
    kw = dict(task="copy the number", turn=1, max_turns=3, held="none", confirmed=[], feedback=[])
    single_a = build_context(frame=f1, **kw)
    single_b = build_context(frame=f1, displays=[f1], **kw)
    assert single_a == single_b and "Screenshots attached in this order" not in single_a
    assert "Screenshot: 100x50 px of display 1 (100x50 pt)" in single_a
    multi = build_context(frame=f2, displays=[f1, f2], **kw)
    assert "Screenshots attached in this order" in multi
    assert "Display 1: 100x50 px of display 1" in multi
    assert "Display 2: 200x100 px of display 2" in multi
    assert ", pointer is here" in multi
    assert "Prefix a command with d<N>" in multi and "commands use display 2" in multi


def test_multi_display_turn_sends_each_command_against_its_own_frame(monkeypatch):
    planner = FakeProvider(script=['d2 click 40 30\nd1 click 10 20\nclick 5 6\ndone "did both"\n'])
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)

    async def run():
        async with client(mode="dry-run", target=None, decider="fake") as (ws, s):
            # Display 1 (seq 17, pointer) and display 2 (seq 18, secondary).
            await send(
                ws,
                "media.frame.meta",
                seq=17,
                display=1,
                scale=1,
                changed_rect=[],
                display_index=1,
                display_count=2,
                pointer=True,
            )
            await ws.send(frame(18, "red"))
            await send(
                ws,
                "media.frame.meta",
                seq=18,
                display=2,
                scale=1,
                changed_rect=[],
                display_index=2,
                display_count=2,
                pointer=False,
            )
            await s.ring.wait_for(lambda f: f.seq == 18, 2)
            await asyncio.sleep(0.05)
            await send(ws, "input.text.append", text="copy the number from the other display")
            expected = [
                ("click 40 30", 18, 2),
                ("click 10 20", 17, 1),
                ("click 5 6", 17, 1),  # no prefix: pointer display
            ]
            for line, seq, display in expected:
                c = (await until(ws, "computer.commands"))["cmds"][0]
                assert (c["line"], c["frame_seq"], c["target"]["display"]) == (line, seq, display), c
                await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'done "did both"'
            await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
            await until(ws, "task.updated", state="done")
            call = planner.calls[0]
            assert call["images"] == 2
            context = call["messages"][1].content
            assert "Display 1:" in context and "Display 2:" in context and "pointer is here" in context
            assert "Prefix a command with d<N>" in context and "commands use display 1" in context

    asyncio.run(run())


def test_frame_meta_rejects_bad_display_metadata():
    async def run():
        async with client(mode="dry-run", target=None, decider="fake") as (ws, s):
            for bad in [
                dict(seq=17, display_index=0),
                dict(seq=17, display_count=17),
                dict(seq=17, pointer="yes"),
            ]:
                await send(ws, "media.frame.meta", **bad)
                ev = await until(ws, "error")
                assert ev["code"] == "bad_event"

    asyncio.run(run())
