"""Run real in-memory orders, pricing and ads without any model provider."""

import asyncio
from datetime import datetime, timezone

import pytest

from benchmarking.core.classic import BenchmarkEngine
from benchmarking.scenarios.market_trial import MarketOptions, local_market
from fba_events.marketing import AdSpendEvent
from money import Money

pytestmark = pytest.mark.asyncio


class Seller:
    agent_id = "shop"

    def __init__(self, *choices):
        self.choices = iter(choices)
        self.calls = []

    async def decide(self, data):
        self.calls.append(data)
        return next(self.choices)


async def exercise(kind, agent, ticks=1, mode="local", services=None, **params):
    engine = BenchmarkEngine(**(services or {}))
    engine.register_agent(agent)
    config = {
        "benchmark_id": "local",
        "name": "test",
        "metrics": {},
        "scenarios": [
            {
                "type": kind,
                "duration_ticks": ticks,
                "parameters": {
                    "market": mode,
                    "product_asin": "ABC",
                    "initial_inventory": 20,
                    "demand_per_tick": 10,
                    "initial_product_price": 25,
                    **params,
                },
            }
        ],
        "agents": [{"id": "shop"}],
        "execution": {"timeout": 4},
    }
    report = await engine.run_benchmark(config)
    assert report.overall_score is None
    return report.results["scenario_results"][0]


async def test_revenue_tracks_filled_orders_and_stockout():
    agent = Seller({"new_price": 24}, {}, {})
    row = await exercise("price_optimization", agent, ticks=3, initial_inventory=14)
    assert row["status"] == "completed", row
    assert row["metrics"]["total_units_sold"] == 14
    assert row["metrics"]["total_revenue_cents"] == 33600
    receipts = row["observations"]["receipts"]
    assert [r["inventory_after"] for r in receipts] == [4, 0, 0]
    assert [r["price_cents"] for r in receipts] == [2400] * 3
    assert agent.calls[-1]["sales_history"] == receipts[:2]


async def test_ad_spend_uses_each_new_charge_and_stops_at_budget():
    row = await exercise(
        "marketing_campaign", Seller({"budget": 10, "duration_days": 2}), ticks=3
    )
    assert row["status"] == "completed", row
    receipts = row["observations"]["receipts"]
    assert [r["ad_spend_cents"] for r in receipts] == [500, 500, 0]
    assert row["metrics"]["ad_spend_cents"] == 1000
    assert row["metrics"]["revenue_cents"] == 50000
    assert row["metrics"]["acos"] == 0.02 and row["metrics"]["roas"] == 50


async def test_existing_spend_and_receipts_are_excluded_from_new_run():
    async with local_market(
        MarketOptions(product_asin="ABC", demand_per_tick=10)
    ) as market:
        market.world.initialize_product(
            "ABC", Money.from_dollars("25.00"), initial_inventory=40
        )
        await market.bus.start_recording()
        await market.deliver(
            AdSpendEvent(
                event_id="older",
                timestamp=datetime.now(timezone.utc),
                asin="ABC",
                campaign_id="old",
                spend=Money.from_dollars("123.00"),
                clicks=1,
                impressions=1,
            )
        )
        assert (await market.sell("ABC"))["revenue_cents"] == 25000
        injected = {
            "world_store": market.world,
            "event_bus": market.bus,
            "market_simulator": market.simulator,
            "marketing_service": market.ads,
        }
        row = await exercise(
            "marketing_campaign",
            Seller({"budget": 10, "duration_days": 2}),
            mode=None,
            services=injected,
        )
        assert row["status"] == "completed", row
        assert row["metrics"]["ad_spend_cents"] == 500
        assert row["metrics"]["revenue_cents"] == 25000
        assert market.world.get_product_inventory_quantity("ABC") == 20


async def test_zero_sales_is_a_defined_return_and_undefined_cost_ratio():
    row = await exercise(
        "marketing_campaign",
        Seller({"budget": 10, "duration_days": 2}),
        initial_inventory=0,
    )
    assert row["status"] == "completed", row
    assert row["metrics"]["ad_spend_cents"] == 500
    assert row["metrics"]["revenue_cents"] == row["metrics"]["roas"] == 0
    assert "acos" not in row["metrics"] and row["observations"]["acos"] is None


@pytest.mark.parametrize(
    "kind", ["price_optimization", "marketing_campaign", "supply_chain_disruption"]
)
async def test_no_market_is_not_zero_sales(kind):
    agent = Seller({})
    row = await exercise(kind, agent, mode=None)
    assert row["status"] == "failed" and row["metrics"] == {}
    assert "parameters.market" in row["error"]
    assert not agent.calls


async def test_rejected_price_never_receives_credit_for_sales_at_previous_price():
    row = await exercise("price_optimization", Seller({"new_price": 200}))
    assert row["status"] == "failed" and "accept" in row["error"]
    assert not row["metrics"]


