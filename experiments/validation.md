# What a repeat tells you

A successful run can still disagree with an earlier run. FBA-Bench provides separate checks for exact output, aligned metric samples and statistical differences.

## Replay an event log

With the development environment installed, run `poetry run python -m reproducibility.ci_integration --json`. The example writes two events to a temporary directory, reads them back and checks that reversing their order fails. It makes no model calls.

[Exact replay](../src/reproducibility/event_snapshots.py) compares JSON events in order. Changing a recorded time, removing a field or replacing an absent value with `null` changes the result. Object key order is immaterial. Older snapshots sometimes included generated timestamps or columns added during conversion. Keep those files as historical records and capture a fresh baseline under a new run ID when comparing raw events.

The writer uses Parquet only when it can read every value back unchanged. Otherwise it saves JSON. If both formats exist under one run ID, the CI reader uses JSON. An enhanced file records its own model calls and run settings. Missing calls break a comparison. A difference in seed or simulation mode gives a warning even when the events match. See the [replay tests](../tests/unit/test_snapshot_replay.py) for examples.

## Repeat a run

The [registered determinism check](../src/benchmarking/validators/determinism_check.py) groups runs by runner and seed. It compares each successful output with the first usable output in the group. Failed runs are recorded separately. Check `summary.details.checked_pairs` before treating an absence of errors as evidence. A group with only one successful run supplies zero pairs.

By default every output field must match. Use `fields` for specific nested paths. Missing fields, different list lengths and nonfinite numbers cannot pass. The numeric tolerance is absolute and inclusive. A Boolean is distinct from a numeric count.

## Compare two aligned series

After [installing the development environment](../DEV_SETUP.md), run this in Python.

```python
from benchmarking.validators import ReproducibilityValidator

validator = ReproducibilityValidator()
report = validator.validate_reproducibility(
    reference_run_id="original",
    current_run_id="repeat",
    reference_results={"orders": [4, 7], "revenue_cents": [4000, 7000]},
    current_results={"orders": [4, 7], "revenue_cents": [4000, 6999]},
    tolerance=0,
)
assert not report.overall_reproducible
assert report.metric_results["orders"]["reproducible"]
assert not report.metric_results["revenue_cents"]["reproducible"]
```

Compare the same units, seeds and ordering. Each metric contributes one pass or failure. The report contains the run IDs, a timestamp, sample counts and the tolerance. A comparison between reports gives a difference in the fraction of passing metrics only when the reference ID, reference lengths, metric names and tolerance are comparable. A common ID cannot prove that two underlying files are identical.

## Check the direction of a statistical test

For the sample `[0, 1, 2, 3, 4]`, test whether the mean exceeds 0.6. The [one-sample test](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_1samp.html) already returns the p-value for the requested direction. Halving it again changes the decision at 5%.

| Calculation | p-value | Decision at 5% |
|---|---:|---|
| Previous extra division by two | 0.02970 | Reject |
| SciPy with `alternative="greater"` | 0.05941 | Fail to reject |

This is a synthetic regression example. It says nothing about which model performed better. A failure to reject a hypothesis cannot establish that two systems behave equivalently. Select a test and threshold before looking at the results. Use the paired test for matched observations.

The [tests](../tests/unit/test_statistical_validator.py) compare all three directions for one-sample, paired, Welch and equal-variance tests. They also verify that changing a confidence level actually changes the reported interval.

```sh
poetry run python -m pytest -q tests/unit/test_determinism_check.py tests/unit/test_reproducibility_reports.py tests/unit/test_statistical_validator.py
```
