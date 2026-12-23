"""Compare the public statistical API with direct SciPy calls on fixed samples."""

import json

import pytest
from scipy import stats

from benchmarking.validators import ReproducibilityValidator, StatisticalValidator

A = [0.0, 1.0, 2.0, 3.0, 4.0]
B = [0.5, 1.0, 0.0, 1.5, 0.0]


@pytest.mark.parametrize("alternative", ["greater", "less", "two-sided"])
@pytest.mark.parametrize("method", ["one", "paired", "welch", "pooled"])
def test_p_values_match_scipy(method, alternative):
    v = StatisticalValidator()
    if method == "one":
        expected = stats.ttest_1samp(A, 0.6, alternative=alternative)
        actual = v.t_test_one_sample(A, 0.6, alternative=alternative)
    elif method == "paired":
        expected = stats.ttest_rel(A, B, alternative=alternative)
        actual = v.paired_t_test(A, B, alternative=alternative)
    else:
        equal_var = method == "pooled"
        expected = stats.ttest_ind(A, B, equal_var=equal_var, alternative=alternative)
        actual = v.t_test_two_samples(
            A, B, equal_var=equal_var, alternative=alternative
        )
    assert actual.test_statistic == pytest.approx(expected.statistic)
    assert actual.p_value == pytest.approx(expected.pvalue)
    assert actual.is_significant() == (expected.pvalue < 0.05)
    json.dumps(actual.to_dict(), allow_nan=False)


def test_one_sided_example_does_not_cross_five_percent():
    result = StatisticalValidator().t_test_one_sample(A, 0.6, alternative="greater")
    assert 0.05 < result.p_value < 0.10
    assert not result.is_significant()


@pytest.mark.parametrize("sample", [A, list(range(40))])
def test_override_recomputes_mean_interval_without_changing_defaults(sample):
    v = StatisticalValidator(0.95)
    for level in (0.80, 0.99, 0.95):
        expected = stats.ttest_1samp(sample, 0).confidence_interval(
            confidence_level=level
        )
        assert v.calculate_confidence_interval(sample, level) == pytest.approx(expected)
    assert v.confidence_level == 0.95


@pytest.mark.parametrize("value", [0, 1, -0.5, float("nan"), True])
def test_invalid_probability_settings(value):
    with pytest.raises(ValueError):
        StatisticalValidator(value)
    with pytest.raises(ValueError):
        StatisticalValidator().calculate_confidence_interval(A, value)
    with pytest.raises(ValueError):
        StatisticalValidator().paired_t_test(A, B, alpha=value)


@pytest.mark.parametrize(
    "values", [[], [1], [0, 0, 0], [1, 2, float("nan")], [1, 2, True]]
)
def test_inference_requires_finite_variable_samples(values):
    with pytest.raises(ValueError):
        StatisticalValidator().t_test_one_sample(values, 0)
    with pytest.raises(ValueError):
        StatisticalValidator().paired_t_test(values, values)


@pytest.mark.parametrize(
    "metric", [[], [1], [True] * 5, [float("nan")] * 5, "bad", [-2, -1, 0, 1, 2]]
)
def test_bad_samples_are_visible_and_json_safe(metric):
    result = StatisticalValidator().validate_results(
        {"good": [9, 10, 11, 10, 12], "bad": metric}
    )
    assert result["metrics"]["good"]["is_valid"]
    assert not result["overall_validity"]
    assert result["metrics"]["bad"]["validity_issues"]
    json.dumps(result, allow_nan=False)


def test_negative_mean_does_not_hide_high_variability():
    v = StatisticalValidator()
    assert not v.validate_results({})["overall_validity"]
    result = v.validate_results({"loss": [-50, -1, -1, -1, -1]})
    assert not result["overall_validity"]
    assert result["metrics"]["loss"]["coefficient_of_variation"] > 0.5


def test_statistical_diagnostics_count_completed_checks(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = ReproducibilityValidator()
    trail = v.audit_manager.create_trail("test")
    control = {
        name: A
        for name in [
            "total_profit_series",
            "final_market_share_series",
            "revenue_series",
        ]
    }
    for replacement in [A, [20, 21, 22, 23, 24], [], [float("nan"), 2.0]]:
        candidate = dict(control, total_profit_series=replacement)
        results = v._validate_statistical_results("test", control, candidate, trail)
        assert len(results) == 1
        check = results[0]
        assert check.check_name == "result_consistency"
        assert check.passed == (replacement == A)
        assert check.score == pytest.approx(1 if check.passed else 2 / 3)
        assert check.issues == ([] if check.passed else ["total_profit_series"])
        json.dumps(check.to_dict(), allow_nan=False)
