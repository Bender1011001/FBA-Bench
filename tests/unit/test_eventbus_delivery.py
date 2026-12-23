"""The simulation must deliver events even when reporting fails."""

import logging
from datetime import datetime, timezone

import pytest

from fba_events.bus import InMemoryEventBus
from fba_events.time_events import TickEvent

pytestmark = pytest.mark.asyncio


def tick(n):
    return TickEvent(str(n), datetime.now(timezone.utc), n)


async def test_one_record_per_publication_at_the_configured_level(caplog, monkeypatch):
    monkeypatch.setenv("EVENT_LOGGING_ENABLED", "1")
    bus = InMemoryEventBus()
    with caplog.at_level(logging.INFO, logger="fba_events.bus"):
        await bus.publish(tick(1))
        await bus.stop()
    with caplog.at_level(logging.WARNING, logger="fba_events.bus"):
        await bus.publish(tick(2))
        await bus.stop()
    records = [r for r in caplog.records if r.getMessage() == "Event published"]
    assert len(records) == 1
    assert records[0].event["tick_number"] == 1


async def test_recording_failure_cannot_terminate_the_dispatch_queue(monkeypatch):
    monkeypatch.setenv("EVENT_LOGGING_ENABLED", "0")
    bus = InMemoryEventBus()
    seen = []

    async def collect(event):
        seen.append(event.tick_number)

    summarise = bus._event_to_summary

    def flaky_summary(event):
        if event.tick_number == 1:
            raise ValueError("no summary")
        return summarise(event)

    monkeypatch.setattr(bus, "_event_to_summary", flaky_summary)
    await bus.subscribe(TickEvent, collect)
    await bus.start_recording()
    for n in (1, 2):
        await bus.publish(tick(n))
    await bus.stop()
    assert seen == [1, 2]
    assert bus.get_stats()["events_processed"] == 2
    records = await bus.get_recorded_events()
    assert records[0]["data"] == {"_error": "recording_failed"}
    assert records[1]["data"]["tick_number"] == 2
    records[1]["data"]["tick_number"] = 99
    assert bus.get_recorded_events()[1]["data"]["tick_number"] == 2


async def test_logging_hook_failure_still_dispatches_the_original_event(monkeypatch):
    bus = InMemoryEventBus()
    seen = []

    async def collect(event):
        seen.append(event.tick_number)

    async def unavailable(*args):
        raise ValueError("missing log sink")

    monkeypatch.setattr(bus, "log_event", unavailable)
    await bus.subscribe("TickEvent", collect)
    try:
        await bus.publish(tick(3))
    finally:
        await bus.stop()
    assert seen == [3]


async def test_other_module_can_share_a_class_name_without_a_second_subscription():
    bus = InMemoryEventBus()
    seen = []

    async def collect(event):
        seen.append(event.tick_number)

    other_tick_type = type("TickEvent", (), {"tick_number": 4})
    handle = await bus.subscribe(TickEvent, collect)
    await bus.publish(other_tick_type())
    await bus.stop()
    assert seen == [4]
    assert bus.get_stats()["subscribers"] == 1
    await bus.unsubscribe(handle)
    assert bus.get_stats()["subscribers"] == 0
