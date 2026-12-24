"""Paired, offline experiment checks. No model, credentials or remote scenario."""

import asyncio
import json
from dataclasses import replace

import pytest

from constraints.constraint_config import ConstraintConfig
from fba_events.bus import EventBus
from memory_experiments import memory_enforcer
from memory_experiments.experiment_runner import ExperimentConfig, ExperimentRunner
from memory_experiments.memory_config import MemoryConfig, MemoryMode


@pytest.fixture
def plan(tmp_path):
    short = MemoryConfig(
        base_config=ConstraintConfig(512, 50000, 0.0, 0.0, 0.0, False, False, False),
        memory_mode=MemoryMode.SHORT_TERM_ONLY,
        vector_store_enabled=False,
    )
    return ExperimentConfig(
        experiment_id="recall",
        name="Recall",
        description="Find a marker",
        memory_configs=[short],
        baseline_config=replace(short, memory_mode=MemoryMode.MEMORY_FREE),
        agent_type="probe",
        scenario_config="marker",
        randomization_seed=0,
        sample_size_per_condition=3,
        max_simulation_ticks=2,
        parallel_runs=2,
        output_directory=str(tmp_path),
    )


class Probe:
    def __init__(self, agent_id, config):
        self.config = config

    async def decide_action(self, observation, enforcer):
        if observation["tick"] == 1:
            return {"marker": "needle"}
        seen = await enforcer.memory_manager.retrieve_memories("needle")
        return {"recalled": bool(seen)}


def score(record, enforcer):
    return {
        "overall_score": int(record["simulation_log"][-1]["agent_action"]["recalled"])
    }


@pytest.mark.asyncio
async def test_paired_marker_probe(plan, tmp_path):
    runner = ExperimentRunner(EventBus(), Probe, score)
    plan.paired_inference = True
    results = await runner.run_experiment(plan)
    assert len(results.individual_runs) == 6
    assert [run.overall_score for run in results.individual_runs] == [1] * 3 + [0] * 3
    assert [run.trial_seed for run in results.individual_runs] == [0, 1, 2] * 2
    assert results.memory_impact_score == 1
    assert not results.statistical_significance
    assert not results.confidence_intervals
    assert "power" not in json.dumps(results.conclusions).lower()
    target = tmp_path / plan.experiment_id
    data = json.loads((target / "experiment_results.json").read_text())
    assert data["individual_runs"][0]["memory_dependent_score"] is None
    assert len(list((target / "detailed_runs").glob("*/run_results.json"))) == 6
    assert (target / "summary_report.md").is_file()
    with pytest.raises(FileExistsError):
        await runner.run_experiment(plan)
    assert runner.get_experiment_status()["completed_experiments"] == 1


