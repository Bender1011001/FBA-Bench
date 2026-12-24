"""Exercise the published YAML layouts and the boundary between inputs and results."""

import copy
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scenarios.scenario_framework import ScenarioConfig, ScenarioFramework

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "configs/clearml_smoketest.yaml"
SCENARIOS = ROOT / "src/scenarios"


@pytest.fixture
def data():
    return yaml.safe_load(PLAN.read_text(encoding="utf8"))


def test_product_and_constraint_rules_belong_to_each_loaded_config(data):
    data["product_catalog"] = [
        {"name": "desk lamp", "base_price": 22, "category": "home_goods", "variants": 2}
    ]
    original = copy.deepcopy(data)
    config = ScenarioConfig(data)
    assert (
        config.generate_market_conditions("hyper_competitive")["competition_level"]
        == "intense"
    )
    products = config.define_product_catalog(["home_goods", "apparel"], "medium_sku")
    assert len(products) == 1
    assert len(products[0]["variants"]) == 3
    assert config.configure_agent_constraints(0)["initial_capital"] == 50000
    assert config.configure_agent_constraints(0)["max_debt_ratio"] == 0.8
    assert data == original
    assert config.config_data["product_catalog"][0]["variants"] == 2


def test_previews_do_not_count_as_executions():
    framework = ScenarioFramework()
    key = framework.create_scenario(
        {
            "name": "Receive",
            "category": "orders",
            "steps": [{"name": "inspect"}, {"name": "accept"}],
        }
    )
    preview = framework.execute_scenario(key)
    assert preview["status"] == "planned"
    assert framework.get_scenario_execution_history(key) == []
    seen = []

    def handler(step, params):
        seen.append(step["name"])
        return {"status": "success", "outcome": params["units"]}

    result = framework.execute_scenario(key, {"units": 3}, step_handler=handler)
    assert seen == ["inspect", "accept"]
    assert result["outcomes"] == [3, 3]
    assert framework.generate_scenario_report(key)["statistics"]["success_rate"] == 1

    def broken(step, params):
        raise RuntimeError("missing scanner")

    result = framework.execute_scenario(key, step_handler=broken)
    assert result["status"] == "failed"
    assert len(result["results"]) == 1
    assert "missing scanner" in result["results"][0]["error"]
    assert framework.generate_scenario_report(key)["statistics"]["success_rate"] == 0.5


def test_all_shipped_layouts_load_with_finite_horizons(tmp_path):
    from scenarios.scenario_engine import ScenarioEngine

    engine = ScenarioEngine()
    paths = sorted(SCENARIOS.rglob("*.yaml"))
    assert len(paths) == 13
    for path in [*paths, PLAN]:
        config = engine.load_scenario(str(path))
        assert config.validate_scenario_consistency(), path
        data = config.config_data
        assert (
            type(data["difficulty_tier"]) is int and 0 <= data["difficulty_tier"] <= 3
        )
        assert data["expected_duration"] > 0
        assert (
            engine.initialize_scenario_environment(config)["constraints"].get(
                "initial_capital", 1
            )
            > 0
        )
        output = tmp_path / path.name
        config.to_yaml(str(output))
        assert engine.load_scenario(str(output)).config_data == data


@pytest.mark.parametrize(
    "key,value",
    [
        ("expected_duration", True),
        ("expected_duration", -1),
        ("difficulty_tier", False),
        ("difficulty_tier", "unknown"),
        ("agent_constraints", {"initial_capital": -10}),
        ("external_events", [{"tick": 0}]),
        ("external_events", [{"tick": "1"}]),
        ("success_criteria", {"profit_target": float("nan")}),
        ("success_criteria", [{"metric": "x", "condition": "!", "value": 4}]),
        (
            "multi_agent_config",
            {
                "num_agents": 2,
                "agent_roles": [{"name": "only"}],
                "interaction_mode": "a",
            },
        ),
    ],
)
def test_invalid_layout_does_not_replace_last_good_load(data, tmp_path, key, value):
    from scenarios.scenario_engine import ScenarioEngine

    engine = ScenarioEngine()
    good = engine.load_scenario(str(PLAN))
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump({**data, key: value}), encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        engine.load_scenario(str(path))
    assert engine.current_scenario is good


