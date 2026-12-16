"""BENCHMARKS.md is rendered from the raw runs in benchmarks/ by
scripts/bench_report.py, so every number in it comes from a run file.
Exported with the public tree."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_report.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="needs scripts/bench_report.py")


@pytest.fixture(scope="module")
def report():
    sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("bench_report", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bench_report"] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("bench_report", None)
    sys.modules.pop("bench_speed", None)
    sys.path.remove(str(SCRIPT.parent))


def test_the_committed_page_is_what_the_raw_runs_render(report):
    assert (ROOT / "BENCHMARKS.md").read_text(encoding="utf-8") == report.render(), (
        "BENCHMARKS.md is stale: run make bench-report"
    )


def test_command_keeps_nondefault_timings(report):
    args = dict(stt_ms=10, ttft_ms=50.5, decide_ms=15, jitter=0, exec_ms=5, render_ms=20, ax_ms=12, timeout=6)
    words = report.command(args).split()
    for key, value in args.items():
        flag = "--" + key.replace("_", "-")
        assert float(words[words.index(flag) + 1]) == value


@pytest.mark.parametrize(("start", "busy"), [("111.375", "98.75"), ("1500", "100")])
def test_command_preserves_codex_and_busy_timings(report, start, busy):
    args = dict(planner="codex-stub", codex_start_ms=float(start), busy_screen=True, busy_ms=float(busy))
    words = report.command(args).split()
    assert words[words.index("--codex-start-ms") + 1] == start
    assert words[words.index("--busy-ms") + 1] == busy


def test_every_step_has_its_raw_run_and_every_run_is_shown(report):
    shown = {s.run for sec in report.SECTIONS for s in sec.steps}
    on_disk = {p.stem for p in report.RUNS.glob("*.json")}
    assert shown == on_disk
    for sec in report.SECTIONS:
        for step in sec.steps:
            assert step.vs is None or step.vs in shown


def test_the_prose_carries_no_number_of_its_own(report):
    """Numbers come from the run files only: the hand-written text (titles,
    what changed, section intros) has no digits."""
    for sec in report.SECTIONS:
        assert not re.search(r"\d", sec.title + sec.intro), sec.title
        for step in sec.steps:
            assert not re.search(r"\d", step.title + step.what), step.title


def test_a_run_file_change_shows_on_the_page(report, tmp_path):
    for p in report.RUNS.glob("*.json"):
        (tmp_path / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    data = json.loads((tmp_path / "speed-baseline.json").read_text(encoding="utf-8"))
    data["date"] = "1999-01-01"
    for r in data["results"]["search"]:
        r["action_ms"] = 1234
    (tmp_path / "speed-baseline.json").write_text(json.dumps(data), encoding="utf-8")
    page = report.render(tmp_path)
    assert "1999-01-01" in page and "| search | " in page and "1234 / 1234" in page
