"""Use the registered validator, including the engine's runner/seed grouping."""

import pytest

from benchmarking.validators import get_validator


def run(output, status="success", seed=42):
    return {"runner_key": "test", "seed": seed, "status": status, "output": output}


def validate(*runs, **context):
    return get_validator("determinism_check")({"runs": list(runs)}, context)


def test_first_failed_run_does_not_skip_remaining_pairs():
    result = validate(
        run(None, "error"),
        run({"revenue": 4}),
        run({"revenue": 6}),
        run({"revenue": 4}, seed=0),
    )
    assert result["summary"]["details"]["checked_pairs"] == 1
    assert result["summary"]["details"]["inconsistencies"] == 1
    assert any(
        i["id"] == "determinism_mismatch" and i["path"][1] == "2"
        for i in result["issues"]
    )


@pytest.mark.parametrize(
    "a,b",
    [
        ({"a": 1}, {"b": 1}),
        ({"a": None}, {}),
        ({"a": 1}, {"a": True}),
        ({"a": 2**53}, {"a": 2**53 + 1}),
        ({"a": [1, float("inf")]}, {"a": [1, float("inf")]}),
    ],
)
def test_malformed_or_different_outputs_cannot_be_reported_as_matching(a, b):
    result = validate(run(a), run(b))
    assert any(i["severity"] == "error" for i in result["issues"])
    assert not any(i["id"] == "determinism_ok" for i in result["issues"])


def test_requested_fields_must_exist_even_if_both_runs_omit_them():
    result = validate(run({"a": 1}), run({"a": 1}), fields=["a.price"])
    assert result["summary"]["details"]["inconsistencies"] == 1


def test_numeric_tolerance_applies_to_nested_lists_and_to_literal_dotted_keys():
    a = run({"order": {"profit": [2.0, 1.25]}, "x.y": 2})
    b = run({"order": {"profit": [2.0, 1.5]}, "x.y": 3})
    assert (
        validate(a, b, tolerance=0.25, fields=["order.profit"])["summary"]["details"][
            "inconsistencies"
        ]
        == 0
    )
    assert validate(a, b, tolerance=0.25)["summary"]["details"]["inconsistencies"] == 1
    assert validate(a, b)["summary"]["details"]["inconsistencies"] == 2


@pytest.mark.parametrize("tolerance", [float("inf"), float("nan"), -1, False])
def test_bad_tolerances_are_rejected(tolerance):
    with pytest.raises(ValueError):
        validate(run({"x": 1}), run({"x": 2}), tolerance=tolerance)


def test_large_integer_against_rounded_float_and_valid_exact_counts():
    data = validate(run({"a": 2**53 + 1}), run({"a": float(2**53)}), tolerance=0.25)
    assert data["summary"]["details"]["inconsistencies"] == 1
    equal = validate(run({"a": 2**53 + 1}), run({"a": 2**53 + 1}))
    assert equal["summary"]["details"]["checked_pairs"] == 1
    assert equal["issues"][0]["id"] == "determinism_ok"