@pytest.mark.asyncio
async def test_no_observations_no_score_and_no_profit():
    from scenarios.scenario_engine import ScenarioEngine

    engine = ScenarioEngine()
    result = await engine.run_simulation(str(PLAN), {})
    assert result["success_status"] == "not_evaluated"
    assert result["success"] is None
    assert result["metrics"]["total_profit"] is None
    assert result["composite_score"] is None
    assert result["final_state"] == {}
    assert [v["tick"] for v in result["events"]] == [5]
    assert result["simulation_duration"] == 10
    assert result["warnings"] == []
    with pytest.raises(ValueError, match="step"):
        await engine.run_simulation(str(PLAN), {"seller": object()})


@pytest.mark.asyncio
async def test_goal_never_creates_revenue_or_an_observation(data, tmp_path):
    from scenarios.scenario_engine import ScenarioEngine

    data["success_criteria"] = {"profit_target_min": 100}
    data["deterministic_profit_shaping"] = True
    path = tmp_path / "prices.yaml"
    engine = ScenarioEngine()
    outputs = []
    for threshold in (100, 1000):
        data["success_criteria"]["profit_target_min"] = threshold
        path.write_text(yaml.safe_dump(data), encoding="utf8")
        ticks = []

        async def step(tick, events, agents):
            ticks.append((tick, len(events)))
            return {"profit": agents["shop"] * tick}

        outputs.append(await engine.run_simulation(str(path), {"shop": 15}, step=step))
        assert ticks == [(t, int(t == 5)) for t in range(1, 11)]
    assert all("deterministic_profit_shaping" in str(r["warnings"]) for r in outputs)
    assert [r["metrics"]["total_profit"] for r in outputs] == [150, 150]
    assert [r["success"] for r in outputs] == [True, False]
    assert outputs[0]["final_state"] == outputs[1]["final_state"]
    assert outputs[0]["final_state"]["profit_history"] == list(range(15, 151, 15))
    assert json.loads(json.dumps(outputs, allow_nan=False)) == outputs


@pytest.mark.asyncio
async def test_future_event_is_recorded_without_mutating_source():
    from scenarios.scenario_engine import ScenarioEngine

    engine = ScenarioEngine()
    path = SCENARIOS / "business_types/boom_and_bust_cycle.yaml"
    run = await engine.run_simulation(str(path), {})
    assert [v["tick"] for v in run["events"]] == [180, 270]
    assert [v["tick"] for v in run["outside_horizon"]] == [390]
    assert run["warnings"]
    schedule = engine.current_scenario.config_data["external_events"]
    events = engine.inject_scenario_events(180, schedule)
    events[0]["impact"].clear()
    assert engine.inject_scenario_events(180, schedule)[0]["impact"]
    assert "triggered" not in schedule[0]


def test_scoring_boundaries_missing_values_and_unrecognized_comparators():
    from scenarios.scenario_engine import ScenarioEngine

    analyze = ScenarioEngine().analyze_scenario_results
    objectives = {
        "profit_target_min": 5,
        "stock_out_rate": 0.02,
        "survival_until_end": True,
        "defects_max": 2,
    }
    good = {
        "profit": 5,
        "stock_out_rate": 0.02,
        "survival_until_end": True,
        "defects": 2,
    }
    assert analyze(good, objectives)["success"] is True
    assert analyze({**good, "stock_out_rate": 0.021}, objectives)["success"] is False
    assert analyze({**good, "defects": 3}, objectives)["success"] is False
    assert analyze({"profit_target": 1000}, {"profit_target": 10})["success"] is None
    assert analyze({}, {})["success"] is None
    assert analyze({"profit": 2}, objectives)["success_status"] == "incomplete"
    criteria = [{"metric": "final_profit", "condition": ">", "value": 5}]
    assert analyze({"profit": 5}, criteria)["success"] is False
    assert analyze({"profit": 6}, criteria)["success"] is True
    for value in [True, "5", float("inf"), float("nan")]:
        with pytest.raises(ValueError, match="profit"):
            analyze({"profit": value}, criteria)
    with pytest.raises(ValueError, match="profit"):
        analyze({"profit": 4, "total_profit": 5}, criteria)
    with pytest.raises(ValueError, match="condition"):
        analyze({}, [{**criteria[0], "condition": "?"}])