@pytest.mark.asyncio
async def test_one_trial_failure_invalidates_comparison(plan, tmp_path):
    class Broken(Probe):
        async def decide_action(self, observation, enforcer):
            if self.config.is_memory_enabled():
                raise RuntimeError("missing input")
            return await super().decide_action(observation, enforcer)

    runner = ExperimentRunner(EventBus(), Broken, score)
    with pytest.raises(RuntimeError, match="short_term_only.*missing input"):
        await runner.run_experiment(plan)
    assert not list(tmp_path.iterdir())
    assert runner.get_experiment_status()["active_runs"] == 0
    assert not runner.completed_experiments


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [None, True, float("inf"), float("nan"), "0.5"])
async def test_missing_or_invalid_score_must_not_be_zero(plan, tmp_path, value):
    def invalid(record, enforcer):
        return {"overall_score": value} if value is not None else {}

    runner = ExperimentRunner(EventBus(), Probe, invalid)
    with pytest.raises(RuntimeError, match="overall_score"):
        await runner.run_experiment(plan)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_matching_seeds_same_mode_and_parallel_bound(plan, tmp_path):
    peak = 0
    running = 0

    async def metrics(record, enforcer):
        nonlocal peak, running
        running += 1
        peak = max(peak, running)
        try:
            await asyncio.sleep(0)
            seed = record["trial_seed"]
            return {"overall_score": seed * (1 + enforcer.config.short_term_capacity)}
        finally:
            running -= 1

    base = plan.memory_configs[0]
    plan.paired_inference = True
    plan.baseline_config = replace(base, short_term_capacity=1)
    plan.memory_configs = [
        replace(base, short_term_capacity=2),
        replace(base, short_term_capacity=3),
    ]
    runner = ExperimentRunner(EventBus(), Probe, metrics)
    result = await runner.run_experiment(plan)
    assert peak == 2
    assert len({r.memory_config_name for r in result.individual_runs}) == 3
    assert len(list((tmp_path / "recall" / "detailed_runs").iterdir())) == 9
    assert result.memory_impact_score == 1.5
    for pair in result.summary_stats["comparisons"].values():
        assert pair["deltas"] in ([0, 1, 2], [0, 2, 4])
        assert pair["relative_change"] in (0.5, 1.0)
    assert list(result.statistical_significance.values()) == pytest.approx(
        [0.22540333] * 2
    )
    assert sorted(result.confidence_intervals.values())[1] == pytest.approx(
        (-1.48413771, 3.48413771)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "attr,value",
    [
        ("max_simulation_ticks", 0),
        ("parallel_runs", 0),
        ("sample_size_per_condition", 0),
        ("confidence_level", 1.0),
        ("memory_configs", []),
        ("experiment_id", "../escape"),
    ],
)
async def test_reject_invalid_plan_before_work(plan, tmp_path, attr, value):
    setattr(plan, attr, value)
    runner = ExperimentRunner(EventBus(), Probe, score)
    with pytest.raises(ValueError, match=attr):
        await runner.run_experiment(plan)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_reflections_use_simulation_hours_and_publish_real_events(plan):
    from unittest.mock import AsyncMock

    bus = AsyncMock(spec=EventBus)
    plan.memory_configs = [
        replace(
            plan.memory_configs[0],
            memory_mode=MemoryMode.REFLECTION_ENABLED,
            reflection_frequency_hours=3,
            consolidation_percentage=1.0,
        )
    ]
    plan.max_simulation_ticks = 7
    plan.sample_size_per_condition = 1
    runner = ExperimentRunner(bus, Probe, score)
    result = await runner.run_experiment(plan)
    reflected, baseline = result.individual_runs
    assert reflected.reflection_count == 2
    assert reflected.memory_promotions == 5
    assert baseline.reflection_count == 0
    assert bus.publish.await_count == 2
    notices = [call.args[0] for call in bus.publish.await_args_list]
    assert [notice.memories_promoted for notice in notices] == [2, 3]
    assert [notice.timestamp.hour for notice in notices] == [3, 6]
    assert {type(notice).__name__ for notice in notices} == {
        "MemoryReflectionCompleted"
    }


@pytest.mark.asyncio
async def test_decay_is_a_view_and_access_counts_only_returned_results(plan):
    from datetime import datetime, timedelta, timezone
    from memory_experiments.dual_memory_manager import DualMemoryManager, MemoryEvent

    at = datetime(2026, 1, 10, tzinfo=timezone.utc)
    manager = DualMemoryManager(plan.memory_configs[0], "probe")
    manager.update_tick(4, at)
    for key, hours, weight in [
        ("stale", 25, 1.0),
        ("older", 12, 0.8),
        ("newest", 1, 0.6),
    ]:
        event = MemoryEvent(
            key,
            "Tick",
            "needle",
            at - timedelta(hours=hours),
            0,
            "probe",
            importance_score=weight,
        )
        await manager.short_term_store.store(event)
    for _ in range(2):
        found = await manager.retrieve_memories("needle", 1)
        assert [m.event_id for m in found] == ["newest"]
        assert found[0].importance_score == pytest.approx(0.575)
    assert await manager.retrieve_memories("needle", 0) == []
    all_stored = await manager.short_term_store.get_all()
    assert [(m.access_count, m.importance_score) for m in all_stored] == [
        (0, 1.0),
        (0, 0.8),
        (2, 0.6),
    ]


