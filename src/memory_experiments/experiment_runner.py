"""Paired action-recall experiments using injected agents and scoring functions.

Each tick advances one synthetic hour. The scenario is an opaque label for the
agent. No market, provider, or model is launched by the runner.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import re
import statistics
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from numbers import Real
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Protocol

from scipy.stats import t

from fba_events.base import BaseEvent
from fba_events.bus import EventBus

from .memory_config import ConsolidationAlgorithm, MemoryConfig
from .memory_enforcer import MemoryEnforcer


class TrialAgent(Protocol):
    async def decide_action(
        self, observation: dict[str, Any], enforcer: MemoryEnforcer
    ) -> Any:
        """Return a JSON-compatible value or an action with to_dict()."""
        ...


Scores = Mapping[str, Any]
Scorer = Callable[[dict[str, Any], MemoryEnforcer], Scores | Awaitable[Scores]]
START = datetime(2000, 1, 1, tzinfo=timezone.utc)


@dataclass
class ActionEvent(BaseEvent):
    tick: int
    action: Any

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "event_type": type(self).__name__,
            "tick_number": self.tick,
            "agent_action": self.action,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class ExperimentConfig:
    experiment_id: str
    name: str
    description: str
    memory_configs: list[MemoryConfig]
    baseline_config: MemoryConfig
    agent_type: str
    scenario_config: str
    sample_size_per_condition: int = 30
    confidence_level: float = 0.95
    min_effect_size: float = 0.1
    randomization_seed: int | None = None
    max_simulation_ticks: int = 1000
    parallel_runs: int = 1
    output_directory: str = "memory_experiment_results"
    save_detailed_logs: bool = True
    save_memory_traces: bool = False
    paired_inference: bool = False

    def validate(self) -> None:
        if not re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", self.experiment_id
        ) or self.experiment_id.endswith("."):
            raise ValueError("experiment_id must be a single filename, e.g. recall_1")
        if not self.memory_configs:
            raise ValueError(
                "memory_configs requires at least one comparison condition"
            )
        for name in (
            "parallel_runs",
            "sample_size_per_condition",
            "max_simulation_ticks",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer, got {value!r}")
        if (
            self.randomization_seed is not None
            and type(self.randomization_seed) is not int
        ):
            raise ValueError("randomization_seed must be an integer or None")
        if not 0 < self.confidence_level < 1:
            raise ValueError("confidence_level must be strictly between 0 and 1")
        if not math.isfinite(self.min_effect_size) or self.min_effect_size < 0:
            raise ValueError("min_effect_size must be finite and nonnegative")
        for memory in [*self.memory_configs, self.baseline_config]:
            if memory.should_use_reflection():
                if (
                    memory.consolidation_algorithm
                    == ConsolidationAlgorithm.LLM_REFLECTION
                ):
                    raise ValueError(
                        "Trial runner requires a local consolidation_algorithm"
                    )
                if (
                    memory.reflection_frequency_hours <= 0
                    or not 0 <= memory.consolidation_percentage <= 1
                ):
                    raise ValueError(
                        "Set reflection_frequency_hours > 0 and consolidation_percentage in [0, 1]"
                    )
            if (
                min(
                    memory.short_term_capacity,
                    memory.long_term_capacity,
                    memory.max_retrieval_events,
                )
                < 0
            ):
                raise ValueError(
                    "Memory capacities and max_retrieval_events cannot be negative"
                )


@dataclass
class ExperimentRun:
    run_id: str
    experiment_id: str
    memory_config_name: str
    agent_id: str
    overall_score: float
    memory_dependent_score: float | None
    memory_independent_score: float | None
    start_time: datetime
    end_time: datetime
    total_ticks: int
    memory_retrievals: int = 0
    memory_promotions: int = 0
    reflection_count: int = 0
    avg_memory_tokens: float | None = None
    cognitive_metrics: dict[str, float] = field(default_factory=dict)
    memory_efficiency: float | None = None
    consolidation_quality: float | None = None
    trial_seed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExperimentResults:
    experiment_id: str
    config: ExperimentConfig
    statistical_significance: dict[str, float]
    effect_sizes: dict[str, float]
    confidence_intervals: dict[str, tuple[float, float]]
    memory_impact_score: float
    reasoning_vs_recall: str
    optimal_memory_mode: str
    individual_runs: list[ExperimentRun]
    summary_stats: dict[str, Any]
    conclusions: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    raise TypeError(
        f"Cannot serialize {type(value).__name__}, return JSON-compatible data"
    )


def _write(path: Path, values: Any) -> None:
    path.write_text(
        json.dumps(values, indent=2, default=_json_value, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _score(scores: Scores, name: str) -> float | None:
    value = scores.get(name)
    if value is None and name != "overall_score":
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
    ):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _conditions(config: ExperimentConfig) -> dict[str, MemoryConfig]:
    """Give each variant a separate name, reserving its mode name for the baseline."""
    baseline = config.baseline_config.memory_mode.value
    variants: dict[str, MemoryConfig] = {}
    for memory in config.memory_configs:
        mode = memory.memory_mode.value
        name = mode
        suffix = 2
        while name in variants or name == baseline:
            name = f"{mode}_{suffix}"
            suffix += 1
        variants[name] = memory
    variants[baseline] = config.baseline_config
    return variants


class ExperimentRunner:
    """Run all planned pairs or fail without publishing a partial comparison."""

    def __init__(
        self,
        event_bus: EventBus,
        agent_factory: Callable[[str, MemoryConfig], TrialAgent],
        metrics_calculator: Scorer,
    ):
        self.event_bus = event_bus
        self.agent_factory = agent_factory
        self.metrics_calculator = metrics_calculator
        self.current_experiment: ExperimentConfig | None = None
        self.active_runs: set[str] = set()
        self.completed_experiments: list[ExperimentResults] = []

    def get_experiment_status(self) -> dict[str, Any]:
        return {
            "current_experiment": (
                self.current_experiment.experiment_id
                if self.current_experiment
                else None
            ),
            "active_runs": len(self.active_runs),
            "completed_experiments": len(self.completed_experiments),
            "last_experiment_results": (
                self.completed_experiments[-1].to_dict()
                if self.completed_experiments
                else None
            ),
        }

    async def run_experiment(self, config: ExperimentConfig) -> ExperimentResults:
        if self.current_experiment is not None:
            raise RuntimeError("Use a separate runner for concurrent experiments")
        config = deepcopy(config)
        config.validate()
        destination = Path(config.output_directory) / config.experiment_id
        if destination.exists():
            raise FileExistsError(
                f"{destination} already exists. Choose a new experiment_id."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.current_experiment = config
        try:
            # Same filesystem for the final rename. Failed or cancelled trials leave no report.
            with TemporaryDirectory(dir=destination.parent, prefix=".trials-") as tmp:
                staging = Path(tmp)
                runs = await self._run_trials(config, staging)
                results = _compare(config, runs)
                _write(staging / "experiment_results.json", results.to_dict())
                (staging / "summary_report.md").write_text(
                    _report(results), encoding="utf-8"
                )
                staging.rename(destination)
            self.completed_experiments.append(results)
            return results
        finally:
            self.current_experiment = None

    async def _run_trials(
        self, config: ExperimentConfig, staging: Path
    ) -> list[ExperimentRun]:
        plan = [
            (name, memory, i)
            for name, memory in _conditions(config).items()
            for i in range(config.sample_size_per_condition)
        ]
        pending = iter(enumerate(plan))
        results: dict[int, ExperimentRun] = {}

        async def worker() -> None:
            for position, (name, memory, i) in pending:
                run_id = f"{config.experiment_id}_{name}_{i:03d}"
                self.active_runs.add(run_id)
                try:
                    results[position] = await self._trial(
                        config,
                        deepcopy(memory),
                        run_id,
                        name,
                        (config.randomization_seed or 0) + i,
                        staging,
                    )
                except Exception as exc:
                    raise RuntimeError(f"Trial {run_id} failed: {exc}") from exc
                finally:
                    self.active_runs.remove(run_id)

        workers = [
            asyncio.create_task(worker())
            for _ in range(min(len(plan), config.parallel_runs))
        ]
        try:
            await asyncio.gather(*workers)
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
        return [results[i] for i in range(len(plan))]

    async def _trial(
        self,
        config: ExperimentConfig,
        memory: MemoryConfig,
        run_id: str,
        name: str,
        seed: int,
        staging: Path,
    ) -> ExperimentRun:
        started = datetime.now(timezone.utc)
        agent_id = f"memory_test_agent_{run_id}"
        memory.randomization_seed = seed
        agent = self.agent_factory(agent_id, memory)
        enforcer = MemoryEnforcer(memory, agent_id, self.event_bus)
        manager = enforcer.memory_manager
        record = await self._simulate(config, agent, enforcer, seed)
        pending = self.metrics_calculator(record, enforcer)
        scores = await pending if inspect.isawaitable(pending) else pending
        if not isinstance(scores, Mapping):
            raise ValueError("Scorer must return a mapping containing overall_score")
        overall = _score(scores, "overall_score")
        if overall is None:
            raise ValueError("overall_score is required")
        run = ExperimentRun(
            run_id=run_id,
            experiment_id=config.experiment_id,
            memory_config_name=name,
            agent_id=agent_id,
            trial_seed=seed,
            start_time=started,
            end_time=datetime.now(timezone.utc),
            total_ticks=config.max_simulation_ticks,
            overall_score=overall,
            memory_dependent_score=_score(scores, "memory_dependent_score"),
            memory_independent_score=_score(scores, "memory_independent_score"),
            memory_retrievals=sum(manager.retrieval_stats.values()),
            memory_promotions=manager.consolidation_stats.get("total_promotions", 0),
            reflection_count=(
                enforcer.reflection_module.total_reflections
                if enforcer.reflection_module
                else 0
            ),
            avg_memory_tokens=_score(scores, "avg_memory_tokens"),
            memory_efficiency=_score(scores, "memory_efficiency"),
            consolidation_quality=_score(scores, "consolidation_quality"),
            cognitive_metrics=dict(scores.get("cognitive_metrics", {})),
        )
        if config.save_detailed_logs or config.save_memory_traces:
            directory = staging / "detailed_runs" / run_id
            directory.mkdir(parents=True)
            _write(directory / "run_results.json", run.to_dict())
            if config.save_detailed_logs:
                _write(
                    directory / "simulation_details.json",
                    {k: v for k, v in record.items() if k != "memory_trace"},
                )
            if config.save_memory_traces:
                _write(directory / "memory_trace.json", record["memory_trace"])
        return run

    async def _simulate(
        self,
        config: ExperimentConfig,
        agent: TrialAgent,
        enforcer: MemoryEnforcer,
        seed: int,
    ) -> dict[str, Any]:
        start = perf_counter()
        events = []
        traces = []
        manager = enforcer.memory_manager
        manager.last_reflection_time = START
        for tick in range(1, config.max_simulation_ticks + 1):
            instant = START + timedelta(hours=tick)
            enforcer.update_tick(tick, instant)
            observation = {
                "tick": tick,
                "trial_seed": seed,
                "scenario_config": config.scenario_config,
                "market_conditions": "simulated_data",
            }
            action = await agent.decide_action(observation, enforcer)
            payload = action.to_dict() if hasattr(action, "to_dict") else action
            # Snapshot the action before a mutable agent can reuse it on another tick.
            action_copy = json.loads(
                json.dumps(payload, default=_json_value, allow_nan=False)
            )
            event = ActionEvent(
                f"{enforcer.agent_id}-{tick}", instant, tick, action_copy
            )
            events.append(event.to_summary_dict())
            if not await enforcer.store_event_in_memory(event, domain="agent_actions"):
                raise RuntimeError(f"Memory store rejected tick {tick}")
            await enforcer.check_reflection_trigger(instant, strict=True)
            if config.save_memory_traces:
                traces.append({"tick": tick, **(await manager.get_memory_summary())})
            await asyncio.sleep(0)

        record: dict[str, Any] = {
            "trial_seed": seed,
            "total_ticks": len(events),
            "simulation_duration_seconds": perf_counter() - start,
            "events_logged_count": len(events),
            "simulation_log": events,
        }
        if config.save_memory_traces:
            record["memory_trace"] = traces
        return record


def _compare(config: ExperimentConfig, runs: list[ExperimentRun]) -> ExperimentResults:
    """Use matched, signed score differences. Skip undefined estimates."""
    baseline = config.baseline_config.memory_mode.value
    groups: dict[str, dict[int, float]] = {name: {} for name in _conditions(config)}
    for run in runs:
        groups[run.memory_config_name][run.trial_seed] = run.overall_score
    control = groups[baseline]
    if len(control) != config.sample_size_per_condition or any(
        g.keys() != control.keys() for g in groups.values()
    ):
        raise ValueError("Cannot compare incomplete seed pairs")
    means = {name: statistics.mean(g.values()) for name, g in groups.items()}
    winners = [name for name, value in means.items() if value == max(means.values())]
    probabilities: dict[str, float] = {}
    effects: dict[str, float] = {}
    intervals: dict[str, tuple[float, float]] = {}
    comparisons: dict[str, dict[str, Any]] = {}
    for name, values in groups.items():
        if name == baseline:
            continue
        key = f"{name}_vs_{baseline}"
        deltas = [values[seed] - control[seed] for seed in control]
        delta = statistics.mean(deltas)
        comparisons[key] = {
            "condition": name,
            "seeds": list(control),
            "deltas": deltas,
            "mean_delta": delta,
            "relative_change": (
                delta / means[baseline] if means[baseline] != 0 else None
            ),
            "wins": sum(d > 0 for d in deltas),
            "ties": deltas.count(0),
        }
        n = len(deltas)
        if (
            not config.paired_inference
            or n < 2
            or (sd := statistics.stdev(deltas)) == 0
        ):
            continue
        se = sd / math.sqrt(n)
        margin = float(t.isf((1 - config.confidence_level) / 2, n - 1)) * se
        probabilities[key] = float(2 * t.sf(abs(delta) / se, n - 1))
        effects[key] = delta / sd
        intervals[key] = (delta - margin, delta + margin)

    scores = [run.overall_score for run in runs]
    summary = {
        "total_runs": len(scores),
        "configurations_tested": len(groups),
        "avg_overall_score": statistics.mean(scores),
        "std_dev_overall_score": statistics.stdev(scores),
        "min_overall_score": min(scores),
        "max_overall_score": max(scores),
        "score_variance": statistics.variance(scores),
        "avg_memory_retrievals": statistics.mean(run.memory_retrievals for run in runs),
        "avg_reflection_count": statistics.mean(run.reflection_count for run in runs),
        "means": means,
        "baseline": baseline,
        "comparisons": comparisons,
    }
    return ExperimentResults(
        experiment_id=config.experiment_id,
        config=config,
        statistical_significance=probabilities,
        effect_sizes=effects,
        confidence_intervals=intervals,
        memory_impact_score=statistics.mean(
            c["mean_delta"] for c in comparisons.values()
        ),
        reasoning_vs_recall="not_identified",
        optimal_memory_mode=winners[0] if len(winners) == 1 else "tie",
        individual_runs=runs,
        summary_stats=summary,
        conclusions={
            "highest_observed_mean": winners,
            "measure": "Mean paired score difference from baseline, in original score units",
            "inference": (
                "Exploratory two-sided paired t tests and unadjusted intervals. Standardized effects use the sample SD of paired differences. Undefined estimates omitted."
                if config.paired_inference
                else "Descriptive comparison only. No statistical inference was requested."
            ),
            "scope": "Results describe the supplied scoring task. They cannot distinguish reasoning from recall.",
        },
    )


def _report(results: ExperimentResults) -> str:
    stats = results.summary_stats
    baseline = stats["baseline"]
    lines = [
        f"# {results.config.name}",
        "",
        results.config.description,
        "",
        f"Each condition ran {results.config.sample_size_per_condition} trials with the same seeds. "
        f"The baseline was `{baseline}` with mean score {stats['means'][baseline]:.6g}.",
        "",
        f"| Condition | Mean | Paired change | Wins | Ties | {results.config.confidence_level:.2%} interval |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, row in stats["comparisons"].items():
        name = row["condition"]
        bounds = results.confidence_intervals.get(key)
        interval = (
            f"{bounds[0]:.5g} to {bounds[1]:.5g}"
            if bounds
            else ("Undefined" if results.config.paired_inference else "Off")
        )
        lines.append(
            f"| `{name}` | {stats['means'][name]:.6g} | {row['mean_delta']:+.6g} | {row['wins']} | {row['ties']} | {interval} |"
        )
    lines.extend(
        ["", results.conclusions["inference"], "", results.conclusions["scope"], ""]
    )
    return "\n".join(lines)
