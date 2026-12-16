import asyncio
from datetime import date
from unittest.mock import AsyncMock

from freefall.config import Config
from freefall.server.session import Session
from freefall.spend import DailySpend
from freefall.types import Frame


def test_reservation_restart_rollover_and_unknown(tmp_path):
    day = date(2026, 12, 31)
    meter = DailySpend(tmp_path, lambda: day)
    other = DailySpend(tmp_path, lambda: day)
    ticket = meter.reserve(0.6, 1)
    assert ticket and not other.reserve(0.5, 1)
    assert meter.finish(ticket, 0.4)[1] == 0.4
    assert not other.reserve(None, 1)
    second = other.reserve(0.6, 1)
    assert second
    day = date(2027, 1, 1)
    assert meter.finish(second, 0.5) == ("2026-12-31", 0.9)
    assert meter.finish(meter.reserve(0.1, 1), None)[1] is None
    assert not other.reserve(0.01, 1)
    assert other.finish(other.reserve(None, 1, approved=True), 0.05)[1] is None
    day = date(2027, 1, 2)
    assert meter.reserve(0.99, 1)


def test_budget_denial_never_starts_provider(tmp_path):
    async def run():
        s = Session(Config(data_dir=str(tmp_path), daily_budget_usd=0.01, decider="local"))
        s.emit = AsyncMock()
        s.request = AsyncMock(return_value=False)
        b = s.brain("fake:demo", planning=True)
        b.provider.name = "openai:unpriced"
        s.ring.push(Frame(b"jpeg", 100, 100, s.clock.now()))
        s.held.add("shift")
        try:
            result = await b.run("offline")
            assert not b.provider.calls
            assert not s.held
            assert result.status == "stopped"
            assert s.request.await_args.args[1] == "confirm.request"
            from freefall.server.session import failure_message

            assert failure_message(result) == "Daily budget: turn declined"
            assert len(s.request.await_args.kwargs["summary"]) <= 48
        finally:
            await s.close()

    asyncio.run(run())


def test_approval_is_one_turn_only(tmp_path):
    async def run():
        s = Session(Config(data_dir=str(tmp_path), daily_budget_usd=0.000001, decider="local"))
        s.emit = AsyncMock()
        s.request = AsyncMock(side_effect=[True, None])
        b = s.brain("fake:demo", planning=True)
        b.provider.name = "openai:gpt-6-luna"
        b.provider.scripts = ['note "first"\n', 'done "last"\n']
        s.current = s.tasks.add("offline", activate=True).id
        s.ring.push(Frame(b"jpeg", 100, 100, s.clock.now()))
        try:
            result = await b.run("offline")
            assert result.status == "stopped", result.error
            assert s.request.await_count == 2
            assert len(b.provider.calls) == 1
            record = s.describe(s.tasks.get(s.current))
            assert record["daily_usd"] is None
            assert record["planner_usd"] is None
            assert record["spend_day"] == date.today().isoformat()
        finally:
            await s.close()

    asyncio.run(run())


def test_concurrent_turns_cannot_both_spend_the_last_allowance(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    def reserve(_):
        return DailySpend(tmp_path).reserve(0.51, 1)

    with ThreadPoolExecutor(max_workers=4) as pool:
        tickets = list(pool.map(reserve, range(4)))
    assert sum(bool(t) for t in tickets) == 1


def test_free_turn_preserves_the_daily_total(tmp_path):
    meter = DailySpend(tmp_path)
    meter.finish(meter.reserve(0.5, 0), 0.25)
    assert meter.current()[1] == 0.25


def test_invalid_daily_limit_rejected_at_load(tmp_path):
    import pytest
    from freefall.config import ConfigError, load_config

    for raw in ("-1", "nan", "inf"):
        conf = tmp_path / "budget.toml"
        conf.write_text(f"daily_budget_usd = {raw}")
        with pytest.raises(ConfigError, match="daily_budget_usd"):
            load_config(conf)


def test_stop_error_and_plan_do_not_poison_later_turns(tmp_path):
    from freefall.providers.base import ProviderError

    async def run(kind):
        directory = tmp_path / kind
        s = Session(Config(data_dir=str(directory), daily_budget_usd=1, decider="local"))
        s.emit = AsyncMock()
        s.request = AsyncMock(return_value=False)
        b = s.brain("fake:demo", planning=True)
        b.provider.name = "chatgpt:default" if kind == "plan" else "openai:gpt-6-luna"
        assert b.cfg.early_done_threshold == 0.8
        s.ring.push(Frame(b"jpeg", 100, 100, s.clock.now()))

        async def stream(*args, **kwargs):
            if kind == "error":
                raise ProviderError("401")
            if kind == "stop":
                b.killswitch.trigger("user stop")
            yield 'done "ok"\n'

        b.provider.stream = stream
        try:
            result = await b.run("offline")
            assert result.status == {"error": "error", "stop": "stopped", "plan": "done"}[kind]
            s.request.assert_not_awaited()
            meter = DailySpend(directory)
            amount = meter.current()[1]
            if kind == "stop":
                assert amount is not None and 0 < amount < 1
            else:
                assert amount == 0
            assert meter.reserve(0.01, 1)
        finally:
            await s.close()

    for kind in ("error", "stop", "plan"):
        asyncio.run(run(kind))


def test_budget_sent_before_first_turn(tmp_path):
    async def run():
        meter = DailySpend(tmp_path)
        meter.finish(meter.reserve(0.25, 1), 0.25)
        s = Session(Config(data_dir=str(tmp_path), daily_budget_usd=1, provider="fake", decider="fake"))
        s.emit = AsyncMock()
        try:
            await s.create({})
            event = next(call for call in s.emit.await_args_list if call.args[0] == "session.created")
            assert event.kwargs["daily_usd"] == 0.25
            assert event.kwargs["budget_usd"] == 1
        finally:
            await s.close()

    asyncio.run(run())


def test_packaged_prices_have_dated_sources_and_all_modalities():
    import json
    import math
    from importlib.resources import files

    from freefall.live.base import PRICES

    rows = json.loads(files("freefall").joinpath("prices.json").read_text(encoding="utf-8"))
    assert rows.keys() == PRICES.keys()
    for model, row in rows.items():
        assert date.fromisoformat(row["date"])
        assert row["source"].strip()
        rates = row["usd_per_million_tokens"]
        assert rates == PRICES[model]
        assert set(rates) == {"in_text", "in_audio", "in_image", "out_text", "out_audio"}
        assert all(math.isfinite(rate) and rate >= 0 for rate in rates.values())
