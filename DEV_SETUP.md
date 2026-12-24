# FBA-Bench development setup

The [offline checks](README.md#reproduce-the-results-offline) and [local Studio launcher](docs/STARTUP.md) use the Python standard library. Studio opens in a browser. Use the instructions below to work on the simulator and API.

## Environment

Use a clean checkout with Python 3.12 and Poetry 2.4.1. Run from the repository root. The package declares Python 3.10 through 3.13. The locked groups include the tools for development and tests.

```sh
poetry check --lock
poetry install --no-interaction --no-ansi
poetry run python -m pytest tests -ra
```

Each pytest process uses a separate SQLite database in a temporary directory. The fixtures check the database location before creating tables and close connections at teardown. The standard checks need no provider accounts, containers or Redis instance.

## Focused checks

| Change | Command |
|---|---|
| Market assumptions and saved model summaries | `poetry run python -m pytest tests/unit/test_public_checks.py` |
| T2 clock and scheduled event timeline | `poetry run python -m pytest tests/integration/test_tier2_golden_master.py` |
| Ledger balances and concurrency | `poetry run python -m pytest tests/unit/test_ledger_integrity.py tests/repro/test_ledger_concurrency.py` |
| In-memory worker communication and batching | `poetry run python -m pytest tests/unit/test_infrastructure_complete.py` |
| Metrics and reproducibility reports | `poetry run python -m pytest tests/unit/test_statistical_validator.py tests/unit/test_reproducibility_reports.py` |
| [Scenario schedules and supplied observations](docs/scenarios_system.md) | `poetry run python -m pytest tests/unit/test_scenario_observations.py` |
| [Order and market receipts](docs/benchmarking_system.md) | `poetry run python scripts/benchmark_probe.py --check` and `poetry run python scripts/market_probe.py --check` |
| [Delayed recall](docs/cognitive_memory.md#experimental-memory-suite) | `poetry run python scripts/recall_probe.py --check` |
| Studio, browser sources and local HTTP server | `poetry run python -m pytest tests/unit/test_studio.py` |
| Paired orders and exported comparisons | `python scripts/studio_trials.py --check` and `poetry run python -m pytest tests/unit/test_studio_trials.py` |
| Chart math, imports, browser workers and contact receipts | `node --test tests/studio/*.mjs` with Node 22+ |
| Dashboard snapshots and delivery | `poetry run python -m pytest tests/unit/test_eventbus_delivery.py tests/unit/test_dashboard_snapshots.py tests/unit/api/test_market_snapshot.py` |
| Exact event replay and elapsed time | `poetry run python -m pytest tests/unit/test_snapshot_replay.py tests/unit/test_mode_measurements.py` |
| Distribution imports | `poetry build -f wheel` followed by `poetry run python -I scripts/check_distribution.py --json` |
| Pricing study, docs navigation and contact build | `poetry run python -m pytest tests/unit/test_public_site.py` |
| Saved reference folder structure | `poetry run python scripts/verify_golden_masters.py` |

If `aiohttp` is missing during collection, install the test group with `poetry install --with test`. A passing structural check does not verify the numerical correctness of a stored reference result.

## Portable Studio

`python -S generate_github_pages.py` builds `docs/FBA-Bench-Studio.zip` alongside the static site. Commit the rebuilt ZIP when its inputs change. The `--check` option compares every uncompressed byte with the [fixed input list](tools/portable_studio.py). The package includes the local assets, examples, launchers and license. Only the hosted app uses the browser Python worker.

## Browser engine

[Studio](docs/STARTUP.md) starts from nine examples. A custom run on the published site loads [Pyodide in a Web Worker](https://pyodide.org/en/stable/usage/webworker.html). The first calculation checks both the run ID and the customer offers against the first example. Cancellation stops the worker. The local launcher uses the standard library directly and skips the runtime download.

Edit the market in `scripts/run_t2_agentic_sim.py` or the decision rules in `scripts/studio_model.py`. Then run `python generate_github_pages.py`. The [packager](tools/studio_browser.py) extracts the code through `MarketSim` and `simulate` into `docs/studio/engine.json`. The test suite compares those sources with native Python in an isolated directory. Keep the generated file and replays in sync with the Python sources.

## Broader checks

With GNU Make, run `make ci-local` for the package checks, tests and local site build. `python generate_github_pages.py --check` verifies the public study against the saved inputs. `python generate_github_pages.py` refreshes `docs/`. Rebuilding unchanged inputs preserves the snapshot timestamp. `make test-all` runs the suite with coverage reporting. `make type-check` reports typing issues without blocking the build. `make type-check-strict` is the separate strict check. The repository still has outstanding type errors. Passing the runtime suite does not establish complete type coverage.

## API

The application factory is in [src/fba_bench_api/main.py](src/fba_bench_api/main.py). For local development, use a disposable environment and the loopback interface.

```sh
poetry run uvicorn fba_bench_api.main:get_app --factory --host 127.0.0.1 --port 8000
```

Run the independent T2 interface with `python scripts/studio.py --open`. Provider-backed evaluation, database migrations and deployments are separate operations. Review the selected runner, settings and spending limits before using a provider. Never put credentials into a published result or issue.
