"""What a task and a day cost, in USD.

Provider streams report input and output token counts (providers/base.py
StreamTiming); prices.json holds USD per 1M tokens per model. A model with
no row costs "unknown", never $0 — the run happened, we just cannot price
it. Local and subscription providers always cost $0:

- ollama, lmstudio, vllm, openai-compatible, whisper-local, fake: the model
  runs on the user's own hardware or a scripted replay.
- chatgpt: the user's ChatGPT plan, a flat subscription with no per-token
  charge.

Today's total lives in <data_dir>/spend.json so a brain restart does not
reset the daily cap. The file holds a date, the summed known spend and a
count of runs whose price was unknown.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .config import split_spec

# Specs whose runs are free of per-token charges (see module docstring).
FREE_VENDORS = {"ollama", "lmstudio", "vllm", "openai-compatible", "whisper-local", "fake", "chatgpt"}

_PRICES: dict | None = None


def prices() -> dict:
    """model -> {"in": $/1M, "out": $/1M} from the packaged price table."""
    global _PRICES
    if _PRICES is None:
        data = json.loads((Path(__file__).parent / "prices.json").read_text(encoding="utf-8"))
        _PRICES = data["models"]
    return _PRICES


def task_cost(provider_name: str, input_tokens: int, output_tokens: int) -> float | None:
    """USD for one run, or None when the model's price is unknown."""
    vendor, model = split_spec(provider_name)
    if vendor in FREE_VENDORS or (not input_tokens and not output_tokens):
        return 0.0
    p = prices().get(model)
    if p is None:
        return None
    return (input_tokens * p["in"] + output_tokens * p["out"]) / 1e6


def fmt(usd: float | None) -> str:
    """$0.03 for a known cost, 'unknown' otherwise."""
    if usd is None:
        return "unknown"
    return f"${usd:.2f}" if usd >= 0.005 else f"${usd:.4f}"


def today() -> str:
    return time.strftime("%Y-%m-%d")


class SpendLedger:
    """Today's spend in <data_dir>/spend.json (owner-only, like the brain log).

    `usd`: the summed cost of priced runs. `unknown`: runs whose model price
    is not in prices.json — they cannot be capped, so they are counted and
    shown rather than silently free.
    """

    def __init__(self, data_dir: str | Path, today: str | None = None) -> None:
        self.path = Path(data_dir) / "spend.json" if str(data_dir).strip() else None
        self._today = today or globals()["today"]()
        self.usd = 0.0
        self.unknown = 0
        if self.path is not None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if data.get("date") == self._today:
                self.usd = float(data.get("usd") or 0.0)
                self.unknown = int(data.get("unknown") or 0)

    def add(self, usd: float | None, today: str | None = None) -> None:
        """Record one finished run. `usd` None = the model's price is unknown."""
        day = today or self._today
        if day != self._today:
            self._today, self.usd, self.unknown = day, 0.0, 0
        if usd is None:
            self.unknown += 1
        else:
            self.usd += usd
        self._write()

    def over(self, cap: float) -> bool:
        """Priced spend at or past the daily cap (unknown spend cannot be capped)."""
        return cap > 0 and self.usd >= cap

    def summary(self, task_usd: float | None) -> dict:
        """The spend field of task.updated: this task and today so far."""
        return {
            "task_usd": task_usd,
            "day_usd": round(self.usd, 5),
            "day_unknown": self.unknown,
        }

    def _write(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"date": self._today, "usd": round(self.usd, 5), "unknown": self.unknown}, fh)
        os.replace(tmp, self.path)
