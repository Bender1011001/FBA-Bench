"""Black-box checks for explicit agents, measured scores and run outcomes."""

import asyncio
import json
from types import SimpleNamespace as Record

import pytest

from benchmarking.core.engine import (
    BenchmarkConfig,
    BenchmarkEngine,
    BenchmarkError,
    BenchmarkStatus,
)
from benchmarking.scenarios.base import BaseScenario, ScenarioConfig


class Store:
    def __init__(self, name="orders", ticks=3):
        self.config = Record(name=name, duration_ticks=ticks, parameters={"fee": 1})
        self.updates = []
        self.sales = {}
        self.finished = False

    async def initialize(self, parameters):
        self.fee = parameters["fee"]
        self.updates.clear()
        self.finished = False

    def setup_for_agent(self, seller):
        self.sales[seller] = 0

    async def update_tick(self, tick, state):
        self.updates.append(tick)
        for seller, action in state["actions"].items():
            self.sales[seller] += action["price"] - self.fee

    async def evaluate_agent_performance(self, seller):
        return {"score": self.sales[seller], "items": len(self.updates)}

    def teardown(self):
        self.finished = True


class Seller:
    def __init__(self, key="desk", price=4):
        self.agent_id = key
        self.price = price
        self.calls = []

    async def process_stimulus(self, stimulus):
        self.calls.append(stimulus["tick"])
        return {"price": self.price}


class Margin:
    name = "margin"

    async def calculate(self, context):
        return {"value": context["score"], "unit": "dollars"}


class Limit:
    name = "minimum"

    def __init__(self, minimum):
        self.calls = []
        self.minimum = minimum

    async def validate(self, data):
        self.calls.append(data["metrics"]["margin"]["value"])
        return Record(is_valid=self.calls[-1] >= self.minimum)


def engine(**settings):
    return BenchmarkEngine(
        BenchmarkConfig(name="fixture", description="offline", **settings)
    )


def test_sync_path_runs_agent_and_does_not_invent_tick_counts():
    shop = Store(ticks=2)
    seller = Seller()
    run = engine().run_benchmark(scenario=shop, agent_configs=[seller])
    assert shop.updates == seller.calls == [1, 2]
    assert shop.finished
    assert run["metrics"]["total_ticks"] == 2
    assert run["agents"][0]["metrics"]["actions"] == 2
    assert run["agents"][0]["metrics"]["score"] == 6
    assert run["scenario"]["is_complete"] is True


def test_sync_unknown_agents_never_generate_results():
    shop = Store()
    with pytest.raises(BenchmarkError, match="unknown"):
        engine().run_benchmark(scenario=shop, agent_configs=[{"id": "unknown"}])
    assert shop.updates == []


@pytest.mark.asyncio
async def test_callbacks_receive_only_observed_payloads_and_validation_can_fail():
    runner = engine(enable_validation=True, correlation_analysis=True)
    store = Store()
    sellers = [Seller("a", 4), Seller("b", 6)]
    validator = Limit(13)
    runner.register_scenario(store)
    for agent in sellers:
        runner.register_agent(agent)
    runner.register_metric(Margin())
    runner.register_validator(validator)
    report = await runner.run_benchmark(scenario_name="orders", agent_ids=["a", "b"])
    assert store.finished and all(a.calls == [1, 2, 3] for a in sellers)
    assert validator.calls == [12] and report.results["margin"]["value"] == 12
    assert report.results["margin"]["unit"] == "dollars"
    assert report.results["validation_results"][0]["result"] is False
    assert report.status == BenchmarkStatus.FAILED and not report.success
    assert report.errors and report.overall_score is None
    assert "correlation_matrix" not in report.results.get("correlation_analysis", {})
    validator.minimum = 12
    second = await runner.run_benchmark(scenario_name="orders")
    assert second.success and second.overall_score == 12
    assert report.results["validation_results"][0]["result"] is False
    json.dumps(second.to_dict(), allow_nan=False)


