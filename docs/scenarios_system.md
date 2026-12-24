# Scenario replay and scoring

A YAML scenario describes a market, scheduled events and goals. To see how prices affect demand and inventory, open [Studio](https://fbabench.com/studio/). It runs its own T2 market. The tools below check event timing and score observations supplied by a caller.

## Try the two offline checks

Use the [development environment](../DEV_SETUP.md) and run these commands from the repository root.

```sh
poetry run python scripts/smoke_clearml_run.py --json
poetry run python scripts/run_gpt5_learning_benchmark.py --json
```

The first command replays ten ticks with one event at tick five. It reports `not_evaluated` because the schedule contains no observations. The second shows a historical twelve-episode plan. Neither calls a model, writes results or requires tracking credentials. The smoke script can use the optional [ClearML SDK](https://clear.ml/docs/latest/docs/references/sdk/task/) if you explicitly request `--track` or `--enqueue`. The latter submits a job to a configured queue.

## Score three synthetic episodes

The [fixture](../tests/fixtures/scenarios/three_observations.json) isolates the decision at the threshold. The Tier 1 plan requires profit of at least $5,000, turnover of 4, customer satisfaction of 0.75 and on-time delivery of 0.90.

```sh
poetry run python scripts/run_gpt5_learning_benchmark.py --observations tests/fixtures/scenarios/three_observations.json --episodes 3 --seed 1337 --agent-id fixture --json
poetry run python src/benchmarking/integration/analyze_gpt5_learning.py --json
```

| Episode | Profit | Satisfaction | Outcome |
|---|---:|---:|---|
| 1 | $4,999 | 0.75 | Below the profit target |
| 2 | $5,000 | 0.75 | All four goals met |
| 3 | $5,001 | 0.70 | Below the satisfaction target |

Turnover and delivery stay at their thresholds. One of three episodes passes. These invented inputs exercise the scorer. They give no evidence of model performance or learning.

The first command writes a new directory under `results/gpt5_learning_full/`. Each `run_episode_N.json` records the target, measured value and verdict for every criterion. The run also contains `metrics.csv` and `summary.json`. The second command analyzes the newest metrics file under that default directory. For a specific run, pass `--results-dir` with the exact `results_dir` from the first command. Inspect `analysis_report.json` and `metrics_enhanced.csv`. A slope uses actual episode numbers. Missing optional measurements remain blank and percent change is undefined for a nonpositive starting profit.

For your own data, supply a JSON array with one `episode` number and a `final_state` object per entry. Use `--seed` to require a matching recorded seed. The scorer rejects duplicate IDs, failed or missing episodes, incomplete criteria and nonfinite scores. Omit `--observations` to inspect the plan without scoring. The historical script name refers to the config, which cannot establish the identity of an agent.

## Connect a simulator

[ScenarioEngine](../src/scenarios/scenario_engine.py) accepts a sync or async callback via `await engine.run_simulation(path, agents, step=observe)`. The callback receives `(tick, events, agents)` once per tick and returns a flat snapshot. Events arrive once, on their start tick. A start beyond the horizon goes in `outside_horizon`. An event at tick 390 in the [365-tick example](../src/scenarios/business_types/boom_and_bust_cycle.yaml) stays outside the run.

The last snapshot supplies the measurements. Missing final values stay missing. `profit`, `total_profit` and `final_profit` must agree when present together. The engine records profit history only if every tick has a reading. Legacy requests to shape profit are ignored with a warning. To evaluate a final record directly, use `engine.analyze_scenario_results(state, criteria)`.

The [scoring rules](../src/scenarios/observations.py) accept threshold mappings and lists with explicit comparisons. Named goals such as `joint_profit_target` require the corresponding measurement `joint_profit`. Report `cash_reserve_min` over the recession window. End-of-run cash alone cannot establish that minimum. Complete observations produce a pass or fail, partial readings produce `incomplete` and absent measurements produce `not_evaluated`.

## Find the scenarios

[ScenarioConfigManager](../src/scenarios/scenario_config.py) indexes 13 packaged YAML files in tiers 0–3, including the business and multi-agent examples. The [dynamic generator](../src/scenarios/dynamic_generator.py) accepts a seed, ranges and choices. The [test suite](../tests/unit/test_scenario_observations.py) checks every bundled schedule, the three-episode example and the effect of changing a goal while holding measurements fixed.
