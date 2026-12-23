# FBA-Bench

FBA-Bench is an experimental e-commerce simulator for evaluating AI agents. It models decisions about prices, order acceptance and inventory. The repository also includes a prompt battery, a FastAPI service and a Godot viewer.

**How much does a score depend on the simulator?** In a controlled test, doubling the starting price barely changed the fraction of orders filled. The T2 runner generates customer price limits around the seller's current price. When we held the offers fixed instead, the higher price filled zero orders.

## Reproduce the pricing test

Run these commands from a checkout with Python 3.10 or later. Both checks use the standard library and run offline.

```sh
python scripts/price_anchor_check.py --check
python scripts/audit_t2_records.py --check
```

| Seller price | Customer limits generated around | Filled orders | Fill rate |
|---:|---:|---:|---:|
| 10 | 10 | 19,020 / 37,895 | 50.19% |
| 20 | 20 | 18,969 / 37,895 | 50.06% |
| 20 | 10, replayed from the first condition | 0 / 37,895 | 0.00% |

Each condition uses the same 32 seeds, 30 days per seed, one product, ample stock and a policy that requests every order. This measures a property of [one market model](scripts/run_t2_agentic_sim.py). The exercise does not estimate real demand or compare AI models.

[Experimental design](experiments/README.md) · [Per-seed counts](experiments/t2_price_anchor.json) · [Regression tests](tests/unit/test_public_checks.py)

## Reading the saved runs

A prompt task evaluates an individual response. A simulation also depends on the agent's decisions over time, the runner and the scenario. Compare results only when those settings and the handling of failed responses are comparable.

The [February 2026 T2 snapshot](public_results/agentic/openrouter_tier_runs/t2) contains six model entries. Two have no reported errors. Two report success alongside parsing errors. The other two report missing output, and their summary and detail files refer to different runs. A missing output provides no evidence for a score of zero.

[Per-model inventory](experiments/t2_inventory.json) · [Classification code](scripts/audit_t2_records.py) · [Historical web interface](https://fbabench.com)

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
| API and visualization | [FastAPI entry point](src/fba_bench_api/main.py) · [Godot project](godot_gui/project.godot) |
| Development | [Setup](DEV_SETUP.md) · [Contributing](CONTRIBUTING.md) · [Agent guide](AGENTS.md) |

Source is available under the [FBA-Bench Non-Commercial License](LICENSE).