@pytest.mark.asyncio
async def test_missing_readings_are_distinct_from_zero_and_negative_observations():
    runner = engine()
    shop = Store()
    seller = Seller(price=1)
    runner.register_scenario(shop)
    runner.register_agent(seller)
    runner.register_metric(Margin())
    report = await runner.run_benchmark(scenario_name="orders")
    assert report.success and report.overall_score == 0
    seller.price = 0
    report = await runner.run_benchmark(scenario_name="orders")
    assert report.success and report.overall_score == -3
    shop.evaluate_agent_performance = lambda seller: {"items": 3}
    report = await runner.run_benchmark(scenario_name="orders")
    assert not report.success and report.overall_score is None
    assert "margin" not in report.results
    report = await runner.run_benchmark(scenario_name="orders", metric_names=[])
    assert report.success and report.overall_score is None


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [True, "2", float("nan"), float("inf"), None])
async def test_invalid_scores_do_not_enter_an_aggregate(value):
    runner = engine()
    store = Store()
    store.evaluate_agent_performance = lambda _: {"score": value}
    runner.register_scenario(store)
    runner.register_agent(Seller())
    report = await runner.run_benchmark(scenario_name="orders")
    assert not report.success and report.overall_score is None
    assert store.finished
    assert any("score" in msg for msg in report.errors)
    json.dumps(report.to_dict(), allow_nan=False)


@pytest.mark.asyncio
async def test_exception_stops_ticks_and_tears_down():
    runner = engine()
    store = Store()
    actor = Seller()

    def fail(payload):
        if payload["tick"] == 2:
            raise RuntimeError("stopped at tick two")
        return {"price": 3}

    actor.process_stimulus = fail
    runner.register_scenario(store)
    runner.register_agent(actor)
    result = await runner.run_benchmark(scenario_name="orders")
    assert store.updates == [1] and store.finished
    assert not result.success and "stopped at tick two" in str(result.errors)
    assert not runner.is_running


@pytest.mark.asyncio
async def test_unknown_metrics_and_repeated_ids_fail_before_any_calls():
    runner = engine()
    shop = Store()
    actor = Seller()
    runner.register_scenario(shop)
    runner.register_agent(actor)
    for kwargs in [
        {"metric_names": ["missing"]},
        {"agent_ids": ["desk", "desk"]},
        {"agent_ids": []},
    ]:
        with pytest.raises(BenchmarkError):
            await runner.run_benchmark(scenario_name="orders", **kwargs)
    assert not actor.calls and not shop.updates


@pytest.mark.asyncio
async def test_base_scenario_exports_actual_metrics():
    class Feedback(BaseScenario):
        async def evaluate_agent_performance(self, seller):
            return {"score": 0.25, "units": 2}

    shop = Feedback(
        ScenarioConfig(
            name="orders", description="sample", domain="retail", duration_ticks=4
        )
    )
    seller = Seller()
    result = await shop.run(seller, 1)
    assert seller.calls == [1, 2, 3, 4]
    assert result.agent_id == "desk" and result.success
    values = {item.name: item.value for item in result.metrics}
    assert values["score"] == 0.25 and values["units"] == 2
    assert "success_rate" not in values
    assert (await shop.get_progress())["completed_ticks"] == 4


def test_aggregate_requires_a_complete_set_of_measurements():
    runner = engine()
    valid = {"status": "completed", "metrics": {"score": 2.5}, "execution_time": 0.0}
    failed = {"status": "failed", "metrics": {"score": 42}}
    for batch in [[], [valid, failed], [valid, {"status": "completed", "metrics": {}}]]:
        assert runner._aggregate_results(batch)["overall_score"] is None
    total = runner._aggregate_results([valid, {**valid, "metrics": {"score": 0}}])
    assert total["overall_score"] == 1.25 and total["success_rate"] == 1


class Trial:
    name = "shop"

    def __init__(self):
        self.attempts = 0
        self.closed = 0
        self.started = asyncio.Event()

    async def setup(self, parameters):
        self.mode = parameters.get("mode")

    async def run(self, agent, run_number):
        self.attempts += 1
        self.started.set()
        if self.mode == "wait":
            await asyncio.Event().wait()
        if self.mode == "error" or (self.mode == "retry" and self.attempts == 1):
            raise ValueError("intentional trial failure")
        record = {
            "agent_id": agent.agent_id,
            "status": "completed",
            "run_number": run_number,
        }
        if self.mode != "unscored":
            record["metrics"] = {"score": agent.price}
        return record

    async def teardown(self):
        self.closed += 1


