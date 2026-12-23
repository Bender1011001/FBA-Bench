# Testing FBA-Bench

Use Python 3.12 and Poetry 2.4.1 for local development. Run commands from the repository root. The normal suite and the three [offline experiment checks](../experiments/README.md) do not need model credentials.

```sh
poetry check --lock
poetry install
poetry run python -m pytest tests -ra
```

## Choose a check

| Command | Coverage |
|---|---|
| `poetry run python -m pytest tests/unit` | Services, adapters, event handling and offline controls |
| `make test-contracts` | Contract tests |
| `poetry run python -m pytest -m integration -v` | Simulated tick timing and event snapshot |
| `make test-all` | Full suite with coverage reports |
| `make verify-golden` | Presence and structure of saved reference artifacts |
| `make ci-local` | Lock, install, lint, formatting, advisory types, experiment checks, tests, reference files and local site generation |

The site generator updates local files under `docs/`. Review generated changes separately from source edits. Verifying an archived result's structure does not rerun the original model evaluation.

## Database isolation

[The pytest configuration](../tests/conftest.py) sets both database URL aliases before importing the application's database engines. Each process uses SQLite in its own temporary directory. The fixture checks the bound engine before creating tables. The [session regression test](../tests/unit/test_session_database.py) verifies that both API engines refer to that location.

## Code quality

Run `make lint` and `make format-check` before committing. `make type-check` reports outstanding type errors without blocking the rest of the checks. `make type-check-strict` exits with the type checker's status.

The older commands under [integration_tests/](../integration_tests/README.md) depended on a separate model runner. Use the pytest integration marker for the current offline suite.
