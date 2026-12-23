"""Exercise public dashboard state against the same event and ledger classes as the simulator."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fba_bench_core.money import Money

from fba_bench_core.event_bus import EventBus
from fba_events.agent import AgentDecisionEvent
from fba_events.pricing import SetPriceCommand
from fba_events.sales import SaleOccurred
from fba_events.time_events import TickEvent
from services.dashboard_api_service import (
    DashboardAPIService,
    FeeMetricsAggregatorService,
)
from services.ledger import (
    DoubleEntryLedgerService,
    LedgerEntry,
    Transaction,
    TransactionType,
)

pytestmark = pytest.mark.asyncio
NOW = datetime(2025, 3, 1, tzinfo=timezone.utc)


def sale(key="sale", at=NOW):
    return SaleOccurred(
        event_id=key,
        timestamp=at,
        asin="sku",
        units_sold=2,
        units_demanded=4,
        unit_price=Money(500),
        total_revenue=Money(1000),
        total_fees=Money(160),
        cost_basis=Money(400),
        total_profit=Money(440),
        trust_score_at_sale=0.9,
        bsr_at_sale=7,
        conversion_rate=0.5,
        fee_breakdown={"shipping": Money(160)},
    )


def decision():
    return AgentDecisionEvent(
        event_id="a",
        timestamp=NOW,
        agent_id="agent",
        turn=1,
        simulation_time=NOW,
        reasoning="Compare price",
        tool_calls=[{"sku": ["a"]}],
        llm_usage={"tokens": 12},
        prompt_metadata={},
    )


async def test_previous_snapshot_and_returned_events_are_owned_by_the_caller():
    dashboard = DashboardAPIService(EventBus())
    before = dashboard.get_simulation_snapshot()
    await dashboard._handle_sale_occurred(sale())
    after = dashboard.get_simulation_snapshot()
    assert before["metadata"]["snapshot_generation"] == 1
    assert before["sales_history"] == []
    assert after["financial_summary"]["total_revenue"] == 1000
    after["financial_summary"]["total_revenue"] = 9999
    after["sales_history"].clear()
    dashboard.get_recent_events("sales")[0]["units_sold"] = -3
    check = dashboard.get_simulation_snapshot()
    assert check["financial_summary"]["total_revenue"] == 1000
    assert check["sales_history"][0]["units_sold"] == 2
    json.dumps(check, allow_nan=False)


async def test_mutation_of_an_event_does_not_change_the_dashboard():
    dashboard = DashboardAPIService(EventBus())
    event = decision()
    await dashboard._handle_agent_decision_event(event)
    event.tool_calls[0]["sku"].clear()
    event.llm_usage.clear()
    agent = dashboard.get_simulation_snapshot()["agents"]["agent"]
    assert agent["last_tool_calls"] == [{"sku": ["a"]}]
    assert agent["llm_usage"] == {"tokens": 12}


async def test_recent_events_filter_ticks_and_sort_by_instant():
    dashboard = DashboardAPIService(EventBus())
    await dashboard._handle_tick_event(TickEvent("t", NOW, 1))
    await dashboard._handle_set_price_command(
        SetPriceCommand("command", NOW, "agent", "sku", Money(100))
    )
    await dashboard._handle_tick_event(TickEvent("t2", NOW, 2))
    later = (NOW + timedelta(minutes=1)).astimezone(timezone(timedelta(hours=-5)))
    await dashboard._handle_sale_occurred(sale("later", later))
    assert dashboard.get_recent_events(limit=0) == []
    assert dashboard.get_recent_events(limit=-1) == []
    assert [e["event_id"] for e in dashboard.get_recent_events()] == [
        "command",
        "later",
    ]
    assert dashboard.get_recent_events(limit=1)[0]["event_id"] == "later"
    assert dashboard.get_recent_events(since_tick=2) == dashboard.get_recent_events(
        "sales"
    )


async def test_start_stop_restart_and_fee_aggregation_are_symmetric():
    bus = EventBus()
    fees = FeeMetricsAggregatorService()
    dashboard = DashboardAPIService(bus, fee_aggregator=fees)
    for sequence, enabled in enumerate([True, False, True], 1):
        if enabled:
            await dashboard.start()
            await dashboard.start()
        else:
            await dashboard.stop()
            await dashboard.stop()
        await bus.publish(sale(str(sequence)))
        await bus.stop()  # Drains the event queue and scheduled handlers.
    assert [e["event_id"] for e in dashboard.get_recent_events()] == ["1", "3"]
    assert fees.get_summary_by_type()["shipping"]["count"] == 2
    await dashboard.stop()
    assert bus.get_stats()["subscribers"] == 0


async def test_unsubscribe_removes_its_alias_and_preserves_explicit_subscription():
    bus = EventBus()
    seen = []

    async def collect(event):
        seen.append(event.event_id)

    by_type = await bus.subscribe(SaleOccurred, collect)
    by_name = await bus.subscribe("SaleOccurred", collect)
    await bus.unsubscribe(by_type)
    await bus.unsubscribe(by_type)
    await bus.publish(sale("explicit"))
    await bus.stop()
    await bus.unsubscribe(by_name)
    await bus.publish(sale("gone"))
    await bus.stop()
    assert seen == ["explicit"]


async def test_capital_injection_is_not_operating_profit():
    ledger = DoubleEntryLedgerService(config={})
    capital = Transaction("seed", TransactionType.EQUITY_INJECTION, "Opening balance")
    capital.debits.append(LedgerEntry("d", "cash", Money(1000000), "debit"))
    capital.credits.append(LedgerEntry("c", "owner_equity", Money(1000000), "credit"))
    await ledger.post_transaction(capital)
    position = ledger.get_financial_position()
    assert position["total_equity"].cents == 1000000
    assert position["current_period_profit"].cents == 0
    dashboard = DashboardAPIService(EventBus(), ledger_service=ledger)
    await dashboard._handle_agent_decision_event(decision())
    financials = dashboard.get_simulation_snapshot()["agents"]["agent"]["financials"]
    assert financials["cash"] == 10000.0
    assert financials["net_profit"] == 0.0


async def test_ledger_failure_does_not_drop_a_decision(caplog):
    class Offline:
        def get_financial_position(self):
            raise RuntimeError("ledger unavailable")

    dashboard = DashboardAPIService(EventBus(), ledger_service=Offline())
    await dashboard._handle_agent_decision_event(decision())
    assert "ledger unavailable" in caplog.text
    assert (
        dashboard.get_simulation_snapshot()["agents"]["agent"]["last_reasoning"]
        == "Compare price"
    )
