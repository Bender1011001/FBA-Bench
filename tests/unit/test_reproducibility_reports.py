"""Regression checks for the validator exported by benchmarking.validators."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from benchmarking.validators import ReproducibilityValidator
from benchmarking.validators.reproducibility_validator import ReproducibilityReport


@pytest.fixture
def validator(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return ReproducibilityValidator(str(tmp_path / "reports"))


def compare(validator, current, tolerance=0.0, name="candidate"):
    return validator.validate_reproducibility(
        reference_results={"profit": [1, 2], "sales": [3]},
        current_results=current,
        tolerance=tolerance,
        reference_run_id="control",
        current_run_id=name,
    )


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), -float("inf"), True, "1", None]
)
@pytest.mark.parametrize("side", ["reference", "current", "extra"])
def test_invalid_observations_never_pass(validator, side, bad):
    ref = {"sales": [1]}
    cur = {"sales": [1]}
    if side == "extra":
        cur["unexpected"] = [bad]
    else:
        (cur if side == "current" else ref)["sales"] = [bad]
    with pytest.raises(ValueError):
        validator.validate_reproducibility(reference_results=ref, current_results=cur)
    assert validator.get_validation_history() == []


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.01, True, "n/a", None])
def test_invalid_tolerance_never_passes(validator, bad):
    with pytest.raises(ValueError):
        compare(validator, {"profit": [1, 2], "sales": [3]}, bad)


def test_large_integer_counts_remain_distinct(validator):
    report = validator.validate_reproducibility(
        reference_results={"sales": [2**53]},
        current_results={"sales": [2**53 + 1]},
    )
    assert not report.overall_reproducible


def test_missing_extra_and_mismatched_lengths(validator):
    report = compare(validator, {"profit": [1], "other": [2]})
    assert not report.overall_reproducible
    assert set(report.metric_results) == {"profit", "sales", "other"}
    assert all(
        not m["reproducible"] and m["issues"] for m in report.metric_results.values()
    )


def test_compare_pass_flags_only_when_like_for_like(validator):
    first = compare(validator, {"profit": [1.25, 2], "sales": [4]}, 0.25, "A")
    second = compare(validator, {"profit": [1.25, 2], "sales": [3]}, 0.25, "B")
    assert first.metric_results["profit"]["reproducible"]
    assert not first.overall_reproducible and second.overall_reproducible
    delta = validator.compare_reports(first, second)
    assert delta["run_ids"] == ["A", "B"]
    assert delta["overall_scores"] == [0.5, 1.0]
    assert delta["score_difference"] == 0.5
    assert delta["component_comparisons"]["sales"]["improved"]
    for different in [
        compare(validator, {"profit": [1, 2], "sales": [3]}, 0.5),
        compare(validator, {"profit": [1, 2], "sales": [3], "new": [4]}, 0.25),
    ]:
        assert validator.compare_reports(first, different)["score_difference"] is None
    second.reference_run_id = "other"
    assert validator.compare_reports(first, second)["score_difference"] is None


def test_round_trip_preserves_provenance_and_cannot_overwrite_implicit_saves(validator):
    report = compare(validator, {"profit": [1.25, 2], "sales": [3]}, 0.25)
    report.validation_timestamp = datetime(2025, 6, 1, tzinfo=timezone.utc)
    first = validator.save_report(report)
    second = validator.save_report(report)
    assert first != second
    assert sorted(validator.list_reports()) == sorted(
        [Path(first).name, Path(second).name]
    )
    restored = validator.load_report(Path(first).name)
    assert restored == report
    assert restored.to_dict()["tolerance"] == 0.25


def test_old_report_can_load_without_manufacturing_tolerance(validator):
    record = compare(validator, {"profit": [1, 2], "sales": [3]}).to_dict()
    record.pop("tolerance", None)
    legacy = ReproducibilityReport.from_dict(record)
    assert legacy.overall_reproducible
    assert validator.compare_reports(legacy, legacy)["score_difference"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"overall_reproducible": "false"},
        {"overall_reproducible": False},
        {"validation_timestamp": "bad"},
        {"metric_results": {"sales": {"reproducible": "no"}}},
        {"metric_results": {}},
        {"tolerance": float("nan")},
    ],
)
def test_damaged_artifacts_are_rejected(validator, changes):
    record = compare(validator, {"profit": [1, 2], "sales": [3]}).to_dict()
    record.update(changes)
    path = validator.storage_path / "damaged.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError):
        ReproducibilityReport.from_dict(record)
    assert validator.load_report(path.name) is None


def test_checks_and_component_weights_are_separate_from_metric_results(validator):
    validator.set_validation_weights({"statistical": 1.0})
    validator.set_validation_weights({"audit_trail": 1.0})
    assert validator.weights == {"audit_trail": 1.0}
    for invalid in [{}, {"x": float("nan")}, {"x": -1.0, "y": 2.0}]:
        with pytest.raises(ValueError):
            validator.set_validation_weights(invalid)
    trail = validator.audit_manager.create_trail("control")
    missing = validator._validate_statistical_results("control", {}, {}, trail)
    assert missing and not any(r.passed for r in missing)
    assert validator._calculate_overall_score({"statistical": missing}) == 0.0