def plan(*modes, **options):
    return {
        "benchmark_id": "batch",
        "name": "offline orders",
        "metrics": {},
        "scenarios": [
            {"id": f"episode-{i}", "type": "shop", "parameters": {"mode": mode}}
            for i, mode in enumerate(modes or ["ok"], 1)
        ],
        "agents": [{"id": "a"}, {"id": "b"}],
        "execution": options,
    }


def fixtures():
    runner = engine()
    trial = Trial()
    runner.register_scenario(trial)
    runner.register_agent(Seller("a", 0))
    runner.register_agent(Seller("b", -3))
    return runner, trial


@pytest.mark.asyncio
async def test_half_failed_batch_records_real_zero_and_missing_separately(tmp_path):
    runner, trial = fixtures()
    config = plan("ok", "error", output_dir=str(tmp_path))
    config["agents"][0]["local_option"] = "only-use-in-memory"
    result = await runner.run_benchmark(config)
    assert not result.success and result.status == BenchmarkStatus.FAILED
    assert (
        result.overall_score is None and "intentional trial failure" in result.errors[0]
    )
    summary = runner.get_summary()
    assert summary["agents_tested"] == ["a"] and summary["success_rate"] == 0.5
    assert summary["completed"] == summary["scored"] == 1
    first, second = summary["scenario_results"]
    assert first["metrics"] == {"score": 0.0} and second["metrics"] == {}
    assert trial.closed == trial.attempts == 2
    first["metrics"]["score"] = 1000
    assert runner.get_summary()["scenario_results"][0]["metrics"]["score"] == 0
    path = await runner.save_results()
    assert path == tmp_path / "batch.json"
    data = path.read_text(encoding="utf-8")
    assert "only-use-in-memory" not in data
    assert json.loads(data) == result.to_dict()


@pytest.mark.asyncio
async def test_plan_order_filtering_and_explicit_all_agents():
    runner, trial = fixtures()
    config = plan("ok", "error", "ok", run_all_agents=True)
    config["scenarios"][1]["enabled"] = False
    config["agents"].insert(1, {"id": "skipped", "enabled": False})
    result = await runner.run_benchmark(config)
    rows = result.results["scenario_results"]
    assert [(r["scenario_id"], r["agent_id"]) for r in rows] == [
        ("episode-1", "a"),
        ("episode-1", "b"),
        ("episode-3", "a"),
        ("episode-3", "b"),
    ]
    assert trial.closed == 4 and result.overall_score == -1.5
    assert runner.get_summary()["agents_tested"] == ["a", "b"]
    unscored = await runner.run_benchmark(plan("unscored"))
    assert unscored.success and unscored.overall_score is None
    assert runner.get_summary()["scored"] == 0


@pytest.mark.asyncio
async def test_requested_metrics_and_actual_plan_validation():
    runner, trial = fixtures()
    validator = Limit(1)
    runner.register_validator(validator)
    runner.register_metric(Margin())
    config = plan()
    config["metrics"] = {"margin": True, "unused": {"enabled": False}}
    result = await runner.run_benchmark(config)
    assert validator.calls == [0] and not result.success
    row = result.results["scenario_results"][0]
    assert row["metrics"] == {"score": 0, "margin": 0}
    assert row["metric_results"]["validation_results"][0]["result"] is False
    assert result.overall_score is None
    result = await runner.run_benchmark({**config, "enable_validation": False})
    assert result.success and result.overall_score == 0 and validator.calls == [0]
    with pytest.raises(BenchmarkError, match="unknown"):
        await runner.run_benchmark({**config, "metrics": ["unknown"]})
    assert trial.closed == 2


