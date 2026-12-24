"""Check simulation diagnostics without a provider or a real-time delay."""

import json
from types import SimpleNamespace

import pytest

from reproducibility import simulation_modes as modes


def controller(monkeypatch):
    clock = SimpleNamespace(seconds=12.0)

    def instant():
        return clock.seconds

    monkeypatch.setattr(modes, "time", SimpleNamespace(time=instant, monotonic=instant))
    return modes.SimulationModeController(), clock


def test_total_overhead_and_per_operation_time_are_distinct(monkeypatch):
    mode, clock = controller(monkeypatch)
    baseline = mode.monitor_determinism_overhead()
    assert baseline["uptime_seconds"] == 0 and baseline["overhead_percentage"] == 0
    mode.add_performance_measurement(50)
    mode.add_performance_measurement(150)
    clock.seconds += 2
    report = mode.monitor_determinism_overhead()
    assert report["uptime_seconds"] == 2
    assert report["total_operations"] == 2
    assert report["average_overhead_per_operation_ms"] == 100
    assert report["overhead_percentage"] == pytest.approx(10)
    assert json.loads(json.dumps(report, allow_nan=False))["mode"] == "deterministic"
    assert (
        json.loads(json.dumps(mode.get_mode_status()))["performance_metrics"]["mode"]
        == "deterministic"
    )


def test_validation_settings_belong_to_one_controller(monkeypatch):
    mode, _ = controller(monkeypatch)
    other = modes.SimulationModeController()
    first = other.get_mode_status()["configuration"]["enable_validation"]
    try:
        mode.enable_validation(not first)
        assert other.get_mode_status()["configuration"]["enable_validation"] == first
        assert (
            modes.SimulationModeController().get_mode_status()["configuration"][
                "enable_validation"
            ]
            == first
        )
    finally:
        mode.enable_validation(first)


def test_configuration_can_disable_monitoring_without_changing_the_callers_config(
    monkeypatch,
):
    cfg = modes.ModeConfiguration(
        mode=modes.SimulationMode.DETERMINISTIC,
        monitor_determinism_overhead=False,
        enable_validation=False,
    )
    mode = modes.SimulationModeController(initial_config=cfg)
    assert mode.get_mode_status()["validation_enabled"] is False
    mode.enable_validation(True)
    assert cfg.enable_validation is False
    mode.add_performance_measurement(100)
    assert mode.monitor_determinism_overhead() == {"monitoring_disabled": True}
    assert mode.get_mode_status()["performance_metrics"]["total_operations"] == 0


@pytest.mark.parametrize("elapsed", [-1, float("inf"), float("nan")])
def test_invalid_times_are_rejected_before_aggregation(elapsed):
    mode = modes.SimulationModeController()
    with pytest.raises(ValueError):
        mode.add_performance_measurement(elapsed)
    assert mode.get_mode_status()["performance_metrics"]["total_operations"] == 0
