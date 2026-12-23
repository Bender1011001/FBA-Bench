# FBA-Bench development setup

The [offline checks](README.md#reproduce-the-results-offline) and [Studio](docs/STARTUP.md) use only Python. Use the instructions below to work on the simulation and API.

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
| Studio, cash reconciliation and the local HTTP server | `poetry run python -m pytest tests/unit/test_studio.py` |
| Dashboard snapshots and delivery | `poetry run python -m pytest tests/unit/test_eventbus_delivery.py tests/unit/test_dashboard_snapshots.py` |
| Distribution imports | `poetry build -f wheel` followed by `poetry run python -I scripts/check_distribution.py --json` |
| Saved reference folder structure | `poetry run python scripts/verify_golden_masters.py` |

If `aiohttp` is missing during collection, install the test group with `poetry install --with test`. A passing structural check does not verify the numerical correctness of a stored reference result.

## Broader checks

With GNU Make, run `make ci-local` for the package checks, tests and local site build. `python generate_github_pages.py --check` verifies the public study against the saved inputs. `python generate_github_pages.py` refreshes `docs/`. Rebuilding unchanged inputs preserves the snapshot timestamp. `make test-all` runs the suite with coverage reporting. `make type-check` reports typing issues without blocking the build. `make type-check-strict` is the separate strict check. The repository still has outstanding type errors. Passing the runtime suite does not establish complete type coverage.

## API

The application factory is in [src/fba_bench_api/main.py](src/fba_bench_api/main.py). For local development, use a disposable environment and the loopback interface.

```sh
poetry run uvicorn fba_bench_api.main:get_app --factory --host 127.0.0.1 --port 8000
```

Run the independent T2 interface with `python scripts/studio.py --open`. Provider-backed evaluation, database migrations and deployments are separate operations. Review the selected runner, settings and spending limits before using a provider. Never put credentials into a published result or issue.
