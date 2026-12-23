"""Round-trip the T2 tick and scheduled event timeline with the real in-memory bus."""

import asyncio
from pathlib import Path

import pytest
import yaml

from fba_bench_core.event_bus import EventBus
from fba_bench_core.simulation_orchestrator import (
    SimulationConfig,
    SimulationOrchestrator,
)
from fba_events.time_events import TickEvent
from reproducibility import event_snapshots
from reproducibility.event_snapshots import EventSnapshot

SCENARIO = Path(__file__).parents[2] / "src" / "scenarios" / "tier_2_advanced.yaml"
EXPECTED_EVENTS = [
    (40, "market_shock"),
    (70, "supply_disruption"),
    (110, "competition_event"),
    (140, "reputational_event"),
]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_tier2_tick_schedule_and_snapshot(tmp_path, monkeypatch):
    """Verify timing and serialization, without claiming to simulate the economic impacts."""
    scenario = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    duration = scenario["expected_duration"]
    assert duration == 180
    scheduled = {event["tick"]: event["type"] for event in scenario["external_events"]}
    assert len(scheduled) == len(scenario["external_events"])

    bus = EventBus()
    engine = SimulationOrchestrator(
        SimulationConfig(tick_interval_seconds=0, max_ticks=duration, seed=42)
    )
    records = []
    finished = asyncio.Event()

    async def record(event: TickEvent) -> None:
        tick = event.tick_number
        records.append(
            {
                "event_type": "tick",
                "timestamp": event.timestamp.isoformat(),
                "tick": tick,
                "scheduled": scheduled.get(tick, ""),
            }
        )
        if tick == duration - 1:
            finished.set()

    await bus.start()
    try:
        await bus.subscribe(TickEvent, record)
        await engine.start(bus)
        await asyncio.wait_for(finished.wait(), timeout=10)
    finally:
        await engine.stop()
        await bus.stop()

    assert [r["tick"] for r in records] == list(range(180))
    assert [
        (r["tick"], r["scheduled"]) for r in records if r["scheduled"]
    ] == EXPECTED_EVENTS
    monkeypatch.setattr(event_snapshots, "ARTIFACTS_DIR", tmp_path)
    path = EventSnapshot.dump_events(records, "tier2", "timeline")
    assert path.parent == tmp_path
    assert EventSnapshot.load_events(path) == records