@pytest.mark.asyncio
async def test_distinct_events_at_one_time_capacity_and_unlimited_retention(plan):
    from datetime import datetime, timedelta, timezone
    from memory_experiments.dual_memory_manager import DualMemoryManager
    from fba_events.base import BaseEvent

    class Marker(BaseEvent):
        def to_summary_dict(self):
            return {"marker": "needle"}

    start = datetime(2020, 1, 1)
    manager = DualMemoryManager(
        replace(
            plan.memory_configs[0],
            memory_mode=MemoryMode.LONG_TERM_ONLY,
            long_term_capacity=2,
        ),
        "probe",
    )
    for key in ("a", "b", "c"):
        assert await manager.store_event(Marker(key, start), "general")
    assert await manager.store_event(Marker("b", start), "new")
    manager.update_tick(1, start.replace(tzinfo=timezone.utc) + timedelta(days=366))
    assert [
        m.event_id for m in await manager.retrieve_memories("needle", domain="general")
    ] == ["c"]
    assert [
        m.event_id for m in await manager.retrieve_memories("needle", domain="new")
    ] == ["b"]
    assert await manager.long_term_store.size() == 2


@pytest.mark.asyncio
async def test_reflection_roundtrip_and_limited_trace(plan, tmp_path):
    from fba_events.bus import InMemoryEventBus
    from memory_experiments.memory_enforcer import MemoryReflectionCompleted

    bus = InMemoryEventBus()
    received = []

    async def subscriber(event):
        received.append(event.to_summary_dict())

    async def check_stats(record, enforcer):
        stats = await enforcer.get_memory_statistics()
        if enforcer.config.is_memory_enabled():
            assert stats["reflection"]["total_memories_promoted"] == 2
            assert stats["reflection"]["total_reflections"] == 1
        return score(record, enforcer)

    plan.memory_configs = [
        replace(
            plan.memory_configs[0],
            memory_mode=MemoryMode.REFLECTION_ENABLED,
            reflection_frequency_hours=3,
            consolidation_percentage=1,
        )
    ]
    plan.max_simulation_ticks = 3
    plan.sample_size_per_condition = 1
    plan.save_detailed_logs = False
    plan.save_memory_traces = True
    try:
        await bus.subscribe(MemoryReflectionCompleted, subscriber)
        await ExperimentRunner(bus, Probe, check_stats).run_experiment(plan)
    finally:
        await bus.stop()
    assert len(received) == 1
    assert received[0]["memories_promoted"] == 2
    traces = tmp_path / "recall" / "detailed_runs"
    assert not list(traces.glob("*/simulation_details.json"))
    assert len(list(traces.glob("*/memory_trace.json"))) == 2


@pytest.mark.asyncio
async def test_prompt_size_and_empty_result_reset(plan):
    from datetime import datetime, timezone
    from constraints.token_counter import TokenCountResult
    from memory_experiments.experiment_runner import ActionEvent

    class Count:
        def count_tokens(self, text):
            return TokenCountResult(count=len(text), method="estimate")

    enforcer = memory_enforcer.MemoryEnforcer(
        replace(plan.memory_configs[0], memory_budget_tokens=32), "probe", EventBus()
    )
    enforcer.token_counter = Count()
    now = datetime(2020, 1, 1, tzinfo=timezone.utc)
    enforcer.update_tick(1, now)
    await enforcer.store_event_in_memory(ActionEvent("e", now, 1, {"price": 10}))
    match = await enforcer.preprocess_memory_for_prompt("price and sales", "set_price")
    assert match["memory_tokens"] == len(match["memory_content"]) == 32
    assert (await enforcer.validate_memory_constraints(480))[0]
    assert not (await enforcer.validate_memory_constraints(481))[0]
    miss = await enforcer.preprocess_memory_for_prompt("demand", "adjust_inventory")
    assert miss["memory_tokens"] == enforcer.memory_tokens_used == 0
    assert enforcer._truncate_memory_content("word", 0) == ""


