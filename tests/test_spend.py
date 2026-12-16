"""Spend accounting (#152): price table, daily ledger, the cap, and the
spend field that rides task.updated. Offline only."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server.session import Session, SpendCapReached
from freefall.spend import SpendLedger, fmt, task_cost
from freefall.types import Frame


def test_known_models_cost_money_unknown_models_cost_unknown():
    assert task_cost("openai:gpt-6-luna", 10_000, 500) == pytest.approx(0.00125)
    assert task_cost("openrouter:google/gemini-3.1-flash-lite", 10_000, 500) == pytest.approx(0.00325)
    assert task_cost("gemini:gemini-3.1-flash-lite", 10_000, 500) == pytest.approx(0.00325)
    # Unpriced models show as unknown, never as free.
    assert task_cost("openai:gpt-99-unicorn", 10_000, 500) is None
    assert task_cost("deepseek:deepseek-flash", 10_000, 500) is None


def test_local_and_subscription_and_tokenless_runs_are_zero():
    for spec in ("ollama:qwen2.5vl:7b", "vllm:x", "lmstudio:x", "openai-compatible:group/vision",
                 "fake:demo", "chatgpt:"):
        assert task_cost(spec, 10_000, 500) == 0.0
    # Any provider that reported no tokens costs nothing to display.
    assert task_cost("openai:gpt-99-unicorn", 0, 0) == 0.0


def test_fmt_shows_money_or_unknown():
    assert fmt(0.031) == "$0.03"
    assert fmt(0.00012) == "$0.0001"
    assert fmt(None) == "unknown"


def test_ledger_persists_across_restarts_and_rolls_over(tmp_path):
    led = SpendLedger(tmp_path, today="2026-05-04")
    led.add(0.03)
    led.add(None)  # unpriced run: counted, not free
    led.add(0.41)
    data = json.loads((tmp_path / "spend.json").read_text())
    assert data == {"date": "2026-05-04", "usd": 0.44, "unknown": 1}
    # A new brain on the same day continues the same day.
    assert SpendLedger(tmp_path, today="2026-05-04").usd == pytest.approx(0.44)
    # The next day starts at zero.
    fresh = SpendLedger(tmp_path, today="2026-05-05")
    assert fresh.usd == 0 and fresh.unknown == 0
    # The ledger is owner-only like the brain log.
    import stat

    assert stat.S_IMODE((tmp_path / "spend.json").stat().st_mode) == 0o600


def test_cap_covers_priced_spend_only():
    led = SpendLedger("", today="2026-05-04")
    assert not led.over(2.0)
    led.add(2.5)
    assert led.over(2.0) and led.over(2.5) and not led.over(0)
    assert not led.over(0)  # 0 = no cap
    led.add(1.0, today="2026-05-05")  # a new day resets the cap
    assert not led.over(2.0)


# ----------------------------------------- the session records and reports it


class PricedProvider(FakeProvider):
    """A fake that reports token usage like a priced provider."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.name = "openai:gpt-6-luna"

    async def stream(self, *args, **kw):
        async for tok in super().stream(*args, **kw):
            yield tok
        self.timing.input_tokens = 10_000
        self.timing.output_tokens = 500


def _session(tmp_path, **cfg):
    s = Session(Config(provider="fake", decider="fake", data_dir=str(tmp_path), **cfg))
    s.local = False
    s.mode, s.consent, s.modes = "dry-run", True, {"dry-run"}
    s.ring.push(Frame(b"test", 80, 60, 0))
    return s


def test_a_finished_task_reports_its_cost_and_the_days_total(tmp_path):
    async def run():
        s = _session(tmp_path)
        try:
            b = s.brain(model=PricedProvider(script='done "x"\n'), planning=True)
            t = s.tasks.add("do it", activate=True)
            await s.plan(b, t)
            return s.describe(t), s.spend.usd
        finally:
            await s.close()

    described, day = asyncio.run(run())
    assert day == pytest.approx(0.00125)
    assert described["spend"]["task_usd"] == pytest.approx(0.00125)
    assert described["spend"]["day_usd"] == pytest.approx(0.00125)
    assert described["spend"]["day_unknown"] == 0


def test_the_daily_cap_refuses_the_task_that_would_pass_it(tmp_path):
    async def run():
        s = _session(tmp_path, daily_budget_usd=0.01)
        try:
            # Two tasks at $0.00125 each stay under; pretend the day is spent.
            s.spend.usd = 0.02
            with pytest.raises(SpendCapReached, match="daily cap"):
                await s.start("do it", user=True)
            return s.tasks.list()
        finally:
            await s.close()

    assert asyncio.run(run()) == []  # nothing was queued


def test_free_planners_still_report_zero(tmp_path):
    async def run():
        s = _session(tmp_path)
        try:
            await s.start("do it", provider="fake:demo", user=True)
            await s.job
            t = s.tasks.list()[0]
            return s.describe(t), s.spend.usd
        finally:
            await s.close()

    described, day = asyncio.run(run())
    assert day == 0.0
    assert described["spend"]["task_usd"] == 0.0


def test_brain_counter_survives_a_mid_run_failure():
    """Tokens a failed run already burned still count (loop.py finally)."""
    b = SimpleNamespace(provider=SimpleNamespace(name="openai:gpt-6-luna"), run_in_tokens=200, run_out_tokens=10)
    s = SimpleNamespace()
    from freefall.server.session import Session as _S

    ledger = SpendLedger("", today="2026-05-04")
    _S._record_spend(SimpleNamespace(spend=ledger, _spend={}), b, SimpleNamespace(id=7))
    assert ledger.usd == pytest.approx(200 * 0.10 / 1e6 + 10 * 0.50 / 1e6)


def test_provider_tokens_accumulate_in_the_loop(tmp_path):
    async def run():
        s = _session(tmp_path)
        try:
            b = s.brain(model=PricedProvider(script='done "x"\n'), planning=True)
            t = s.tasks.add("do it", activate=True)
            await s.plan(b, t)
            b2 = s.brain(model=PricedProvider(script='done "y"\n'), planning=True)
            t2 = s.tasks.add("more", activate=True)
            await s.plan(b2, t2)
            return s.spend.usd
        finally:
            await s.close()

    # one turn at 10k in / 500 out -> 0.00125 per run; two runs double it.
    assert asyncio.run(run()) == pytest.approx(0.0025)
