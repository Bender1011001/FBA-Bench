"""Compare the successful outputs in each runner and seed group."""

from __future__ import annotations

from numbers import Real
from typing import Any

from ._comparison import finite_number, tolerance, within_tolerance
from .registry import register_validator
from .types import Issue, ValidationOutput, normalize_output

_MISSING = object()


def _get_nested(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _same(a: Any, b: Any, tol: float) -> bool:
    if a is _MISSING or b is _MISSING:
        return False
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, Real) and isinstance(b, Real):
        try:
            return within_tolerance(
                finite_number(a, "output"), finite_number(b, "output"), tol
            )
        except ValueError:
            return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y, tol) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def determinism_check_validate(
    report: dict[str, Any], context: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Compare each successful repeat with the first usable output.

    Select nested fields with dotted paths. Without a selection all keys must
    be present in both runs. A missing field is distinct from a JSON null.
    """
    ctx = context or {}
    tol = tolerance(ctx.get("tolerance", 0.0))
    fields = ctx.get("fields")
    if fields is not None and (
        not isinstance(fields, list)
        or not all(isinstance(p, str) and p.strip() for p in fields)
    ):
        raise ValueError("fields must be a list of nonempty paths")
    out = ValidationOutput()
    groups = set()
    baselines: dict[tuple[str, int | str], tuple[int, dict[str, Any]]] = {}
    checked_pairs = inconsistencies = 0

    for index, run in enumerate(report.get("runs") or []):
        path = ["runs", str(index)]
        if not isinstance(run, dict):
            out.add_issue(
                Issue(
                    id="invalid_run",
                    severity="error",
                    message="Expected a run object",
                    path=path,
                )
            )
            continue
        runner, seed = run.get("runner_key"), run.get("seed")
        if not isinstance(runner, str) or not runner:
            out.add_issue(
                Issue(
                    id="missing_runner",
                    severity="warning",
                    message="Missing runner key",
                    path=path + ["runner_key"],
                )
            )
            continue
        if isinstance(seed, bool) or not isinstance(seed, (int, str)) or seed == "":
            out.add_issue(
                Issue(
                    id="missing_seed",
                    severity="warning",
                    message="Missing or invalid seed",
                    path=path + ["seed"],
                )
            )
            continue
        key = (runner, seed)
        groups.add(key)
        if run.get("status") != "success":
            out.add_issue(
                Issue(
                    id="non_success_skipped",
                    severity="info",
                    message=f"Skipped run {index} with status {run.get('status')}",
                    path=path,
                )
            )
            continue
        output = run.get("output")
        if (
            not isinstance(output, dict)
            or not output
            or not all(isinstance(k, str) for k in output)
        ):
            out.add_issue(
                Issue(
                    id="invalid_output",
                    severity="error",
                    message="A successful run needs a nonempty output object",
                    path=path + ["output"],
                )
            )
            continue
        if key not in baselines:
            baselines[key] = (index, output)
            continue

        base_index, base = baselines[key]
        checked_pairs += 1
        mismatches = 0
        for field in dict.fromkeys(fields or sorted(base.keys() | output.keys())):
            if fields:
                a, b = _get_nested(base, field), _get_nested(output, field)
                parts = field.split(".")
            else:
                a, b = base.get(field, _MISSING), output.get(field, _MISSING)
                parts = [field]
            if not _same(a, b, tol):
                mismatches += 1
                out.add_issue(
                    Issue(
                        id="determinism_mismatch",
                        severity="error",
                        message=f"Field {field!r} missing or different between runs {base_index} and {index} (tolerance {tol})",
                        path=path + ["output", *parts],
                    )
                )
        inconsistencies += mismatches
        if not mismatches:
            out.add_issue(
                Issue(
                    id="determinism_ok",
                    severity="info",
                    message=f"Outputs match for runner={runner} seed={seed}",
                    path=path,
                )
            )

    out.summary.details.update(
        {
            "groups": len(groups),
            "checked_pairs": checked_pairs,
            "inconsistencies": inconsistencies,
            "tolerance": tol,
            "fields": fields or "all",
        }
    )
    return normalize_output(out)


register_validator("determinism_check", determinism_check_validate)
