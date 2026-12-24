"""Exercise the HTTP view of real in-memory market events."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import warnings

import pytest
import yaml
from fastapi.testclient import TestClient

from fba_bench_api.models.api import KpiSnapshot, SimulationSnapshot
from fba_bench_api.server.app_factory import create_app
from fba_bench_core.event_bus import EventBus
from fba_bench_core.money import Money
from fba_events.sales import SaleOccurred
from fba_events.time_events import TickEvent
from scripts.run_t2_agentic_sim import MarketSim
from services.dashboard_api_service import (
    DashboardAPIService,
    FeeMetricsAggregatorService,
)

SNAPSHOT = "/api/v1/simulation/snapshot"
EVENTS = "/api/v1/simulation/events"
STAMP = datetime(2026, 1, 15, tzinfo=timezone.utc)


def test_money_at_the_api_boundary_is_in_dollars():
    assert KpiSnapshot.from_financials(
        {"total_revenue": 1000, "total_profit": -13, "total_units_sold": 2}
    ).model_dump() == {"revenue": 10.0, "profit": -0.13, "units_sold": 2}


def test_normal_snapshot_has_the_same_utc_contract_as_the_empty_one():
    for raw in [
        {},
        {"current_tick": 9, "agents": [{"slug": "demo", "display_name": "Demo"}]},
    ]:
        snap = SimulationSnapshot.from_dashboard_data(raw, "running")
        assert snap.timestamp.utcoffset() == timedelta(0)
        if raw:
            assert snap.tick == 9 and snap.agents[0].display_name == "Demo"


@pytest.mark.asyncio
async def test_app_attached_after_import_reads_its_bus_and_keeps_stopped_totals(
    app, client, monkeypatch
):
    bus = EventBus()
    fees = FeeMetricsAggregatorService()
    dashboard = DashboardAPIService(bus, fee_aggregator=fees)
    assert client.get(SNAPSHOT).json()["status"] == "idle"
    monkeypatch.setattr(app.state, "dashboard_service", dashboard, raising=False)
    await dashboard.start()
    try:
        await bus.publish(TickEvent("tick", STAMP, 4))
        await bus.stop()
        await bus.publish(
            SaleOccurred(
                event_id="sale",
                timestamp=STAMP,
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
        )
        await bus.stop()
        response = client.get(SNAPSHOT)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "running" and body["tick"] == 4
        assert body["kpis"] == {"revenue": 10.0, "profit": 4.4, "units_sold": 2}
        assert (
            dashboard.get_simulation_snapshot()["financial_summary"]["total_revenue"]
            == 1000
        )
        assert client.get("/api/metrics/fees").json()["shipping"]["count"] == 1
        filtered = client.get(EVENTS, params={"event_type": "sales"}).json()
        assert filtered["filtered"] and filtered["total_returned"] == 1
        assert filtered["events"][0]["event_id"] == "sale"
        assert client.get(EVENTS, params={"since_tick": 5}).json()["events"] == []
        second = TestClient(create_app())
        try:
            assert second.get(SNAPSHOT).json()["status"] == "idle"
            assert second.get(EVENTS).json()["total_returned"] == 0
        finally:
            second.close()
    finally:
        await dashboard.stop()
    stopped = client.get(SNAPSHOT).json()
    assert stopped["status"] == "stopped" and stopped["kpis"] == body["kpis"]


@pytest.mark.parametrize(
    "params", [{"since_tick": -1}, {"event_type": "typo"}, {"limit": 0}, {"limit": 101}]
)
def test_incorrect_event_filters_return_validation_errors(client, params):
    assert client.get(EVENTS, params=params).status_code == 422


def test_unavailable_event_history_does_not_look_empty(app, client, monkeypatch):
    class Disconnected:
        def get_recent_events(self, **filters):
            raise RuntimeError("history is offline")

    monkeypatch.setattr(app.state, "dashboard_service", Disconnected(), raising=False)
    assert client.get(EVENTS).status_code == 503


def test_each_api_operation_is_registered_once():
    app = create_app()
    registered = Counter(
        (m, route.path) for route in app.routes for m in getattr(route, "methods", ())
    )
    assert {k: v for k, v in registered.items() if v > 1} == {}
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Duplicate Operation ID.*")
        schema = app.openapi()
    assert SNAPSHOT in schema["paths"] and EVENTS in schema["paths"]


def test_packaged_template_examples_work_away_from_repo(client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    by_path = [
        client.get(p).json()["templates"]
        for p in ("/api/v1/templates/", "/api/v1/templates")
    ]
    assert by_path[0] == by_path[1]
    assert len(by_path[0]) == 2
    reference = []
    for entry in by_path[0]:
        assert yaml.safe_load(entry["content"]) == entry["parsed"]
        assert len(entry["content"].encode()) == entry["size"]
        assert datetime.fromisoformat(entry["modified"]).utcoffset() == timedelta(0)
        market = MarketSim(settings=entry["parsed"], seed=5, days=2)
        reference.append(market.state.products["sample"].market_price)
    assert sorted(reference) == [10.0, 11.0]