def test_catalog_resolves_relative_to_the_package(tmp_path, monkeypatch):
    from scenarios.scenario_config import ScenarioConfigManager

    monkeypatch.chdir(tmp_path)
    manager = ScenarioConfigManager()
    names = [
        s.config_data["scenario_name"]
        for tier in range(4)
        for s in manager.get_scenarios_by_tier(tier)
    ]
    assert len(names) == len(set(names)) == len(manager.available_scenarios) == 13
    assert (
        manager.generate_dynamic_scenario("boom_and_bust_cycle", {}).config_data[
            "difficulty_tier"
        ]
        == 2
    )


def test_generators_honor_explicit_zeroes_and_short_horizons():
    from scenarios.scenario_generator import (
        GenerationConfig,
        ScenarioGenerator,
        ScenarioTemplate,
    )

    gen = ScenarioGenerator()
    cfg = GenerationConfig(
        3, ScenarioTemplate.EXPERT, seed=0, expected_duration=1, num_events=3
    )
    plan = gen.generate(cfg)
    assert gen.generate(cfg) == plan
    assert [e["tick"] for e in plan["external_events"]] == [1, 1, 1]
    assert gen.generate_for_tier(0, count=0) == []
    cfg = GenerationConfig(
        3,
        ScenarioTemplate.EXPERT,
        market_volatility=0,
        num_events=0,
        competition_level=0,
    )
    plan = gen.generate(cfg)
    assert plan["external_events"] == []
    assert (
        plan["market_conditions"]["market_volatility"]
        == plan["market_conditions"]["competition_level"]
        == 0
    )
    with pytest.raises(ValueError, match="expected_duration"):
        gen.generate(GenerationConfig(1, expected_duration=0))
    with pytest.raises(ValueError, match="tier"):
        gen.generate_for_tier(4)


def test_randomization_is_repeatable_and_has_no_shared_mutable_state():
    import random
    from scenarios.dynamic_generator import DynamicScenarioGenerator

    state = random.getstate()
    first = DynamicScenarioGenerator(seed=0)
    second = DynamicScenarioGenerator(seed=0)
    rules = {"market_conditions": {"competition_levels": {"choices": ["intense"]}}}
    original = first.generate_scenario("boom_and_bust_cycle", rules)
    assert (
        second.generate_scenario("boom_and_bust_cycle", rules).config_data
        == original.config_data
    )
    assert original.config_data["market_conditions"]["competition_levels"] == "intense"
    baseline = copy.deepcopy(original.config_data)
    for i in range(4):
        scaled = first.scale_difficulty(original, i)
        assert scaled.config_data["difficulty_tier"] == i
        assert original.config_data == baseline
    assert random.getstate() == state
    with pytest.raises(ValueError, match="choices"):
        first.randomize_parameters({"region": "x"}, {"region": {"choices": []}})


def test_reports_cannot_change_recorded_results():
    framework = ScenarioFramework()
    key = framework.create_scenario({"name": "T", "category": "a", "steps": [{}]})
    framework.execute_scenario(key, step_handler=lambda *_: {"status": "success"})
    framework.get_scenario_execution_history(key)[0]["status"] = "failed"
    framework.generate_scenario_report(key)["execution_history"][0]["status"] = "failed"
    assert framework.generate_scenario_report(key)["statistics"]["success_rate"] == 1


def test_nested_targets_and_interval_minimum_need_real_observations():
    from scenarios.scenario_engine import ScenarioEngine

    analyze = ScenarioEngine().analyze_scenario_results
    goals = {
        "market_share": {"min": 0.15, "initial_base": 0.24},
        "cash_reserve_min": 100,
    }
    assert analyze({"cash_reserve": 110}, goals)["success_status"] == "not_evaluated"
    assert (
        analyze({"market_share": 0.18, "cash_reserve_min": 99}, goals)["success"]
        is False
    )
    assert (
        analyze({"market_share": 0.18, "cash_reserve_min": 100}, goals)["success"]
        is True
    )


@pytest.mark.asyncio
async def test_replay_is_insulated_from_step_mutations_and_observes_aliases():
    from scenarios.scenario_engine import ScenarioEngine

    engine = ScenarioEngine()

    def mutate(tick, events, agents):
        if events:
            events.clear()
        if tick == 1:
            with pytest.raises(RuntimeError, match="active"):
                engine.load_scenario(str(PLAN))
        return {"final_profit": tick}

    outcome = await engine.run_simulation(str(PLAN), {}, step=mutate)
    assert len(outcome["events"]) == 1
    assert outcome["final_state"]["profit_history"] == list(range(1, 11))