@pytest.mark.asyncio
async def test_native_agent_result_and_parameters_are_observed_through_the_plan():
    class Measured(BaseScenario):
        async def update_tick(self, tick, state):
            self.current = state["actions"]["a"]["price"] + state["parameters"]["fee"]

        async def evaluate_agent_performance(self, agent_id):
            return {"score": self.current, "units": self.current_tick}

    shop = Measured(
        ScenarioConfig(
            name="shop",
            description="fixture",
            domain="retail",
            duration_ticks=2,
            parameters={"fee": 2},
        )
    )
    runner = engine()
    runner.register_scenario(shop)
    runner.register_agent(Seller("a", 1))
    config = plan()
    config["scenarios"][0]["parameters"] = {"fee": 3}
    report = await runner.run_benchmark(config)
    assert report.overall_score == 4, report.errors
    assert report.results["scenario_results"][0]["metrics"] == {"score": 4, "units": 2}
    assert not shop.is_initialized


@pytest.mark.asyncio
async def test_retries_require_opt_in_and_call_teardown_for_each_attempt():
    runner, trial = fixtures()
    report = await runner.run_benchmark(plan("retry"))
    assert not report.success and trial.closed == 1
    runner, trial = fixtures()
    report = await runner.run_benchmark(
        plan("retry", retry_on_failure=True, max_retries=1)
    )
    assert report.success and trial.closed == 2
    assert report.results["scenario_results"][0]["attempts"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["max_duration", "timeout"])
async def test_timeouts_preserve_rows_and_partial_progress(limit):
    runner, trial = fixtures()
    result = await asyncio.wait_for(
        runner.run_benchmark(plan("ok", "wait", "ok", **{limit: 0.08})), 2
    )
    assert result.status == BenchmarkStatus.TIMEOUT
    assert not result.success and result.overall_score is None
    rows = result.results["scenario_results"]
    if limit == "max_duration":
        assert trial.closed == 2 and rows[-1]["attempts"] == 0
    else:
        assert trial.closed == 3 and rows[-1]["status"] == "completed"
    assert (
        len(rows) == 3
        and rows[1]["status"] == "timeout"
        and rows[0]["metrics"]["score"] == 0
    )
    assert not runner.active_runs


@pytest.mark.asyncio
async def test_manual_stop_keeps_one_history_entry_and_prevents_overlapping_reuse():
    runner, trial = fixtures()
    task = asyncio.create_task(runner.run_benchmark(plan("wait", "ok")))
    await asyncio.wait_for(trial.started.wait(), 2)
    assert runner.get_benchmark_status("batch")["status"] == BenchmarkStatus.RUNNING
    with pytest.raises(BenchmarkError):
        await runner.run_benchmark(plan())
    with pytest.raises(BenchmarkError):
        await runner.run_benchmark({**plan(), "benchmark_id": "other"})
    assert runner.stop_benchmark("batch")
    assert not runner.stop_benchmark("batch")
    result = await asyncio.wait_for(task, 2)
    assert result.status == BenchmarkStatus.STOPPED and not result.success
    assert trial.closed == 1
    assert runner.list_benchmarks() == [runner.get_benchmark_status("batch")]
    assert not runner.stop_benchmark("batch")
    await runner.run_benchmark(plan())
    assert runner.get_benchmark_status("batch")["status"] == BenchmarkStatus.COMPLETED
    assert len(runner.completed_runs) == 2
    assert runner.get_benchmark_status("other")["status"] == BenchmarkStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_external_cancellation_propagates_and_releases_shared_scenario():
    runner, trial = fixtures()
    task = asyncio.create_task(runner.run_benchmark(plan("wait")))
    await asyncio.wait_for(trial.started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert trial.closed == 1 and not runner.active_runs
    assert runner.get_summary()["status"] == "stopped"
    assert (await runner.run_benchmark(plan())).success


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"irrelevant": "anything"},
        {"status": "failed", "metrics": {"score": 21}},
        {"status": "ok", "success": False},
        {"metrics": {"score": True}},
        {"metrics": {"score": float("inf")}},
        {"metrics": {"score": None}},
        {"score": 5, "metrics": {"score": 0}},
        {"metrics": {"aggregated": {"score": "5"}}},
        {"status": "ok", "agent_id": "wrong"},
        {"run_number": 7, "status": "ok"},
    ],
)
async def test_malformed_or_unsuccessful_trial_cannot_receive_a_score(payload):
    runner, trial = fixtures()
    trial.run = lambda **kwargs: payload
    report = await runner.run_benchmark(plan())
    assert not report.success and report.overall_score is None
    assert report.errors and trial.closed == 1


