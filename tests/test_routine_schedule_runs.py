"""Scheduled routine runs through a real session (#140): due starts, first
run Dry-run, missed reported once, unattended confirmations default to no.
Synthetic frames and the fake decider only; no clock reads the system."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from freefall.decide.fake import FakeDecider
from test_protocol_spec import errors
from test_routine_steps import BUTTON, FIELD, SEND, search
from test_routines import App

BERLIN = ZoneInfo("Europe/Berlin")
MONDAY_0905 = datetime(2026, 12, 14, 9, 5, tzinfo=BERLIN)  # a Monday, in grace
MONDAY_0930 = datetime(2026, 12, 14, 9, 30, tzinfo=BERLIN)  # past grace


@asynccontextmanager
async def scheduled_app(tmp_path, monkeypatch, *, mode="background", schedules, approve=True, plan=None):
    """A session with one registered routine + schedules, no planner allowed."""
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: pytest.fail("no planner"))
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *_: FakeDecider({"step_done": 1.0}))
    client = App(tmp_path)
    client.approve = approve
    try:
        await client.session.create(
            dict(mode=mode, modes=[mode, "dry-run"], target_app="FixtureApp", capabilities=["routines"])
        )
        client.frame(FIELD, BUTTON, SEND)
        # Background replay waits for a newer frame after each step.
        client.after = lambda c: c.frame(FIELD, BUTTON, SEND)
        plan = plan or search().candidate("done").payload()
        await client.receive(
            "routines.set",
            routines=[dict(name="weekly report", plan=plan)],
            schedules=schedules,
        )
        # The Mac reports itself awake+unlocked (client.state #140 gate);
        # tests for the locked path override this afterwards.
        await client.receive("client.state", held=[], pointer={"x": 0, "y": 0}, awake=True, frontmost_app="FixtureApp")
        yield client
        for event in client.events:
            assert not errors(event), errors(event)
    finally:
        await client.session.close()


async def finish(client):
    await asyncio.wait_for(client.session.job, timeout=4)


def test_due_schedule_starts_a_first_run_in_dry_run(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path, monkeypatch, schedules=[dict(routine="weekly report", time="09:00", days=[0])]
        ) as client:
            started = await client.session.check_schedules(MONDAY_0905)
            assert started == ["weekly report"]
            await finish(client)
            updated = client.data("task.updated")
            assert updated[-1]["state"] == "done" and updated[-1]["origin"] == "scheduled"
            assert updated[-1]["title"] == "run weekly report"
            # First run is Dry-run: the client saw dry-run commands, posted none.
            assert client.commands and all(c.get("mode") == "dry-run" for c in client.commands)
            assert client.session.mode == "dry-run"
            # Consumed: a second check at the same moment starts nothing.
            assert await client.session.check_schedules(MONDAY_0905) == []

    asyncio.run(run())


def test_returning_schedule_runs_in_the_session_mode(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path,
            monkeypatch,
            schedules=[dict(routine="weekly report", time="09:00", days=[0], first_run_dry_run=False)],
        ) as client:
            assert await client.session.check_schedules(MONDAY_0905) == ["weekly report"]
            await finish(client)
            assert client.session.mode == "background"
            assert client.commands and all(c.get("mode") == "background" for c in client.commands)

    asyncio.run(run())


def test_missed_schedule_is_reported_once_and_never_run(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path, monkeypatch, schedules=[dict(routine="weekly report", time="09:00", days=[0])]
        ) as client:
            assert await client.session.check_schedules(MONDAY_0930) == []
            await client.session.check_schedules(MONDAY_0930 + timedelta(minutes=5))
            missed = [e for e in client.events if e["type"] == "error" and e["data"]["code"] == "schedule_missed"]
            assert len(missed) == 1 and "weekly report" in missed[0]["data"]["message"]
            assert not client.commands

    asyncio.run(run())


def test_paused_schedule_never_fires(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path,
            monkeypatch,
            schedules=[dict(routine="weekly report", time="09:00", days=[0], paused=True)],
        ) as client:
            assert await client.session.check_schedules(MONDAY_0905) == []
            assert await client.session.check_schedules(MONDAY_0930) == []
            assert not client.commands
            assert not [e for e in client.events if e["type"] == "error"]

    asyncio.run(run())


def test_schedule_for_unknown_routine_refuses_the_message(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(tmp_path, monkeypatch, schedules=[]) as client:
            with pytest.raises(ValueError):
                await client.receive(
                    "routines.set",
                    routines=[dict(name="weekly report", plan=search().candidate("done").payload())],
                    schedules=[dict(routine="nope", time="09:00", days=[0])],
                )

    asyncio.run(run())


def test_unattended_confirmation_times_out_to_no(tmp_path, monkeypatch):
    """A risky step in a scheduled run asks with a short countdown; silence
    (the test client never replies) means no, so nothing risky runs."""

    async def run():
        async with scheduled_app(
            tmp_path,
            monkeypatch,
            schedules=[dict(routine="weekly report", time="09:00", days=[0], first_run_dry_run=False)],
            approve=None,  # never reply to confirm.request
            plan=dict(
                request="Send this",
                target="FixtureApp",
                steps=[dict(action="press", role="AXButton", label="Send")],
            ),
        ) as client:
            # Shorten the unattended countdown so the test does not wait 15 s.

            orig_request = client.session.request

            async def fast_request(key, kind, timeout, **data):
                if kind == "confirm.request":
                    data["countdown_s"] = 1
                    timeout = 1
                return await orig_request(key, kind, timeout, **data)

            client.session.request = fast_request
            assert await client.session.check_schedules(MONDAY_0905) == ["weekly report"]
            await asyncio.wait_for(client.session.job, timeout=10)
            asks = client.data("confirm.request")
            assert asks and asks[0]["countdown_s"] == 1  # the unattended countdown
            # The send step was refused (no), so the routine did not complete it.
            assert client.session.unattended is False

    asyncio.run(run())


def test_schedules_check_wire_event_starts_a_due_run(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path, monkeypatch, schedules=[dict(routine="weekly report", time="09:00", days=[0])]
        ) as client:
            client.session.wall_now = lambda: MONDAY_0905
            await client.receive("schedules.check")
            await finish(client)
            assert client.data("task.updated")[-1]["origin"] == "scheduled"

    asyncio.run(run())


def test_locked_mac_defers_then_reports_missed(tmp_path, monkeypatch):
    async def run():
        async with scheduled_app(
            tmp_path, monkeypatch, schedules=[dict(routine="weekly report", time="09:00", days=[0])]
        ) as client:
            # Screen locked: client.state says not awake.
            await client.receive(
                "client.state", held=[], pointer={"x": 0, "y": 0}, awake=False, frontmost_app="FixtureApp"
            )
            assert await client.session.check_schedules(MONDAY_0905) == []  # deferred, inside grace
            assert not client.commands
            # Still locked past grace: reported missed once, never run late.
            assert await client.session.check_schedules(MONDAY_0930) == []
            missed = [e for e in client.events if e["type"] == "error" and e["data"]["code"] == "schedule_missed"]
            assert len(missed) == 1 and not client.commands

    asyncio.run(run())
