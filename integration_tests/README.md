# Integration tests

For the current simulator, run this command at the repository root after `poetry install`.

```sh
poetry run python -m pytest -m integration -v
```

The [Tier 2 timeline test](../tests/integration/test_tier2_golden_master.py) checks the 180-tick schedule, four expected event times and the stored event snapshot. It does not require a model provider. The separate [offline pricing experiments](../experiments/README.md) exercise the T2 market.

## Legacy scripts

`run_integration_tests.py` and its tier and year batch wrappers belong to a previous provider-backed runner. Their `IntegrationTestConfig` and demonstration package are absent from this checkout. The historical interface is retained for reference. Its help command works offline and it reports the missing package before attempting a run.

Use [the testing guide](../docs/testing.md) for the supported suite. The current tests do not reproduce the original model sessions.
