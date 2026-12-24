"""Preview the legacy episode plan or score supplied observations. No model is called."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from scenarios.observations import number
from scenarios.scenario_engine import ScenarioEngine

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLAN = ROOT / "config_storage/simulations/gpt5_learning_full.yaml"
OPTIONAL = (
    "market_share",
    "inventory_turnover_rate",
    "stock_out_rate",
    "customer_satisfaction",
    "on_time_delivery_rate",
)


def read_plan(args: argparse.Namespace, engine: ScenarioEngine) -> dict[str, Any]:
    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("base_parameters"), dict):
        raise ValueError("The config needs base_parameters.scenario_file")
    source = cfg["base_parameters"].get("scenario_file")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Specify base_parameters.scenario_file in --config")
    # Resolve adjacent custom scenarios before the package alias.
    local = args.config.resolve().parent / source
    scenario = engine.load_scenario(
        str(local) if local.is_file() else source
    ).config_data
    sweep = cfg.get("parameter_sweep", {})
    if not isinstance(sweep, dict):
        raise ValueError("parameter_sweep must be a mapping")
    episodes: Any
    if args.episodes is not None:
        episodes = list(range(1, args.episodes + 1))
    else:
        episodes = sweep.get("episode")
    if (
        not isinstance(episodes, list)
        or not episodes
        or any(type(e) is not int or e < 1 for e in episodes)
        or len(set(episodes)) != len(episodes)
    ):
        raise ValueError(
            "Use --episodes N with N positive or specify unique positive parameter_sweep.episode IDs"
        )
    seeds = sweep.get("seed", [])
    if not isinstance(seeds, list) or any(type(v) is not int for v in seeds):
        raise ValueError("parameter_sweep.seed must be a list of integers")
    if args.seed is not None:
        seeds = [args.seed]
    out = cfg.get("output", {})
    if not isinstance(out, dict) or not isinstance(out.get("base_dir", ""), str):
        raise ValueError("Use a path string for output.base_dir")
    if not args.output_dir:
        args.output_dir = Path(out.get("base_dir") or "results/gpt5_learning_full")
    return {
        "experiment_name": str(cfg.get("experiment_name", "gpt5_learning_full")),
        "scenario": scenario["scenario_name"],
        "episode_ids": sorted(episodes),
        "planned_seeds": seeds,
        "agent_id": args.agent_id,
        "criteria": scenario["success_criteria"],
        "input": "A JSON array of {episode, final_state, optional seed}. Supply profit and every criterion in final_state.",
    }


def invalid_constant(value: str) -> None:
    raise ValueError(f"Non-finite observation {value}")


def score(
    engine: ScenarioEngine, plan: dict[str, Any], path: Path, seed: int | None
) -> list[dict[str, Any]]:
    observations = json.loads(
        path.read_text(encoding="utf-8"), parse_constant=invalid_constant
    )
    if not isinstance(observations, list):
        raise ValueError("--observations needs a JSON array of episode records")
    results = {}
    expected = set(plan["episode_ids"])
    for item in observations:
        if not isinstance(item, dict) or type(item.get("episode")) is not int:
            raise ValueError("Every record needs an integer episode ID")
        ep = item["episode"]
        if ep in results or ep not in expected:
            raise ValueError(
                f"Duplicate or unexpected episode {ep}. Check --episodes against the plan"
            )
        observed_seed = item.get("seed")
        if "seed" in item and type(observed_seed) is not int:
            raise ValueError(f"Episode {ep} needs an integer seed when supplied")
        if seed is not None and observed_seed != seed:
            raise ValueError(
                f"Episode {ep} has no matching measurement for --seed {seed}"
            )
        if item.get("error") is not None or item.get("status", "completed") not in (
            "completed",
            "success",
            "ok",
        ):
            raise ValueError(f"Episode {ep} needs a completed observation")
        state = item.get("final_state")
        if not isinstance(state, dict):
            raise ValueError(f"Episode {ep} needs a final_state mapping")
        try:
            result = engine.analyze_scenario_results(state, plan["criteria"])
            profit = number(result["metrics"]["total_profit"], "profit")
            missing = [r["metric"] for r in result["criteria"] if r["actual"] is None]
            if result["success"] is None:
                raise ValueError(
                    f"Missing measured criteria {missing}. Check the preview for the required fields"
                )
            optional = {
                name: number(state[name], name) if state.get(name) is not None else None
                for name in OPTIONAL
            }
            duration = item.get("simulation_duration")
            if duration is not None and (type(duration) is not int or duration < 1):
                raise ValueError(
                    "simulation_duration must be a positive number of ticks"
                )
        except ValueError as exc:
            raise ValueError(f"Episode {ep}: {exc}") from exc
        kpis = {
            "profit": profit,
            **optional,
            "success": int(result["success"]),
            "composite_score": result["composite_score"],
            "bonus_score": result["bonus_score"],
            "simulation_duration": duration,
        }
        results[ep] = {
            "episode": ep,
            "seed": observed_seed,
            "kpis": kpis,
            "assessment": result,
        }
    if results.keys() != expected:
        raise ValueError(
            f"Missing episodes {sorted(expected-results.keys())}. Supply the full requested run"
        )
    return [results[ep] for ep in plan["episode_ids"]]


def persist(
    base: Path, plan: dict[str, Any], runs: list[dict[str, Any]]
) -> dict[str, Any]:
    base = base.resolve()
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix=".episode-") as folder:
        staging = Path(folder)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        dest = base / f"episodes-{timestamp}"
        summary = {
            **plan,
            "mode": "observations",
            "episodes_run": len(runs),
            "results_dir": str(dest),
            "profit_series": [r["kpis"]["profit"] for r in runs],
            "runs": [],
        }
        rows = []
        for run in runs:
            filename = f"run_episode_{run['episode']}.json"
            (staging / filename).write_text(
                json.dumps(run, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
            summary["runs"].append(
                {k: run[k] for k in ("episode", "seed", "kpis")}
                | {"artifact": filename}
            )
            rows.append({"episode": run["episode"], **run["kpis"], "seed": run["seed"]})
        with (staging / "metrics.csv").open(
            "w", newline="", encoding="utf-8"
        ) as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        (staging / "summary.json").write_text(
            json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        staging.rename(dest)
    return {
        k: summary[k] for k in ("mode", "episodes_run", "results_dir", "profit_series")
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_PLAN,
        help="Experiment YAML with a scenario_file and episode IDs",
    )
    parser.add_argument(
        "--episodes",
        type=int,
        help="Score episodes 1 through N instead of the configured IDs",
    )
    parser.add_argument("--seed", type=int, help="Require this seed on every episode")
    parser.add_argument(
        "--output-dir", type=Path, help="Base directory for a new results folder"
    )
    parser.add_argument(
        "--agent-id", default="advanced_agent", help="Label for the supplied records"
    )
    parser.add_argument(
        "--observations",
        type=Path,
        help="JSON file of recorded episodes. Omit to preview the plan",
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON summary")
    args = parser.parse_args()
    try:
        engine = ScenarioEngine()
        plan = read_plan(args, engine)
        if args.observations is None:
            result = {"mode": "plan", **plan}
            message = f"{len(plan['episode_ids'])} planned episodes for {plan['scenario']}. No model ran. Pass --observations to score recorded outcomes.\n{plan['input']}"
        else:
            runs = score(engine, plan, args.observations, args.seed)
            result = persist(args.output_dir, plan, runs)
            message = f"Scored {len(runs)} supplied episodes. Results in {result['results_dir']}"
        print(json.dumps(result, allow_nan=False) if args.json else message)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        print(
            (
                json.dumps({"error": str(exc)})
                if args.json
                else f"Cannot score episodes. {exc}"
            ),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
