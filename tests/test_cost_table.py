"""The cost table script computes hourly dollars from the data file."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import cost_table  # noqa: E402


def _two_row_data() -> dict:
    return {
        "workload": {
            "turns_per_hour": 60,
            "input_text_tokens_per_turn": 2500,
            "image_tokens_per_turn": 1000,
            "output_tokens_per_turn": 100,
            "decider_checks_per_hour": 120,
            "decider_input_tokens": 300,
            "decider_output_tokens": 30,
            "speech_minutes_per_hour": 10,
        },
        "extras": {
            "decider_input_per_mtok": 0.15,
            "decider_output_per_mtok": 0.60,
            "stt_per_minute": 0.003,
        },
        "models": [
            {"provider": "A", "model": "a:m1", "input_per_mtok": 1.0, "output_per_mtok": 2.0,
             "source": "https://a.example/price", "checked": "2026-01-01"},
            {"provider": "B", "model": "b:m2", "input_per_mtok": 0.0, "output_per_mtok": 0.0,
             "source": "https://b.example/price", "checked": "2026-01-01"},
        ],
    }


def test_two_rows_markdown():
    out = cost_table.render(_two_row_data(), "markdown")
    # planner: 60 * (3500 * 1.0 + 100 * 2.0) / 1e6 = $0.222; extras = $0.0376
    assert "$0.22" in out and "$0.26" in out
    assert "$0.00" in out and "$0.04" in out  # free row still pays the shared extras
    assert "a:m1" in out and "https://a.example/price" in out and "2026-01-01" in out


def test_two_rows_html():
    out = cost_table.render(_two_row_data(), "html")
    assert "<code>b:m2</code>" in out and "$0.22" in out


def test_shipped_data_file_is_consistent():
    data = json.loads((Path(cost_table.DATA)).read_text())
    for m in data["models"]:
        assert m["source"].startswith("https://") and m["checked"]
        assert m["input_per_mtok"] >= 0 and m["output_per_mtok"] >= 0
