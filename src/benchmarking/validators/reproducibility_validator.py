"""Compare aligned metric samples from two runs and preserve the comparison.

A pass covers the supplied observations at one absolute tolerance. Optional
environment, version, statistical and audit diagnostics are separate checks.
"""

from __future__ import annotations

import json
import logging
import math
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from ._comparison import finite_number, tolerance as _tolerance, within_tolerance
from .audit_trail import AuditTrail, AuditTrailManager
from .deterministic import DeterministicEnvironment
from .statistical_validator import StatisticalSummary, StatisticalValidator
from .version_control import VersionControlManager, VersionManifest

logger = logging.getLogger(__name__)


def _validate_run_id(value: object) -> None:
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError("Run IDs must be non-empty strings or None")


def _samples(results: Dict[str, List[float]], label: str) -> Dict[str, List[float]]:
    if not isinstance(results, dict) or not results:
        raise ValueError(f"{label} results must be a nonempty dictionary")
    validated = {}
    for name, values in results.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{label} metric names must be nonempty strings")
        if not isinstance(values, list) or not values:
            raise ValueError(f"{label} metric {name!r} must be a nonempty list")
        validated[name] = [
            finite_number(value, f"{label} {name}[{index}]")
            for index, value in enumerate(values)
        ]
    return validated


@dataclass
class ReproducibilityReport:
    """The outcome of an aligned sample comparison. Legacy reports omit tolerance."""

    reference_run_id: Optional[str] = None
    current_run_id: Optional[str] = None
    overall_reproducible: bool = False
    metric_results: Dict[str, Any] = field(default_factory=dict)
    validation_timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    tolerance: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reference_run_id": self.reference_run_id,
            "current_run_id": self.current_run_id,
            "overall_reproducible": self.overall_reproducible,
            "metric_results": deepcopy(self.metric_results),
            "validation_timestamp": self.validation_timestamp.isoformat(),
            "tolerance": self.tolerance,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReproducibilityReport":
        if not isinstance(data, dict):
            raise ValueError("Expected a reproducibility report object")
        ts = data.get("validation_timestamp")
        if isinstance(ts, str):
            ts = datetime.fromisoformat(
                ts.removesuffix("Z") + ("+00:00" if ts.endswith("Z") else "")
            )
        if not isinstance(ts, datetime):
            raise ValueError("Expected an ISO validation_timestamp")
        metrics = data.get("metric_results")
        if not isinstance(metrics, dict) or not metrics:
            raise ValueError("Expected nonempty metric_results")
        for name, result in metrics.items():
            if (
                not isinstance(name, str)
                or not name.strip()
                or not isinstance(result, dict)
                or not isinstance(result.get("reproducible"), bool)
            ):
                raise ValueError(f"Invalid metric result for {name!r}")
        overall = data.get("overall_reproducible")
        if overall is not all(result["reproducible"] for result in metrics.values()):
            raise ValueError("overall_reproducible must agree with every metric")
        _validate_run_id(data.get("reference_run_id"))
        _validate_run_id(data.get("current_run_id"))
        tol = data.get("tolerance")
        return cls(
            reference_run_id=data.get("reference_run_id"),
            current_run_id=data.get("current_run_id"),
            overall_reproducible=overall,
            metric_results=deepcopy(metrics),
            validation_timestamp=ts,
            tolerance=None if tol is None else _tolerance(tol),
        )


@dataclass
class ValidationResult:
    """Detailed per-metric statistics for consumers of the original API."""

    metric_name: str
    reproducible: bool
    issues: List[str]
    reference_stats: Dict[str, Any]
    current_stats: Dict[str, Any]
    difference: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "reproducible": self.reproducible,
            "issues": self.issues,
            "reference_stats": self.reference_stats,
            "current_stats": self.current_stats,
            "difference": self.difference,
        }


