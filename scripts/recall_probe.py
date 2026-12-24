"""Check memory eviction, expiry and promotion at each of 48 hourly delays."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from constraints.constraint_config import ConstraintConfig
from fba_events.bus import InMemoryEventBus
from memory_experiments.experiment_runner import ExperimentConfig, ExperimentRunner
from memory_experiments.memory_config import MemoryConfig, MemoryMode
from memory_experiments.memory_enforcer import MemoryEnforcer

REFERENCE = Path(__file__).resolve().parents[1] / "experiments" / "recall.json"
HOURS = 48


class MarkerProbe:
    """A stateless actor. No other action contains the marker."""

    def __init__(self, agent_id: str, config: MemoryConfig) -> None:
        pass

    async def decide_action(
        self, observation: dict[str, Any], enforcer: MemoryEnforcer
    ) -> dict[str, Any]:
        tick = observation["tick"]
        if tick == 1:
            return {"receipt": "violet"}
        if tick == 1 + observation["trial_seed"]:
            hits = await enforcer.memory_manager.retrieve_memories("violet")
            return {"found": len(hits) == 1 and hits[0].tick == 1}
        return {"idle": True}


def evaluate(record: dict[str, Any], enforcer: MemoryEnforcer) -> dict[str, int]:
    probe = record["simulation_log"][record["trial_seed"]]["agent_action"]
    return {"overall_score": int(probe["found"])}


async def check() -> dict[str, Any]:
    """Compare observed delays with independent expectations for each store."""
    short = MemoryConfig(
        base_config=ConstraintConfig(512, 50000, 0.0, 0.0, 0.0, False, False, False),
        memory_mode=MemoryMode.SHORT_TERM_ONLY,
        short_term_capacity=64,
        short_term_retention_days=1,
        long_term_capacity=64,
        long_term_retention_days=None,
        vector_store_enabled=False,
        enable_memory_injection=False,
    )
    bus = InMemoryEventBus()
    runner = ExperimentRunner(bus, MarkerProbe, evaluate)
    with TemporaryDirectory() as directory:
        config = ExperimentConfig(
            experiment_id="hourly_probe",
            name="Hourly marker check",
            description="One lookup per trial with a delay from 1 through 48 hours.",
            agent_type="marker",
            scenario_config="hourly",
            memory_configs=[
                replace(short, short_term_capacity=8),
                short,
                replace(
                    short,
                    memory_mode=MemoryMode.REFLECTION_ENABLED,
                    reflection_frequency_hours=12,
                    consolidation_percentage=1.0,
                ),
                replace(short, memory_mode=MemoryMode.LONG_TERM_ONLY),
            ],
            baseline_config=replace(short, memory_mode=MemoryMode.MEMORY_FREE),
            max_simulation_ticks=1 + HOURS,
            sample_size_per_condition=HOURS,
            parallel_runs=4,
            randomization_seed=1,
            output_directory=directory,
            save_detailed_logs=False,
        )
        try:
            results = await runner.run_experiment(config)
        finally:
            await bus.stop()

    # The lookup happens before the current tick is stored. Thus eight
    # entries retain tick one at hour 8. A day expires at exactly 24 hours.
    limits = {
        "memory_free": 0,
        "short_term_only": 8,
        "short_term_only_2": 23,
        "reflection_enabled": 48,
        "long_term_only": 48,
    }
    observations: dict[str, dict[int, int]] = {name: {} for name in limits}
    for run in results.individual_runs:
        name = run.memory_config_name
        hour = run.trial_seed
        if hour in observations[name] or run.overall_score != int(hour <= limits[name]):
            raise ValueError(
                f"Unexpected recall result for {name} at hour {hour}. Run tests/unit/test_memory_experiment.py"
            )
        observations[name][hour] = int(run.overall_score)
    hours = list(range(1, HOURS + 1))
    if any(sorted(group) != hours for group in observations.values()):
        raise ValueError(
            "Incomplete delay sweep. Run tests/unit/test_memory_experiment.py"
        )
    return {
        "schema": 1,
        "hours": hours,
        "trials": len(results.individual_runs),
        "found": {
            name: [group[hour] for hour in hours]
            for name, group in observations.items()
        },
        "totals": {name: sum(group.values()) for name, group in observations.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the ordered 0/1 observations as JSON.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Also compare against experiments/recall.json.",
    )
    args = parser.parse_args()
    try:
        result = asyncio.run(check())
        if args.check and result != json.loads(REFERENCE.read_text(encoding="utf8")):
            raise ValueError(
                f"{REFERENCE.name} differs. Compare it with the output of --json."
            )
    except (ValueError, OSError, RuntimeError) as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json else str(exc), file=sys.stderr
        )
        return 1
    if args.json:
        print(json.dumps(result))
    else:
        print(f"{result['trials']} marker trials passed across {HOURS} delays.")
        for name, total in result["totals"].items():
            print(f"{name:24} {total:2} of {HOURS} markers found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