@pytest.mark.asyncio
async def test_failed_reflection_cancels_sibling_and_rolls_back(plan, tmp_path):
    from unittest.mock import AsyncMock

    bus = AsyncMock(spec=EventBus)
    bus.publish.side_effect = RuntimeError("no sink")
    plan.memory_configs = [
        replace(
            plan.memory_configs[0],
            memory_mode=MemoryMode.REFLECTION_ENABLED,
            reflection_frequency_hours=2,
        )
    ]
    plan.sample_size_per_condition = 1
    stopped = asyncio.Event()

    class Blocked(Probe):
        async def decide_action(self, observation, enforcer):
            if not self.config.is_memory_enabled():
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
            return await super().decide_action(observation, enforcer)

    runner = ExperimentRunner(bus, Blocked, score)
    with pytest.raises(RuntimeError, match="no sink"):
        await asyncio.wait_for(runner.run_experiment(plan), 5)
    assert stopped.is_set()
    assert not list(tmp_path.iterdir())
    assert runner.current_experiment is None
    assert not runner.active_runs


@pytest.mark.asyncio
async def test_structured_summary_requires_observations_not_assumed_outcomes(plan):
    from datetime import datetime, timedelta, timezone
    from memory_experiments.dual_memory_manager import DualMemoryManager
    from memory_experiments.reflection_module import (
        StructuredReflectionLoop,
        ReflectionTrigger,
    )

    config = plan.memory_configs[0]
    component = StructuredReflectionLoop(
        "p", DualMemoryManager(config, "p"), config, EventBus()
    )
    now = datetime(2000, 1, 1, tzinfo=timezone.utc)
    events = [{"event_type": "BudgetExceeded"}]
    decisions = [
        {"type": "set_price", "success": True},
        {"type": "set_price", "success": False},
        {"type": "set_price"},
    ]
    data = await component.analyze_recent_decisions(decisions, {"overall_score": 0.01})
    assert data["performance_patterns"]["trend"] == "unknown"
    group = data["decision_effectiveness"]["set_price"]
    assert group["average_impact_score"] is None
    assert group["success_rate"] == 0.5
    assert group["unscored"] == 1
    result = await component.trigger_reflection(
        ReflectionTrigger.PERIODIC, now, events, decisions, {"overall_score": 0.01}
    )
    assert not result.policy_adjustments
    assert result.critical_insights_count == 1
    assert all("decline" not in insight.title.lower() for insight in result.insights)
    second = await component.trigger_reflection(
        ReflectionTrigger.PERIODIC,
        now + timedelta(hours=2),
        [],
        [],
        {"overall_score": 0},
    )
    assert second.analysis_period_start == now
    assert second.policy_adjustments == []
    assert component.last_reflection_time == now + timedelta(hours=2)
    assert component.get_reflection_status()["total_reflections"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"event_id": "missing", "strategic_score": 1}],
        [{"event_id": "e", "strategic_score": -1}],
        [{"event_id": "e", "strategic_score": True}],
        [{"event_id": "e", "strategic_score": 0.4}] * 2,
        [{"event_id": "e", "strategic_score": float("nan")}],
    ],
)
async def test_bad_external_scores_never_substitute_a_different_algorithm(plan, rows):
    from datetime import datetime, timezone
    from memory_experiments.dual_memory_manager import MemoryEvent
    from memory_experiments.reflection_module import LLMReflectionAlgorithm

    class Stub:
        async def generate_response(self, prompt, **kwargs):
            return {"choices": [{"message": {"content": json.dumps(rows)}}]}

    algorithm = LLMReflectionAlgorithm(Stub())
    memory = MemoryEvent(
        "e",
        "marker",
        "needle",
        datetime.now(timezone.utc),
        1,
        "agent",
        importance_score=0.8,
    )
    with pytest.raises(ValueError, match="score"):
        await algorithm.score_memories([memory], plan.memory_configs[0])
    rows[:] = [{"event_id": "e", "strategic_score": 0}]
    assert await algorithm.score_memories([memory], plan.memory_configs[0]) == {"e": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "algorithm",
    ["importance_score", "recency_frequency", "strategic_value", "random_selection"],
)
async def test_consolidation_algorithms_use_local_clock_and_seed(
    plan, tmp_path, algorithm
):
    from memory_experiments.memory_config import ConsolidationAlgorithm
    from fba_events.bus import InMemoryEventBus

    base = replace(
        plan.memory_configs[0],
        memory_mode=MemoryMode.REFLECTION_ENABLED,
        consolidation_algorithm=ConsolidationAlgorithm(algorithm),
        reflection_frequency_hours=24,
        consolidation_percentage=0.5,
        short_term_retention_days=1,
    )
    plan.memory_configs = [base]
    plan.max_simulation_ticks = 48
    plan.sample_size_per_condition = 1
    bus = InMemoryEventBus()

    async def measured(record, enforcer):
        memories = await enforcer.memory_manager.long_term_store.get_all()
        return {"overall_score": sum(m.tick for m in memories)}

    runner = ExperimentRunner(bus, Probe, measured)
    try:
        results = []
        for i in (1, 2):
            result = await runner.run_experiment(
                replace(plan, experiment_id=f"probe{i}")
            )
            trial = result.individual_runs[0]
            assert trial.reflection_count == 2
            assert trial.memory_promotions > 11
            results.append(trial.overall_score)
        assert results[0] == results[1]
    finally:
        await bus.stop()