@pytest.mark.asyncio
async def test_file_config_model_and_config_manager_use_the_same_run_contract(tmp_path):
    from benchmarking.config.manager import ConfigurationManager
    from benchmarking.config.pydantic_config import BenchmarkConfig as FileConfig

    manager = ConfigurationManager(config_dir=str(tmp_path / "plans"))
    config = FileConfig.model_validate(
        {
            "benchmark_id": "file",
            "name": "orders",
            "scenarios": [{"name": "shop"}],
            "agents": [{"agent_id": "a"}],
            "metrics": {"custom_metrics": ["margin"]},
            "execution": {
                "num_runs": 2,
                "output_dir": str(tmp_path),
                "timeout_seconds": 2,
            },
        }
    )
    runner = BenchmarkEngine(manager)
    runner.register_agent(Seller("a", 3))
    runner.register_scenario(Trial())
    runner.register_metric(Margin())
    result = await runner.run_benchmark(config)
    assert result.success and result.overall_score == 3, result.errors
    assert result.results["aggregates"]["runs"] == 2
    assert [r["run_number"] for r in result.results["scenario_results"]] == [1, 2]
    assert result.metric_names == ["score", "margin"]
    assert await runner.save_results() == tmp_path / "file.json"


@pytest.mark.asyncio
async def test_registry_factories_produce_independent_parallel_calls(monkeypatch):
    from benchmarking.agents import registry as agents
    from benchmarking.scenarios import registry as scenarios

    starts = []
    release = asyncio.Event()

    class Barrier:
        async def run(self, agent, run_number):
            starts.append(run_number)
            if len(starts) == 2:
                release.set()
            await asyncio.wait_for(release.wait(), 1)
            return {
                "agent_id": agent.agent_id,
                "run_number": run_number,
                "score": float(run_number),
            }

    registry = agents.AgentRegistry()
    registry.register_agent(
        agents.AgentDescriptor(
            slug="local",
            display_name="Offline",
            constructor=lambda config: Seller(config["id"]),
        )
    )
    monkeypatch.setattr(agents, "agent_registry", registry)
    monkeypatch.setattr(scenarios.scenario_registry, "_scenarios", {"shop": Barrier})
    config = plan("ok", "ok", "ok")
    config["agents"] = [{"framework": "local", "id": "main"}]
    config["environment"] = {"parallel_execution": True, "max_workers": 2}
    result = await engine().run_benchmark(config)
    assert result.success and result.overall_score == 2, result.errors
    assert [r["metrics"]["score"] for r in result.results["scenario_results"]] == [
        1,
        2,
        3,
    ]
    assert result.agent_ids == ["main"] and len(starts) == 3


@pytest.mark.asyncio
async def test_unknown_registration_and_missing_validator_fail_closed():
    runner, trial = fixtures()
    config = plan()
    with pytest.raises(BenchmarkError, match="validator"):
        await runner.run_benchmark({**config, "enable_validation": True})
    with pytest.raises(BenchmarkError, match="missing"):
        await runner.run_benchmark({**config, "validators": ["missing"]})
    missing = await runner.run_benchmark(
        {**config, "agents": [{"id": "no-such-agent-in-this-fixture"}]}
    )
    assert not missing.success and missing.overall_score is None
    assert trial.attempts == 0


@pytest.mark.asyncio
async def test_bad_boolean_flags_do_not_schedule_unrequested_trials():
    runner, trial = fixtures()
    for options in [
        {"run_all_agents": "false"},
        {"num_runs": 0},
        {"retry_on_failure": "no"},
        {"parallel_execution": 1},
    ]:
        with pytest.raises(BenchmarkError):
            await runner.run_benchmark(plan(**options))
    assert trial.attempts == 0


