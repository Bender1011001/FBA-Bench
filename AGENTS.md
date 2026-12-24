# FBA-Bench contributor guide

This is an experimental e-commerce simulator for evaluating AI agents. Start with [README.md](README.md) and the [pricing control](experiments/README.md). The historical model records include errors and mismatched run IDs.

## Verify from a fresh checkout

```sh
python scripts/price_response.py --check
python scripts/price_anchor_check.py --check
python scripts/audit_t2_records.py --check
```

These use Python 3.10+ and the standard library. Add `--json` for row-level results. The first check reproduces the fixed-market sweep. The second preserves the historical pricing control. The third compares the recorded classifications, including failures. Keep the original model records intact.

For the full suite use Python 3.12, Poetry 2.4.1 and the [development setup](DEV_SETUP.md). Run `poetry run python -m pytest tests -ra`. Use `make ci-local` for the broader checks including a local site build. Provider runs can spend money. Keep credentials out of the checkout, generated reports and commits.

Verify both paired customer studies with `python scripts/studio_trials.py --check`. Use `--json` for all 64 pairs. See the [experiment protocol](experiments/studio-trials.md).

## Where to work

- `src/fba_bench_core` contains the simulation clock. `src/fba_bench_api` serves FastAPI.
- `scripts/run_t2_agentic_sim.py` contains a separate market model. Record which runner produced each result.
- `experiments/` contains the offline controls. `tests/` covers unit, contract and integration behavior.
- `config/`, `configs/` and `src/scenarios/` contain settings. `alembic/` holds migrations.
- `python scripts/studio.py --check --json` verifies the nine replays. `python generate_github_pages.py --check --json` also verifies the generated browser sources. See [Studio](docs/STARTUP.md) and the [build instructions](DEV_SETUP.md#browser-engine).
- Leave `golden_masters/` unchanged. `scripts/verify_golden_masters.py` checks file structure only.

## Conventions

Use typed Python 3.10+, FastAPI and Pydantic for APIs and settings. Keep imports acyclic. Use structured logs, Ruff, Black and Mypy. Follow [CONTRIBUTING.md](CONTRIBUTING.md), including Conventional Commits and a rationale and validation summary in pull requests.