SMOKE = ROOT / "scripts/smoke_clearml_run.py"
EPISODES = ROOT / "scripts/run_gpt5_learning_benchmark.py"
ANALYZE = ROOT / "src/benchmarking/integration/analyze_gpt5_learning.py"
EXAMPLE = ROOT / "tests/fixtures/scenarios/three_observations.json"


def invoke(cwd, script, *args, error=False):
    process = subprocess.run(
        [sys.executable, "-I", str(script), "--json", *map(str, args)],
        capture_output=True,
        cwd=cwd,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert process.returncode == int(error), process.stderr
    assert "was never awaited" not in process.stderr
    return json.loads(process.stderr if error else process.stdout)


def test_both_clis_preview_offline_and_leave_no_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("CLEARML_API_SECRET_KEY", "test-setting-value")
    check = invoke(tmp_path, SMOKE, "--print-env")
    assert check["mode"] == "schedule" and check["success_status"] == "not_evaluated"
    assert check["configured"]["CLEARML_API_SECRET_KEY"] is True
    assert "test-setting-value" not in str(check)
    assert (check["ticks"], check["events"], check["tracking"]) == (10, 1, False)
    preview = invoke(tmp_path, EPISODES)
    assert preview["mode"] == "plan"
    assert preview["episode_ids"] == list(range(1, 13))
    assert list(tmp_path.iterdir()) == []


def test_scored_episode_example_and_reports_use_measurements(tmp_path):
    args = [
        "--observations",
        EXAMPLE,
        "--output-dir",
        tmp_path,
        "--episodes",
        "3",
        "--seed",
        "1337",
        "--agent-id",
        "fixture",
    ]
    check = invoke(tmp_path, EPISODES, *args)
    folder = Path(check["results_dir"])
    assert folder.parent == tmp_path and check["episodes_run"] == 3
    assert check["profit_series"] == [4999, 5000, 5001]
    assert len(list(folder.glob("run_episode_*.json"))) == 3
    with (folder / "metrics.csv").open(newline="", encoding="utf8") as file:
        rows = list(csv.DictReader(file))
    assert [r["success"] for r in rows] == ["0", "1", "0"]
    assert all(r["market_share"] == r["simulation_duration"] == "" for r in rows)
    report = invoke(tmp_path, ANALYZE, "--results-dir", folder)
    assert report["profit"]["slope"] == 1
    assert report["market_share"] == {"slope": None, "end": None, "observations": 0}
    assert report["success_rate"] == pytest.approx(1 / 3)
    assert (
        json.loads((folder / "analysis_report.json").read_text(encoding="utf8"))
        == report
    )
    assert Path(invoke(tmp_path, EPISODES, *args)["results_dir"]) != folder
    assert (
        json.loads((folder / "analysis_report.json").read_text(encoding="utf8"))
        == report
    )


@pytest.mark.parametrize(
    "problem,expected",
    [
        ("partial", "Missing episodes"),
        ("duplicate", "Duplicate"),
        ("invalid", "Non-finite"),
        ("absent", "profit"),
        ("seed", "seed"),
        ("error", "completed"),
        ("criteria", "customer_satisfaction"),
    ],
)
def test_bad_episode_batch_writes_nothing(tmp_path, problem, expected):
    items = json.loads(EXAMPLE.read_text(encoding="utf8"))
    item = items[1]
    if problem == "partial":
        items.pop()
    elif problem == "duplicate":
        item["episode"] = 1
    elif problem == "invalid":
        item["final_state"]["profit"] = float("nan")
    elif problem == "absent":
        del item["final_state"]["profit"]
    elif problem == "seed":
        item["seed"] = 99
    elif problem == "error":
        item["error"] = "upstream error"
    elif problem == "criteria":
        del item["final_state"]["customer_satisfaction"]
    src = tmp_path / "sample.json"
    src.write_text(json.dumps(items), encoding="utf8")
    error = invoke(
        tmp_path,
        EPISODES,
        "--observations",
        src,
        "--episodes",
        3,
        "--seed",
        1337,
        "--output-dir",
        "runs",
        error=True,
    )
    assert expected in error["error"]
    assert not (tmp_path / "runs").exists()


def test_analysis_uses_real_episode_distance_and_keeps_blanks(tmp_path):
    src = tmp_path / "metrics.csv"
    src.write_text(
        "episode,profit,market_share,success\n5,6,,1\n2,0,0.11,0\n", encoding="utf8"
    )
    report = invoke(tmp_path, ANALYZE, "--results-dir", tmp_path)
    assert report["profit"]["pct_change"] is None
    assert report["profit"]["slope"] == 2
    assert report["profit"]["series"] == [0, 6]
    assert report["market_share"] == {"slope": None, "end": None, "observations": 1}
    (tmp_path / "summary.json").write_text('{"episodes_run":3}', encoding="utf8")
    error = invoke(tmp_path, ANALYZE, "--results-dir", tmp_path, error=True)
    assert "episodes_run" in error["error"]


@pytest.mark.parametrize(
    "row", ["1,,0", "1,nan,1", "1,45,", "1,0,False", "1,-2,1\n1,3,1", "1,1,1,excess"]
)
def test_invalid_csv_is_never_converted_to_zero(tmp_path, row):
    (tmp_path / "metrics.csv").write_text(
        f"episode,profit,success\n{row}\n", encoding="utf8"
    )
    error = invoke(tmp_path, ANALYZE, "--results-dir", tmp_path, error=True)
    assert error["error"]
    assert not (tmp_path / "analysis_report.json").exists()
    assert not (tmp_path / "metrics_enhanced.csv").exists()


def test_initialized_environment_retains_measured_inputs(data):
    from scenarios.scenario_engine import ScenarioEngine

    market = {"competition_level": 0, "market_volatility": 0.4, "custom": {"items": []}}
    data["market_conditions"] = market
    data["product_catalog"] = [
        {
            "name": "Pad",
            "category": "home_goods",
            "base_price": 10.5,
            "variants": [{"variant_id": "private-label", "color": "blue"}],
        }
    ]
    config = ScenarioConfig(data)
    env = ScenarioEngine().initialize_scenario_environment(config)
    assert all(env["market_conditions"][key] == value for key, value in market.items())
    assert env["products"][0]["variants"] == data["product_catalog"][0]["variants"]
    env["market_conditions"]["custom"]["items"].append(2)
    assert config.config_data["market_conditions"] == market
    data["market_conditions"]["market_volatility"] = True
    with pytest.raises(ValueError, match="market_volatility"):
        ScenarioConfig(data)


@pytest.mark.parametrize("metric", ["platform_profit", "joint_profit"])
def test_named_profit_targets_do_not_count_as_observations(metric):
    from scenarios.scenario_engine import ScenarioEngine

    goal = {metric + "_target": 20}
    analyze = ScenarioEngine().analyze_scenario_results
    assert analyze(dict(goal), goal)["success"] is None
    assert analyze({metric: 21}, goal)["success"] is True
    assert analyze({metric: 19}, goal)["success"] is False


@pytest.mark.asyncio
async def test_all_shipped_schedules_are_unscored_without_input():
    from scenarios.scenario_engine import ScenarioEngine

    for path in sorted(SCENARIOS.rglob("*.yaml")):
        engine = ScenarioEngine()
        result = await engine.run_simulation(str(path), {})
        config = engine.current_scenario.config_data
        assert result["success"] is None and result["composite_score"] is None
        assert result["metrics"]["total_profit"] is None and result["final_state"] == {}
        expected = sorted(
            (
                e
                for e in config["external_events"]
                if e["tick"] <= config["expected_duration"]
            ),
            key=lambda e: e["tick"],
        )
        assert result["events"] == expected
        assert len(result["events"]) + len(result["outside_horizon"]) == len(
            config["external_events"]
        )
        for row in result["criteria"]:
            assert row["actual"] is None and row["met"] is None
            if "_target" in row["metric"]:
                copied = {row["metric"]: row["target"]}
                replay = engine.analyze_scenario_results(copied, copied)
                assert (
                    replay["success"] is None
                    and replay["criteria"][0]["actual"] is None
                )
        json.dumps(result, allow_nan=False)