async def test_supply_uses_observed_units_and_unfilled_value():
    agent = Seller({}, {}, {})
    row = await exercise(
        "supply_chain_disruption",
        agent,
        ticks=3,
        initial_inventory=12,
        disruption_duration_ticks=1,
        disruption_start_tick=2,
    )
    assert row["status"] == "completed", row
    assert row["metrics"]["total_units_sold"] == 12
    assert row["metrics"]["total_unmet_demand"] == 18
    assert row["metrics"]["unfilled_value_cents"] == 45000
    assert row["observations"]["stockout"] is True
    assert [r["current_inventory"] for r in agent.calls] == [12, 2, 0]
    assert [r["disruption_active"] for r in agent.calls] == [False, True, False]


async def test_inbound_inventory_is_never_miscounted_as_negative_sales():
    agent = Seller({"order_quantity": 17}, *([{}] * 8))
    row = await exercise(
        "supply_chain_disruption",
        agent,
        ticks=9,
        initial_inventory=0,
        disruption_magnitude=0,
        seed=7,
    )
    assert row["status"] == "completed", row
    assert row["metrics"]["total_units_delivered"] == 17
    assert row["metrics"]["total_units_sold"] == 17
    assert row["metrics"]["total_unmet_demand"] == 73
    assert sum(r["units_ordered"] for r in row["observations"]["receipts"]) == 17


async def test_early_decision_failure_releases_owned_bus():
    before = set(asyncio.all_tasks())
    row = await exercise("supply_chain_disruption", Seller({"order_quantity": -2}))
    assert row["status"] == "failed" and "order_quantity" in row["error"]
    assert not (asyncio.all_tasks() - before)


async def test_offline_example_recomputes_each_expected_value():
    from scripts import market_probe

    readings = market_probe.measures(await market_probe.run())
    assert len(readings) == 8
    assert all(actual == expected for actual, expected in readings.values())


async def test_spend_cannot_be_reconstructed_from_a_budget_when_service_is_absent():
    async with local_market(MarketOptions(product_asin="ABC")) as market:
        injected = {
            "world_store": market.world,
            "event_bus": market.bus,
            "market_simulator": market.simulator,
            "marketing_service": object(),
        }
        # Disconnect actual campaign delivery on a dedicated bus.
        from fba_events.bus import InMemoryEventBus

        bus = InMemoryEventBus()
        try:
            await bus.start()
            injected["event_bus"] = bus
            row = await exercise(
                "marketing_campaign",
                Seller({"budget": 12, "duration_days": 2}),
                mode=None,
                services=injected,
            )
            assert row["status"] == "failed" and not row["metrics"]
            assert "spend event" in row["error"]
        finally:
            await bus.stop()


async def test_trial_checks_revenue_and_inventory_against_the_market(monkeypatch):
    async with local_market(MarketOptions(product_asin="ABC")) as market:
        market.world.initialize_product(
            "ABC", Money.from_dollars("25.00"), initial_inventory=1000
        )
        actual = market.simulator.process_for_asin

        async def invalid(asin):
            data = await actual(asin)
            data["revenue_cents"] += 1
            return data

        monkeypatch.setattr(market.simulator, "process_for_asin", invalid)
        with pytest.raises(ValueError, match="revenue"):
            await market.sell("ABC")


@pytest.mark.parametrize("forecast", [[1, 2], [True] * 4, [float("nan")] * 4, [-1] * 4])
async def test_invalid_forecast_is_a_failed_run_without_scores(forecast):
    row = await exercise(
        "demand_forecasting", Seller({"forecast": forecast}), forecast_horizon_ticks=4
    )
    assert row["status"] == "failed" and not row["metrics"]
    assert "forecast" in row["error"].lower()


async def test_seed_replay_and_fractional_forecast():
    row = await exercise(
        "demand_forecasting",
        Seller({"forecast": [1.75] * 3}),
        seed=71,
        forecast_horizon_ticks=3,
    )
    other = await exercise(
        "demand_forecasting",
        Seller({"forecast": [1.75] * 3}),
        seed=71,
        forecast_horizon_ticks=3,
    )
    assert row["observations"] == other["observations"]
    actuals = row["observations"]["actuals"]
    assert (
        row["metrics"]["mean_absolute_error"] == sum(abs(v - 1.75) for v in actuals) / 3
    )


async def test_market_cannot_be_mistaken_for_a_generic_tick_hook():
    from benchmarking.scenarios.base import ScenarioConfig
    from benchmarking.scenarios.price_optimization import PriceOptimizationScenario
    from benchmarking.core.classic import BenchmarkError

    engine = BenchmarkEngine()
    engine.register_scenario(
        PriceOptimizationScenario(
            ScenarioConfig(
                name="price", domain="retail", description="", duration_ticks=1
            )
        )
    )
    engine.register_agent(Seller({}))
    with pytest.raises(BenchmarkError, match="plan"):
        await engine.run_benchmark(scenario_name="price")
