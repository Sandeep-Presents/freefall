#!/usr/bin/env python3
"""Render the per-provider hourly cost table from scripts/cost_data.json.

One stated workload, published unit prices; each row keeps its source and
the date the price was checked. `--format markdown` prints the table used
in docs/cost/index.html (pasted between the markers there) and in the PR.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

DATA = Path(__file__).with_name("cost_data.json")


def hourly(row: dict, w: dict) -> float:
    """Planner dollars for the workload: turns times input + output tokens."""
    in_tok = w["input_text_tokens_per_turn"] + w["image_tokens_per_turn"]
    return w["turns_per_hour"] * (in_tok * row["input_per_mtok"] + w["output_tokens_per_turn"] * row["output_per_mtok"]) / 1e6


def extras(w: dict, x: dict) -> float:
    """Shared extras: the default decider and the default speech model."""
    decider = w["decider_checks_per_hour"] * (w["decider_input_tokens"] * x["decider_input_per_mtok"] + w["decider_output_tokens"] * x["decider_output_per_mtok"]) / 1e6
    return decider + w["speech_minutes_per_hour"] * x["stt_per_minute"]


def render(data: dict, fmt: str) -> str:
    w, x = data["workload"], data["extras"]
    extra = extras(w, x)
    lines = []
    if fmt == "markdown":
        lines.append("| Provider | Model | Planner $/hour | With decider + speech | Price source (checked) |")
        lines.append("|---|---|---|---|---|")
        for m in data["models"]:
            total = hourly(m, w)
            cell = f"[price]({m['source']}) ({m['checked']})"
            note = f" — {m['note']}" if m.get("note") else ""
            lines.append(f"| {m['provider']} | `{m['model']}` | ${total:.2f} | ${total + extra:.2f}{note} | {cell} |")
    else:
        for m in data["models"]:
            total = hourly(m, w)
            note = f" {m['note']}" if m.get("note") else ""
            lines.append(
                f'      <tr><th>{m["provider"]}</th><td><code>{m["model"]}</code></td>'
                f'<td>${total:.2f}</td><td>${total + extra:.2f}{note}</td>'
                f'<td><a href="{m["source"]}">price</a> ({m["checked"]})</td></tr>'
            )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--format", choices=["markdown", "html"], default="markdown")
    args = ap.parse_args()
    data = json.loads(args.data.read_text())
    print(render(data, args.format))


if __name__ == "__main__":
    main()
