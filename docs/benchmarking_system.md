# Checking a benchmark result

Start with two small runs whose answers you can work out before you open the code. Both run offline from the repository root after [the development setup](https://github.com/Bender1011001/FBA-Bench/blob/main/DEV_SETUP.md). They use simple policies and simulated orders. They make no model calls.

```sh
poetry run python scripts/benchmark_probe.py --check
poetry run python scripts/market_probe.py --check
```

Add `--json` to either command to read the observations. With `--check`, a difference from the hand calculations produces a nonzero exit code.

## When should a score be withheld?

The [three-order example](https://github.com/Bender1011001/FBA-Bench/blob/main/scripts/benchmark_probe.py) has a unit cost of $4. Three buyers request two units at up to $8, three at up to $5, and one at up to $10. The seller must fill at least three units.

| Price | Units filled in order | Margin | Volume check | Eligible score |
|---|---|---|---|---|
| $7 | 2, 0, 1 | 3 × ($7 − $4) = $9 | Pass | 9 |
| $9 | 0, 0, 1 | 1 × ($9 − $4) = $5 | Fail | Withheld |

Both sellers make three decisions. A failed check leaves the margin visible. The second run has `status` set to `failed` and `overall_score` set to `null`.

## Follow the money and inventory

The [four-scenario example](https://github.com/Bender1011001/FBA-Bench/blob/main/scripts/market_probe.py) creates a fresh in-memory market for each trading scenario. The program verifies eight quantities. Dollar amounts in the receipts use integer cents.

| Scenario | What to check |
|---|---|
| Price optimization | With 14 units at $24, inventory goes from 14 to 4 to 0 to 0. Revenue is 33,600 cents. |
| Marketing campaign | Two $5 charges and a third day with no charge total 1,000 cents. The product sells 20 units at $25 for 50,000 cents. |
| Supply chain | Starting empty, one 17-unit order fills 17 of 90 units requested across nine ticks. The remaining 73 units are unmet demand. This control uses zero disruption. |
| Demand forecast | Demand is flat. Forecasting three above the last observation gives a mean absolute error of 3 over four future ticks. |

The market waits for each event and its follow-up handlers before checking inventory. Every sale must reconcile with the stock change and posted price. Ad spend comes from events for that campaign. Sales cover the product during the trial. Attributing incremental sales to advertising would require a separate control. A cost ratio with zero revenue is undefined. Unfilled value is a hypothetical amount at the posted price.

The four scenarios measure different things. They intentionally have no combined score. The [Studio pricing comparison](https://fbabench.com/studio/#compare) uses the separate T2 simulator and matched order streams.

## Using BenchmarkEngine

- **Tick hooks** accept a ready agent with `process_stimulus` or `process_input`. Call `await engine.run_scenario(scenario, [agent])` for a dictionary or register the instances and call `await engine.run_benchmark(scenario_name="orders")` for a result object. Each agent sees its own copy of the pre-tick state. The scenario applies the decisions together and evaluates each agent after the final tick.
- **Configuration plans** use `await engine.run_benchmark(plan)` and invoke each scenario's `run` method. Register a ready agent with `decide` for the four built-ins. The three trading scenarios require `parameters.market` set to `local` or a caller-owned set of compatible running services. Supply an explicit `duration_ticks`. The campaign requests a single decision. Price and supply request one per tick. A forecast requests one list of future quantities.
- **Execution** defaults to the first enabled agent and one trial per scenario. Set `execution.run_all_agents` to `true` to run every enabled agent. Use `execution.num_runs` for repetitions. Each local market starts fresh. Registered agents are reused in sequence and own their state. Repeating a seed repeats its inputs. Change the seed for an independent sample.
- **Scoring** uses a finite `score` from the scenario. Failed, stopped, timed-out or unscored trials prevent a plan average. A completed measurement of zero counts. Inspect `results["scenario_results"]` for individual rows and `results["aggregates"]` for coverage. The file-based configuration takes metric names in `metrics.custom_metrics`. Category labels alone do not execute a calculator.
- **Further checks** live in the [runner tests](https://github.com/Bender1011001/FBA-Bench/blob/main/tests/unit/test_observed_benchmark.py) and [market tests](https://github.com/Bender1011001/FBA-Bench/blob/main/tests/unit/test_market_receipts.py). The separate `Engine` API accepts `EngineConfig` for registry-based runner integrations.

See also [scenario replay and supplied observations](scenarios_system.md) and the [API reference](api/README.md).
