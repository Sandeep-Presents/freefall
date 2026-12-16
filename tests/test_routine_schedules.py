"""Schedule validation and due/missed/waiting decisions (#140). Pure: the
tests inject datetimes; no clock, screen, model or network is involved."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from freefall.tasks.schedules import GRACE_MINUTES, Schedule, read_schedules

BERLIN = ZoneInfo("Europe/Berlin")  # CET/CEST, like the maintainer's Mac
MONDAY_0859 = datetime(2026, 12, 14, 8, 59, tzinfo=BERLIN)  # a Monday


def monday_schedule(**over):
    row = dict(routine="weekly report", time="09:00", days=[0])
    row.update(over)
    return Schedule.read(row)


def test_payload_round_trip_and_first_run_defaults_to_dry_run():
    s = Schedule.read({"routine": "Weekly  Report", "time": "09:00", "days": [2, 0]})
    assert s.routine == "weekly report"  # same key as routines.catalog
    assert s.days == (0, 2)
    assert s.paused is False and s.first_run_dry_run is True
    assert Schedule.read(s.payload()) == s


@pytest.mark.parametrize(
    "row",
    [
        {"routine": "x", "time": "9:00", "days": [0]},  # needs HH:MM
        {"routine": "x", "time": "24:00", "days": [0]},
        {"routine": "x", "time": "09:60", "days": [0]},
        {"routine": "x", "time": "09:00", "days": []},
        {"routine": "x", "time": "09:00", "days": [7]},
        {"routine": "x", "time": "09:00", "days": [-1]},
        {"routine": "x", "time": "09:00", "days": [True]},  # bool is not a day
        {"routine": "x", "time": "09:00", "days": [0], "paused": "no"},
        {"routine": "x", "time": "09:00", "days": [0], "surprise": 1},
        {"routine": "", "time": "09:00", "days": [0]},
        {"time": "09:00", "days": [0]},  # routine is required
        "not a dict",
    ],
)
def test_invalid_schedules_are_refused(row):
    with pytest.raises(ValueError):
        Schedule.read(row)


def test_due_waiting_missed_and_paused():
    s = monday_schedule()
    assert s.due(MONDAY_0859) == "waiting"
    assert s.due(MONDAY_0859 + timedelta(minutes=1)) == "due"  # 09:00
    assert s.due(MONDAY_0859 + timedelta(minutes=1 + GRACE_MINUTES)) == "due"
    assert s.due(MONDAY_0859 + timedelta(minutes=2 + GRACE_MINUTES)) == "missed"
    tuesday = MONDAY_0859 + timedelta(days=1)
    assert s.due(tuesday.replace(hour=9, minute=0)) == "waiting"  # not a scheduled day
    assert monday_schedule(paused=True).due(MONDAY_0859 + timedelta(minutes=1)) == "paused"


def test_due_needs_an_aware_datetime():
    with pytest.raises(ValueError):
        monday_schedule().due(datetime(2026, 12, 14, 9, 0))


def test_local_wall_clock_across_dst():
    # 09:00 stays 09:00 local when CEST ends (last Sunday of October 2026).
    s = monday_schedule()
    saturday = datetime(2026, 10, 24, 12, 0, tzinfo=BERLIN)
    nxt = s.next_after(saturday)
    assert (nxt.hour, nxt.minute) == (9, 0)
    assert nxt.utcoffset() != saturday.utcoffset()  # the zone moved, the hour did not
    assert s.due(nxt) == "due"


def test_next_after_skips_unscheduled_days_and_paused():
    s = Schedule.read({"routine": "x", "time": "09:00", "days": [2]})  # Wednesdays
    nxt = s.next_after(MONDAY_0859)
    assert nxt.weekday() == 2 and (nxt.hour, nxt.minute) == (9, 0)
    # At the moment itself the next one is next week, not now.
    assert s.next_after(nxt).weekday() == 2
    assert monday_schedule(paused=True).next_after(MONDAY_0859) is None


def test_read_schedules_checks_the_catalog_and_duplicates():
    names = {"weekly report", "inbox zero"}
    rows = [
        {"routine": "weekly report", "time": "09:00", "days": [0]},
        {"routine": "INBOX ZERO", "time": "18:30", "days": [1, 3], "paused": True},
    ]
    schedules = read_schedules(rows, names)
    assert [s.routine for s in schedules] == ["weekly report", "inbox zero"]
    assert read_schedules(None, names) == ()
    with pytest.raises(ValueError, match="unknown routine"):
        read_schedules([{"routine": "nope", "time": "09:00", "days": [0]}], names)
    with pytest.raises(ValueError, match="duplicate"):
        read_schedules(rows + [rows[0]], names)
    with pytest.raises(ValueError):
        read_schedules(rows * 20, names)  # over MAX_SCHEDULES


def test_every_weekday_is_reachable():
    # 2026-12-14 is a Monday; each single-day schedule fires within a week.
    for weekday in range(7):
        s = Schedule.read({"routine": "x", "time": "07:15", "days": [weekday]})
        nxt = s.next_after(MONDAY_0859.replace(hour=0, minute=0))
        assert nxt.weekday() == weekday
