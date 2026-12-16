"""docs/COSTS.md is rendered from scripts/cost_data.json by
scripts/cost_table.py, so every number in it comes from the data file."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cost_table.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="needs scripts/cost_table.py")

TWO_ROWS = {
    "checked": "2026-01-02",
    "workload": {
        "requests_per_hour": 10,
        "turns_per_request": 2,
        "frames_per_turn": 1,
        "image_tokens_per_frame": 900,
        "text_tokens_per_turn": 100,
        "output_tokens_per_turn": 50,
        "decider_checks_per_hour": 10,
        "decider_input_tokens": 1000,
        "decider_output_tokens": 100,
        "speech_minutes_per_hour": 5,
    },
    "decider": {"model": "fake:decider", "input_per_mtok": 1.0, "output_per_mtok": 2.0, "source": "https://d.test"},
    "speech": {"model": "fake:stt", "per_minute": 0.01, "source": "https://s.test"},
    "planners": [
        {"model": "fake:paid", "input_per_mtok": 2.0, "output_per_mtok": 10.0, "source": "https://p.test"},
        {"model": "fake:local", "input_per_mtok": 0.0, "output_per_mtok": 0.0, "source": "", "note": "Your hardware."},
    ],
}


@pytest.fixture(scope="module")
def cost_table():
    spec = importlib.util.spec_from_file_location("cost_table", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_hourly_cost_is_tokens_times_the_published_price(cost_table):
    paid, local = cost_table.hourly(TWO_ROWS)
    # 20 turns x 1,000 input tokens at $2 per million, 20 x 50 output tokens at $10 per million.
    assert paid["planner"] == pytest.approx(0.04 + 0.01)
    # 10 checks x 1,000 input tokens at $1 per million, 10 x 100 output tokens at $2 per million.
    assert paid["decider"] == pytest.approx(0.01 + 0.002)
    assert paid["speech"] == pytest.approx(0.05)
    assert paid["total"] == pytest.approx(0.112)
    assert local["planner"] == 0
    assert local["total"] == pytest.approx(0.062)


def test_more_frames_per_turn_cost_more(cost_table):
    two = json.loads(json.dumps(TWO_ROWS))
    two["workload"]["frames_per_turn"] = 2
    assert cost_table.hourly(two)[0]["planner"] == pytest.approx(20 * 1900 * 2.0 / 1e6 + 0.01)


def test_the_page_states_the_workload_each_source_and_the_date(cost_table):
    page = cost_table.render(TWO_ROWS)
    assert "10 requests in the hour, 2 planner turns each: 20 turns." in page
    assert "| `fake:paid` | $0.050 | $0.012 | $0.050 | **$0.112** | [price page](https://p.test) |" in page
    assert "| `fake:local` | $0 | $0.012 | $0.050 | **$0.062** | none |" in page
    assert "All prices were checked on 2026-01-02." in page
    assert "- `fake:local`: $0.00 in, $0.00 out per million tokens. Your hardware." in page


def test_check_passes_on_a_fresh_page_and_fails_on_a_stale_one(cost_table, tmp_path, capsys):
    data, out = tmp_path / "data.json", tmp_path / "COSTS.md"
    data.write_text(json.dumps(TWO_ROWS), encoding="utf-8")
    args = ["--data", str(data), "--out", str(out)]
    assert cost_table.main([*args, "--check"]) == 1
    assert not out.exists()
    assert cost_table.main(args) == 0
    assert cost_table.main([*args, "--check"]) == 0
    out.write_text(out.read_text(encoding="utf-8").replace("$0.112", "$9.999"), encoding="utf-8")
    assert cost_table.main([*args, "--check"]) == 1
    assert "stale" in capsys.readouterr().err


def test_the_committed_page_matches_the_data_file(cost_table):
    data = json.loads(cost_table.DATA.read_text(encoding="utf-8"))
    assert cost_table.OUT.read_text(encoding="utf-8") == cost_table.render(data)


def test_the_data_file_prices_the_default_models_with_a_source(cost_table):
    from freefall.config import Config

    data = json.loads(cost_table.DATA.read_text(encoding="utf-8"))
    cfg = Config()
    assert data["planners"][0]["model"] == cfg.provider
    assert data["decider"]["model"] == cfg.decider
    assert data["speech"]["model"] == cfg.stt
    assert data["workload"]["frames_per_turn"] == cfg.frames_per_turn
    for row in [data["decider"], data["speech"], *data["planners"]]:
        paid = row.get("input_per_mtok") or row.get("per_minute")
        assert not paid or row["source"].startswith("https://"), row["model"]
