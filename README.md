# FBA-Bench

FBA-Bench is an experimental e-commerce simulator for evaluating AI agents. Follow a seller’s orders, prices, inventory and cash, then change one assumption and replay the market.

**[Explore Studio](https://fbabench.com/studio/)** · [Compare pricing rules](https://fbabench.com/studio/#compare) · [Download Studio](https://fbabench.com/FBA-Bench-Studio.zip) · [Local guide](docs/STARTUP.md) · [Pricing study](https://fbabench.com/)

[![Studio compares order outcomes, daily cash movements and remaining stock for three products.](experiments/studio.png)](https://fbabench.com/studio/)

**Try one change.** Open **New run**, set the price adjustment to **+5%** and select **Compare with the current run**. In the default 30-day market that change cuts filled orders from 951 to 540 against the same 1,706 offers. The adaptive policy also reacts to changing stock. This is one synthetic scenario.

[Repeat the comparison on 32 seeds](experiments/studio-trials.md). The markup reduced closing cash in all 32 pairs. The [records](docs/studio/pairs.json) include inventory and every pair of order counts.

Nine examples open immediately. Custom runs load Python in a browser worker on demand. Studio uses fixed decision rules. The archived AI evaluations are a separate dataset.

For offline use, extract the [Studio ZIP](https://fbabench.com/FBA-Bench-Studio.zip) or clone the full repository. With Python 3.10 or newer, double-click `FBA-Studio.cmd` on Windows or run this command from the extracted folder.

```sh
python scripts/studio.py --open
```

No account, model service or additional packages are required. [The guide](docs/STARTUP.md) explains stock targets, event timing, playback, JSON export and the difference between cash flow and profit.

## Does a higher price cost the seller orders?

In the original T2 market, raising the price also raises the simulated customers' budgets. The seller can double its price and still fill about half of all orders. A new optional setting, `market_reference_price`, keeps customer budgets and competitors tied to an independent value.

![With 37,959 offers per condition, the seller-relative rule stays near 50% while the fixed market falls from 100% at 9 to 0.26% at 11.](experiments/t2_price_response.svg)

Each plotted condition uses the same 32 seeds, one product and 30 days per seed. The seller requests every order. At a price of 10 the two rules fill the same 19,035 orders. At 11, the fixed market fills 100. A small fraction of customer budgets round up to 11.00.

These curves describe [the T2 runner](scripts/run_t2_agentic_sim.py). They do not measure real demand or the performance of an AI model. Omitting the new setting preserves the original behavior.

## Reproduce the results offline

Use Python 3.10 or later from the repository root. The three commands require only the standard library. No account, model calls or live service are needed.

```sh
python scripts/price_response.py --check
python scripts/price_anchor_check.py --check
python scripts/audit_t2_records.py --check
```

| Check | What you can inspect |
|---|---|
| [Price sweep](analysis_example.ipynb) | Ten prices under both rules, seeds 32–63. The [saved rows](experiments/t2_price_response.json) regenerate the figure. |
| [Original control](experiments/README.md#why-double-the-starting-price) | Seeds 0–31. Replaying the original offers at twice the price produces zero fills. |
| [Run inventory](experiments/t2_inventory.json) | Match saved summaries to individual results and flag absent outputs and recorded errors. |

The [experiment notes](experiments/README.md) explain how to set a reference per product. Add `--json` to each command for its full results.

## Reading the saved runs

A prompt task evaluates an individual response. A simulation also depends on the agent's decisions over time, the runner and the scenario. Compare results only when those settings and the handling of failed responses are comparable.

The [February 2026 T2 snapshot](public_results/agentic/openrouter_tier_runs/t2) contains six model entries. Two have no reported errors. Two report success alongside parsing errors. The other two report missing output, and their summary and detail files refer to different runs. A missing output provides no evidence for a score of zero.

[Per-model inventory](experiments/t2_inventory.json) · [Classification code](scripts/audit_t2_records.py) · [Study website](https://fbabench.com) · [Local preview](docs/leaderboard_publisher.md)

## Work on the simulator

Use Python 3.12 and Poetry 2.4.1 for the development environment. No model provider is needed for the test suite.

```sh
poetry check --lock
poetry install
poetry run python -m pytest tests -ra
poetry run python scripts/verify_golden_masters.py
```

The advisory type check still reports errors across the wider codebase. The tests exercise parts of the simulator, with no general accounting or market-realism guarantee. The last command checks that the saved reference folders contain the expected artifacts and summary fields. It does not rerun historical model evaluations. Provider-backed scripts may incur charges.

| Area | Start here |
|---|---|
| Tick generation and simulation events | [Orchestrator](src/fba_bench_core/simulation_orchestrator.py) · [T2 timeline test](tests/integration/test_tier2_golden_master.py) |
| Decisions, inventory and order fills | [T2 market and model runner](scripts/run_t2_agentic_sim.py) |
| Reproducibility | [What a repeat tells you](experiments/validation.md) · [Report tests](tests/unit/test_reproducibility_reports.py) |
| API and visualization | [FastAPI entry point](src/fba_bench_api/main.py) · [Studio model](scripts/studio_model.py) · [Browser interface](docs/studio/) |
| Development | [Setup](DEV_SETUP.md) · [Contributing](CONTRIBUTING.md) · [Agent guide](AGENTS.md) |

Source is available under the [FBA-Bench Non-Commercial License](LICENSE).