@pytest.mark.asyncio
async def test_saved_results_are_retryable_and_use_a_single_basename(tmp_path):
    runner, _ = fixtures()
    with pytest.raises(BenchmarkError):
        await runner.save_results()
    await runner.run_benchmark(plan(output_dir=str(tmp_path)))
    target = await runner.save_results()
    initial = target.read_bytes()
    assert await runner.save_results() == target
    with pytest.raises(ValueError):
        runner._write(target, {"value": float("nan")})
    assert target.read_bytes() == initial
    await runner.run_benchmark(
        {**plan(output_dir=str(tmp_path)), "benchmark_id": "../outside"}
    )
    with pytest.raises(BenchmarkError):
        await runner.save_results()
    assert not (tmp_path.parent / "outside.json").exists()


class LevelForecast:
    agent_id = "baseline"

    def __init__(self, offset: int = 0):
        self.offset = offset
        self.history: list[list[dict[str, int]]] = []

    async def decide(self, data):
        self.history.append(data["historical_sales"])
        last = self.history[-1][-1]["sales"] + self.offset
        return {"forecast": [last] * data["forecast_horizon_ticks"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [0, 3])
async def test_builtin_flat_demand_observes_actual_forecast_error(offset):
    runner = engine()
    baseline = LevelForecast(offset)
    runner.register_agent(baseline)
    config = plan()
    config["scenarios"] = [
        {
            "type": "demand_forecasting",
            "name": "flat",
            "duration_ticks": 1,
            "historical_data_points": 7,
            "forecast_horizon_ticks": 4,
            "demand_variability": 0,
        }
    ]
    config["agents"] = [{"id": "baseline"}]
    report = await runner.run_benchmark(config)
    assert report.success, report.errors
    row = report.results["scenario_results"][0]
    assert len(baseline.history) == 1 and len(baseline.history[0]) == 7
    assert (
        row["metrics"]["forecast_sum"] - row["metrics"]["actual_sales_sum"]
        == 4 * offset
    )
    assert row["metrics"]["mean_absolute_error"] == offset
    assert report.overall_score is None


@pytest.mark.asyncio
async def test_price_probe_exposes_rejected_margin_and_trace():
    from scripts import benchmark_probe

    rows = await benchmark_probe.run()
    assert benchmark_probe.check(rows)
    rows[1]["overall_score"] = rows[1]["margin"]
    assert not benchmark_probe.check(rows)


def test_aggregate_separates_failed_runs_and_preserves_measurements():
    from datetime import datetime, timezone
    from benchmarking.core.results import (
        AgentRunResult,
        BenchmarkResult,
        ScenarioResult,
    )

    now = datetime.now(timezone.utc)

    def observation(value, success):
        return AgentRunResult.from_observations(
            agent_id="desk",
            scenario_name="order",
            run_number=1,
            start_time=now,
            end_time=now,
            duration_seconds=0,
            success=success,
            metrics={"score": value, "empty": None, "stockout": False},
        )

    accepted, failed = observation(2, True), observation(100, False)
    assert accepted.observations == {"stockout": False, "empty": None}
    assert AgentRunResult.from_dict(accepted.to_dict()) == accepted
    scenario = ScenarioResult("order", now, now, 0, [accepted, failed])
    assert scenario.calculate_aggregate_metrics()["score"]["mean"] == 2
    summary = BenchmarkResult(
        "trial", "sample", now, now, 0, [scenario]
    ).calculate_summary_statistics()
    assert summary["agent_performance"]["desk"]["metrics"]["score"]["mean"] == 2
    assert summary["successful_runs"] == summary["failed_runs"] == 1


@pytest.mark.asyncio
async def test_unnamed_sync_run_writes_real_hook_output(tmp_path):
    path = tmp_path / "summary.json"
    runner = engine(save_results=True, results_file=str(path))
    shop = Store()
    result = await runner.run_scenario(shop, [Seller()])
    assert result["success"]
    record = json.loads(path.read_text(encoding="utf-8"))["benchmark_results"][0]
    assert record["overall_score"] == 9 and record["results"]["run"]["total_ticks"] == 3