@pytest.mark.asyncio
async def test_expired_events_are_not_revived_by_reflection(plan):
    from datetime import datetime, timedelta, timezone
    from memory_experiments.experiment_runner import ActionEvent
    from fba_events.bus import InMemoryEventBus

    bus = InMemoryEventBus()
    config = replace(
        plan.memory_configs[0],
        memory_mode=MemoryMode.REFLECTION_ENABLED,
        consolidation_percentage=1.0,
    )
    enforced = memory_enforcer.MemoryEnforcer(config, "p", bus)
    now = datetime(2021, 1, 1, tzinfo=timezone.utc)
    for time, key in [
        (now - timedelta(days=1), "expired"),
        (now - timedelta(hours=2), "recent"),
    ]:
        await enforced.store_event_in_memory(ActionEvent(key, time, 1, {"price": 10}))
    try:
        assert await enforced.check_reflection_trigger(now, strict=True)
    finally:
        await bus.stop()
    assert [
        m.event_id for m in await enforced.memory_manager.long_term_store.get_all()
    ] == ["recent"]
    assert not await enforced.memory_manager.short_term_store.get_all()


@pytest.mark.asyncio
async def test_cancelled_experiment_discards_work_and_can_retry(plan, tmp_path):
    entered = asyncio.Event()
    gate = asyncio.Event()

    async def pause(record, enforcer):
        entered.set()
        await gate.wait()
        return score(record, enforcer)

    runner = ExperimentRunner(EventBus(), Probe, pause)
    job = asyncio.create_task(runner.run_experiment(plan))
    await asyncio.wait_for(entered.wait(), 5)
    with pytest.raises(RuntimeError, match="concurrent experiments"):
        await runner.run_experiment(plan)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert not list(tmp_path.iterdir())
    assert not runner.active_runs
    gate.set()
    result = await runner.run_experiment(plan)
    assert len(result.individual_runs) == 6


@pytest.mark.asyncio
async def test_published_recall_sweep():
    from scripts.recall_probe import REFERENCE, check

    assert await check() == json.loads(REFERENCE.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_delay_sweep_is_descriptive_by_default(plan):
    runner = ExperimentRunner(
        EventBus(),
        Probe,
        lambda record, enforcer: {
            "overall_score": (
                record["trial_seed"] if enforcer.config.is_memory_enabled() else 0
            )
        },
    )
    result = await runner.run_experiment(plan)
    assert not result.confidence_intervals
    assert not result.statistical_significance
    comparison = next(iter(result.summary_stats["comparisons"].values()))
    assert comparison["deltas"] == [0, 1, 2]
    assert comparison["relative_change"] is None