@dataclass
class _ComponentCheck:
    """An optional diagnostic, independent of the per-metric pass flags."""

    component: str
    check_name: str
    passed: bool
    score: float
    details: Dict[str, Any]
    issues: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ReproducibilityValidator:
    """Validate paired metric samples and persist their pass or fail flags."""

    def __init__(self, storage_path: Optional[str] = None):
        """
        Initialize the reproducibility validator.

        Args:
            storage_path: Path to store validation results
        """
        self.storage_path = (
            Path(storage_path)
            if storage_path
            else Path.cwd() / "reproducibility_reports"
        )
        self.storage_path.mkdir(parents=True, exist_ok=True)

        # Initialize component validators (kept for compatibility in integration paths)
        self.deterministic_env = DeterministicEnvironment()
        self.version_manager = VersionControlManager()
        self.statistical_validator = StatisticalValidator()
        self.audit_manager = AuditTrailManager()

        self.weights = {
            "deterministic": 0.25,
            "version_control": 0.25,
            "statistical": 0.25,
            "audit_trail": 0.25,
        }
        self.validation_history: List[ReproducibilityReport] = []

        logger.info(
            f"Initialized ReproducibilityValidator with storage at: {self.storage_path}"
        )

    def validate_reproducibility(
        self,
        *,
        reference_results: Dict[str, List[float]],
        current_results: Dict[str, List[float]],
        tolerance: float = 0.0,
        reference_run_id: Optional[str] = None,
        current_run_id: Optional[str] = None,
        **_: Any,
    ) -> ReproducibilityReport:
        """Check each pair in order, including the boundary of the absolute tolerance.

        A missing metric or length mismatch is a failed comparison. Malformed
        samples and invalid tolerances are input errors and leave no history.
        """
        _validate_run_id(reference_run_id)
        _validate_run_id(current_run_id)
        tolerance = _tolerance(tolerance)
        reference = _samples(reference_results, "Reference")
        current = _samples(current_results, "Current")
        metrics: Dict[str, Any] = {}
        for name in sorted(reference.keys() | current.keys()):
            ref = reference.get(name, [])
            cur = current.get(name, [])
            issues: List[str] = []
            if not ref:
                issues.append("Missing in reference results")
            elif not cur:
                issues.append("Missing in current results")
            elif len(ref) != len(cur):
                issues.append("Different array lengths")
            else:
                for i, (a, b) in enumerate(zip(ref, cur)):
                    if not within_tolerance(a, b, tolerance):
                        issues.append(f"Absolute tolerance exceeded at index {i}")
                        break
            metrics[name] = {
                "reproducible": not issues,
                "issues": issues,
                "reference_count": len(ref),
                "current_count": len(cur),
            }
        report = ReproducibilityReport(
            reference_run_id=reference_run_id,
            current_run_id=current_run_id,
            overall_reproducible=all(v["reproducible"] for v in metrics.values()),
            metric_results=metrics,
            tolerance=tolerance,
        )
        self.validation_history.append(deepcopy(report))
        return report

    def _validate_deterministic_execution(
        self, run_id: str, audit_trail: AuditTrail
    ) -> List[_ComponentCheck]:
        """Validate deterministic execution."""
        results = []

        try:
            # Check if deterministic environment is active
            is_active = self.deterministic_env.is_active

            results.append(
                _ComponentCheck(
                    component="deterministic",
                    check_name="environment_active",
                    passed=is_active,
                    score=1.0 if is_active else 0.0,
                    details={"is_active": is_active},
                    issues=(
                        ["Deterministic environment not active"]
                        if not is_active
                        else []
                    ),
                )
            )

            # Get environment state
            env_state = self.deterministic_env.current_state

            if env_state:
                results.append(
                    _ComponentCheck(
                        component="deterministic",
                        check_name="state_consistency",
                        passed=True,
                        score=1.0,
                        details={
                            "random_seed": env_state.random_seed,
                            "python_hash_seed": env_state.python_hash_seed,
                            "state_hash": env_state.state_hash,
                        },
                        issues=[],
                    )
                )
            else:
                results.append(
                    _ComponentCheck(
                        component="deterministic",
                        check_name="state_consistency",
                        passed=False,
                        score=0.0,
                        details={},
                        issues=["No environment state available"],
                    )
                )

            # Log to audit trail
            self.audit_manager.log_event(
                run_id=audit_trail.run_id,
                component="DeterministicValidator",
                action="validate_deterministic_execution",
                event_type="validation",
                details={"results": [r.to_dict() for r in results]},
                severity="info",
            )

        except Exception as e:
            logger.error(f"Error in deterministic validation: {e}")
            results.append(
                _ComponentCheck(
                    component="deterministic",
                    check_name="validation_error",
                    passed=False,
                    score=0.0,
                    details={"error": str(e)},
                    issues=[f"Validation error: {e!s}"],
                )
            )

        return results

    def _validate_version_control(
        self,
        run_id: str,
        reference_manifest: Optional[VersionManifest],
        audit_trail: AuditTrail,
    ) -> List[_ComponentCheck]:
        """Validate version control."""
        results = []

        try:
            # Create current manifest
            current_manifest = self.version_manager.create_manifest(
                f"validation_{run_id}"
            )

            # Add common components
            try:
                self.version_manager.add_python_module(
                    "numpy", {"purpose": "numerical_computing"}
                )
            except ImportError:
                pass

            try:
                self.version_manager.add_python_module(
                    "scipy", {"purpose": "statistical_analysis"}
                )
            except ImportError:
                pass

            try:
                self.version_manager.add_python_module(
                    "pandas", {"purpose": "data_analysis"}
                )
            except ImportError:
                pass

            # Check if reference manifest is provided
            if reference_manifest is None:
                results.append(
                    _ComponentCheck(
                        component="version_control",
                        check_name="reference_available",
                        passed=False,
                        score=0.0,
                        details={},
                        issues=["No reference manifest provided for comparison"],
                    )
                )
            else:
                # Compare manifests
                comparison = self.version_manager.compare_manifests(
                    reference_manifest, current_manifest
                )

                # Calculate score based on differences
                total_components = len(reference_manifest.components)
                if total_components == 0:
                    score = 0.0  # No components to compare
                else:
                    unchanged_components = len(
                        comparison["differences"]["components"]["unchanged"]
                    )
                    score = unchanged_components / total_components

                results.append(
                    _ComponentCheck(
                        component="version_control",
                        check_name="component_consistency",
                        passed=score >= 0.9,  # 90% threshold
                        score=score,
                        details=comparison,
                        issues=(
                            [
                                f"Modified components: {len(comparison['differences']['components']['changed'])}",
                                f"Added components: {len(comparison['differences']['components']['added'])}",
                                f"Removed components: {len(comparison['differences']['components']['removed'])}",
                            ]
                            if score < 0.9
                            else []
                        ),
                    )
                )

                # Verify reproducibility
                verification = self.version_manager.verify_reproducibility(
                    reference_manifest
                )

                results.append(
                    _ComponentCheck(
                        component="version_control",
                        check_name="reproducibility_verification",
                        passed=verification["overall_reproducible"],
                        score=1.0 if verification["overall_reproducible"] else 0.0,
                        details=verification,
                        issues=(
                            ["Components not reproducible"]
                            if not verification["overall_reproducible"]
                            else []
                        ),
                    )
                )

            # Log to audit trail
            self.audit_manager.log_event(
                run_id=audit_trail.run_id,
                component="VersionControlValidator",
                action="validate_version_control",
                event_type="validation",
                details={"results": [r.to_dict() for r in results]},
                severity="info",
            )

        except Exception as e:
            logger.error(f"Error in version control validation: {e}")
            results.append(
                _ComponentCheck(
                    component="version_control",
                    check_name="validation_error",
                    passed=False,
                    score=0.0,
                    details={"error": str(e)},
                    issues=[f"Validation error: {e!s}"],
                )
            )

        return results

    def _validate_statistical_results(
        self,
        run_id: str,
        reference_results: Optional[Dict[str, Any]],
        current_results: Optional[Dict[str, Any]],
        audit_trail: AuditTrail,
    ) -> List[_ComponentCheck]:
        """
        Flag significant differences using independent two-sample Welch tests.
        A nonsignificant result alone does not establish equivalence.
        Expects both current_results and reference_results to provide arrays for key metrics.
        """
        results: List[_ComponentCheck] = []
        try:
            if reference_results is None or current_results is None:
                results.append(
                    _ComponentCheck(
                        component="statistical",
                        check_name="results_available",
                        passed=False,
                        score=0.0,
                        details={
                            "reference_available": reference_results is not None,
                            "current_available": current_results is not None,
                        },
                        issues=["Missing reference or current results for comparison"],
                    )
                )
                return results

            # Define key metrics expected to be present
            key_metrics = [
                "total_profit_series",
                "final_market_share_series",
                "revenue_series",
            ]
            metric_findings: Dict[str, Any] = {}

            for metric in key_metrics:
                ref = reference_results.get(metric)
                cur = current_results.get(metric)
                if (
                    not isinstance(ref, list)
                    or not isinstance(cur, list)
                    or len(ref) < 2
                    or len(cur) < 2
                ):
                    metric_findings[metric] = {"status": "missing_or_insufficient_data"}
                    continue
                try:
                    test: StatisticalSummary = (
                        self.statistical_validator.calculate_summary(cur)
                    )
                    ref_summary: StatisticalSummary = (
                        self.statistical_validator.calculate_summary(ref)
                    )
                    ttest = self.statistical_validator.t_test_two_samples(
                        cur, ref, alpha=0.05, equal_var=False, alternative="two-sided"
                    )
                    metric_findings[metric] = {
                        "p_value": ttest.p_value,
                        "significant": ttest.is_significant(),
                        "current_mean": test.mean,
                        "reference_mean": ref_summary.mean,
                        "conclusion": ttest.conclusion,
                    }
                except Exception as e:
                    metric_findings[metric] = {"status": "error", "error": str(e)}

            # Each expected series contributes once. Missing and failed tests
            # cannot count as evidence for a comparable distribution.
            issues = [
                k
                for k, v in metric_findings.items()
                if v.get("significant") is not False
            ]
            results.append(
                _ComponentCheck(
                    component="statistical",
                    check_name="result_consistency",
                    passed=not issues,
                    score=(len(key_metrics) - len(issues)) / len(key_metrics),
                    details=metric_findings,
                    issues=issues,
                )
            )

            self.audit_manager.log_event(
                run_id=audit_trail.run_id,
                component="StatisticalValidator",
                action="validate_statistical_results",
                event_type="validation",
                details={"results": [r.to_dict() for r in results]},
                severity="info",
            )
        except Exception as e:
            logger.error(f"Error in statistical validation: {e}")
            results.append(
                _ComponentCheck(
                    component="statistical",
                    check_name="validation_error",
                    passed=False,
                    score=0.0,
                    details={"error": str(e)},
                    issues=[f"Validation error: {e!s}"],
                )
            )
        return results

    def _validate_audit_trail(
        self, run_id: str, audit_trail: AuditTrail
    ) -> List[_ComponentCheck]:
        """Validate audit trail."""
        results = []

        try:
            # Check if audit trail exists
            if audit_trail is None:
                results.append(
                    _ComponentCheck(
                        component="audit_trail",
                        check_name="trail_exists",
                        passed=False,
                        score=0.0,
                        details={},
                        issues=["No audit trail available"],
                    )
                )
                return results

            # Verify trail integrity
            integrity_ok = self.audit_manager.verify_trail_integrity(audit_trail)

            results.append(
                _ComponentCheck(
                    component="audit_trail",
                    check_name="integrity",
                    passed=integrity_ok,
                    score=1.0 if integrity_ok else 0.0,
                    details={"checksum": audit_trail.checksum},
                    issues=(
                        ["Audit trail integrity check failed"]
                        if not integrity_ok
                        else []
                    ),
                )
            )

            # Check event completeness
            event_count = len(audit_trail.events)
            min_expected_events = 5  # Minimum expected events for a complete run

            completeness_score = min(1.0, event_count / min_expected_events)

            results.append(
                _ComponentCheck(
                    component="audit_trail",
                    check_name="completeness",
                    passed=completeness_score >= 0.8,
                    score=completeness_score,
                    details={
                        "event_count": event_count,
                        "min_expected": min_expected_events,
                    },
                    issues=(
                        [f"Insufficient events: {event_count}/{min_expected_events}"]
                        if completeness_score < 0.8
                        else []
                    ),
                )
            )

            # Check for error events
            error_events = [
                e for e in audit_trail.events if e.severity in ["error", "critical"]
            ]
            error_rate = len(error_events) / event_count if event_count > 0 else 0.0

            error_score = max(0.0, 1.0 - (error_rate * 10))  # Penalize for errors

            results.append(
                _ComponentCheck(
                    component="audit_trail",
                    check_name="error_rate",
                    passed=error_score >= 0.9,  # Max 1% error rate
                    score=error_score,
                    details={
                        "error_count": len(error_events),
                        "error_rate": error_rate,
                    },
                    issues=(
                        [f"High error rate: {error_rate:.2%}"]
                        if error_score < 0.9
                        else []
                    ),
                )
            )

            # Log to audit trail
            self.audit_manager.log_event(
                run_id=audit_trail.run_id,
                component="AuditTrailValidator",
                action="validate_audit_trail",
                event_type="validation",
                details={"results": [r.to_dict() for r in results]},
                severity="info",
            )

        except Exception as e:
            logger.error(f"Error in audit trail validation: {e}")
            results.append(
                _ComponentCheck(
                    component="audit_trail",
                    check_name="validation_error",
                    passed=False,
                    score=0.0,
                    details={"error": str(e)},
                    issues=[f"Validation error: {e!s}"],
                )
            )

        return results

    def _calculate_overall_score(
        self, component_results: Dict[str, List[_ComponentCheck]]
    ) -> float:
        """Calculate overall reproducibility score."""
        overall_score = 0.0

        for component, results in component_results.items():
            if not results:
                continue

            # Calculate average score for this component
            component_score = sum(r.score for r in results) / len(results)

            # Apply weight
            weight = self.weights.get(component, 0.0)
            overall_score += component_score * weight

        return overall_score

    def _generate_recommendations(
        self, component_results: Dict[str, List[_ComponentCheck]]
    ) -> List[str]:
        """Generate recommendations based on validation results."""
        recommendations = []

        for component, results in component_results.items():
            for result in results:
                if not result.passed:
                    # Generate specific recommendations based on component and check
                    if component == "deterministic":
                        if result.check_name == "environment_active":
                            recommendations.append(
                                "Enable deterministic execution environment for reproducible random seeds"
                            )
                        elif result.check_name == "state_consistency":
                            recommendations.append(
                                "Ensure consistent environment state across benchmark runs"
                            )

                    elif component == "version_control":
                        if result.check_name == "reference_available":
                            recommendations.append(
                                "Provide reference version manifest for reproducibility comparison"
                            )
                        elif result.check_name == "component_consistency":
                            recommendations.append(
                                "Ensure consistent versions of all components across benchmark runs"
                            )
                        elif result.check_name == "reproducibility_verification":
                            recommendations.append(
                                "Verify that all components are reproducible with exact versions"
                            )

                    elif component == "statistical":
                        if result.check_name == "results_available":
                            recommendations.append(
                                "Provide both reference and current results for statistical comparison"
                            )
                        elif result.check_name == "result_validity":
                            recommendations.append(
                                "Improve result quality by addressing statistical validity issues"
                            )
                        elif result.check_name == "result_consistency":
                            recommendations.append(
                                "Investigate inconsistencies between reference and current results"
                            )

                    elif component == "audit_trail":
                        if result.check_name == "trail_exists":
                            recommendations.append(
                                "Enable audit trail logging for complete traceability"
                            )
                        elif result.check_name == "integrity":
                            recommendations.append(
                                "Ensure audit trail integrity with proper checksums"
                            )
                        elif result.check_name == "completeness":
                            recommendations.append(
                                "Improve audit trail completeness with more detailed event logging"
                            )
                        elif result.check_name == "error_rate":
                            recommendations.append(
                                "Reduce error rate in benchmark execution"
                            )

        # Remove duplicates and limit to top recommendations
        unique_recommendations = list(set(recommendations))
        return unique_recommendations[:10]  # Top 10 recommendations

    def save_report(
        self, report: ReproducibilityReport, filename: Optional[str] = None
    ) -> str:
        """Save a validated report. Default file names are unique even within one tick."""
        record = ReproducibilityReport.from_dict(report.to_dict())
        payload = json.dumps(record.to_dict(), indent=2, allow_nan=False) + "\n"
        auto = filename is None
        if filename is None:
            filename = (
                f"report_{record.validation_timestamp:%Y%m%d_%H%M%S}_{uuid4().hex}.json"
            )
        report_path = self.storage_path / filename
        with report_path.open("x" if auto else "w", encoding="utf-8") as f:
            f.write(payload)
        return str(report_path)

    def load_report(self, filename: str) -> Optional[ReproducibilityReport]:
        """Return None for an unreadable or inconsistent report, with a diagnostic."""
        try:
            text = (self.storage_path / filename).read_text(encoding="utf-8")
            return ReproducibilityReport.from_dict(json.loads(text))
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Failed to load reproducibility report %s: %s", filename, exc)
            return None

    def list_reports(self) -> List[str]:
        return sorted(p.name for p in self.storage_path.glob("*.json") if p.is_file())

    def get_validation_history(self) -> List[ReproducibilityReport]:
        return deepcopy(self.validation_history)

    def clear_validation_history(self) -> None:
        self.validation_history.clear()

    def compare_reports(
        self, report1: ReproducibilityReport, report2: ReproducibilityReport
    ) -> Dict[str, Any]:
        """Describe metric pass fractions, comparing only matching protocols.

        Each metric counts once. Deltas are undefined without the same named
        reference run, metric set, reference lengths and absolute tolerance.
        """
        reports = [
            ReproducibilityReport.from_dict(r.to_dict()) for r in (report1, report2)
        ]
        a, b = reports
        names = sorted(a.metric_results.keys() | b.metric_results.keys())
        comparable = (
            a.reference_run_id is not None
            and a.reference_run_id == b.reference_run_id
            and a.tolerance is not None
            and a.tolerance == b.tolerance
            and a.metric_results.keys() == b.metric_results.keys()
            and all(
                a.metric_results[k].get("reference_count") is not None
                and a.metric_results[k]["reference_count"]
                == b.metric_results[k].get("reference_count")
                for k in names
            )
        )
        fractions = [
            sum(v["reproducible"] for v in r.metric_results.values())
            / len(r.metric_results)
            for r in reports
        ]
        comparisons = {}
        for name in names:
            flags = [
                r.metric_results.get(name, {}).get("reproducible") for r in reports
            ]
            difference = int(flags[1]) - int(flags[0]) if comparable else None
            comparisons[name] = {
                "scores": flags,
                "difference": difference,
                "improved": difference > 0 if difference is not None else None,
            }
        return {
            "run_ids": [r.current_run_id for r in reports],
            "reference_run_ids": [r.reference_run_id for r in reports],
            "timestamps": [r.validation_timestamp.isoformat() for r in reports],
            "tolerances": [r.tolerance for r in reports],
            "comparable": comparable,
            "overall_scores": fractions,
            "score_difference": fractions[1] - fractions[0] if comparable else None,
            "component_comparisons": comparisons,
        }

    def set_validation_weights(self, weights: Dict[str, float]) -> None:
        """Replace the diagnostic weights. This does not relax any metric comparison."""
        allowed = {"deterministic", "version_control", "statistical", "audit_trail"}
        if not set(weights) <= allowed:
            raise ValueError(f"Expected weights for a subset of {sorted(allowed)}")
        values = {key: finite_number(value, key) for key, value in weights.items()}
        if any(v < 0 or v > 1 for v in values.values()) or not math.isclose(
            sum(values.values()), 1.0
        ):
            raise ValueError("Component weights must be nonnegative and sum to 1")
        self.weights = values
