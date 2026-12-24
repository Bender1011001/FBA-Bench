import datetime
import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class LLMInteractionLog:
    """Log entry for LLM interactions."""

    timestamp: str
    prompt_hash: str
    model: str
    temperature: float
    cache_hit: bool
    response_hash: str
    deterministic_mode: bool
    validation_passed: bool
    response_time_ms: float


@dataclass
class SnapshotMetadata:
    """Enhanced metadata for event snapshots."""

    simulation_mode: str
    master_seed: Optional[int]
    llm_cache_status: Dict[str, Any]
    determinism_validation: Dict[str, Any]
    snapshot_version: str = "2.0"
    reproducibility_features_enabled: Dict[str, bool] = field(default_factory=dict)


_DEFAULT_DIR = Path("artifacts")
ARTIFACTS_DIR = _DEFAULT_DIR


def _canonical(events: List[Dict[str, Any]]) -> str:
    """Compare JSON events before any tabular conversion can coerce their values."""
    if not isinstance(events, list) or any(not isinstance(e, dict) for e in events):
        raise ValueError("Expected a list of event objects")
    return json.dumps(events, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _write_json(path: Path, content: str) -> None:
    # Finish serialization and writing before replacing a previous run.
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_text(content + "\n", encoding="utf-8")
        staged.replace(path)


class EventSnapshot:
    """
    Enhanced event snapshot management with LLM interaction logging and
    reproducibility metadata integration.

    Manages the dumping and comparison of simulation event streams with
    support for deterministic LLM tracking and golden master validation.
    """

    # Class-level storage for LLM interactions
    _llm_interactions: List[LLMInteractionLog] = []
    _snapshot_metadata: Optional[SnapshotMetadata] = None

    # Expose artifacts directory as a class attribute for external callers/tests
    ARTIFACTS_DIR = ARTIFACTS_DIR

    @classmethod
    def directory(cls) -> Path:
        """Support both the module default and per-class directory overrides."""
        return ARTIFACTS_DIR if cls.ARTIFACTS_DIR == _DEFAULT_DIR else cls.ARTIFACTS_DIR

    @classmethod
    def dump_events(
        cls, events: List[Dict[str, Any]], git_sha: str, run_id: str
    ) -> Path:
        """Write exact event rows as Parquet when lossless, otherwise as JSON."""
        raw = _canonical(events)
        directory = cls.directory()
        directory.mkdir(parents=True, exist_ok=True)
        stem = f"{git_sha}_{run_id}"
        json_path = directory / f"{stem}.json"
        parquet = directory / f"{stem}.parquet"

        # Sparse columns and mixed types can silently change integers or add nulls.
        # Keep using JSON for a run that already has a JSON baseline.
        if events and not json_path.exists():
            with TemporaryDirectory(dir=directory) as temp:
                staged = Path(temp) / parquet.name
                try:
                    pd.DataFrame(events).to_parquet(staged, index=False)
                    if _canonical(cls.load_events(staged)) == raw:
                        staged.replace(parquet)
                        return parquet
                except (
                    ImportError,
                    TypeError,
                    ValueError,
                    RuntimeError,
                    OverflowError,
                    OSError,
                ) as exc:
                    logger.debug("Using JSON for %s: %s", stem, exc)
        _write_json(json_path, raw)
        return json_path

    @staticmethod
    def load_events(file_path: Path) -> List[Dict[str, Any]]:
        """Read the requested snapshot. A missing Parquet path may have a JSON fallback."""
        if file_path.suffix == ".parquet" and file_path.exists():
            return pd.read_parquet(file_path).to_dict(orient="records")
        json_path = file_path.with_suffix(".json")
        data = json.loads(json_path.read_text(encoding="utf-8"))
        _canonical(data)
        return data

    @staticmethod
    def compare_event_streams(
        events1: List[Dict[str, Any]], events2: List[Dict[str, Any]]
    ) -> bool:
        """Require the same events in the same order, ignoring object key order."""
        return _canonical(events1) == _canonical(events2)

    @staticmethod
    def generate_event_stream_hash(events: List[Dict[str, Any]]) -> str:
        """Fingerprint the same representation used for exact event comparison."""
        data = _canonical(events)
        if not events:
            return "empty_event_stream"
        return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def log_llm_interaction(
        cls,
        prompt_hash: str,
        model: str,
        temperature: float,
        cache_hit: bool,
        response_hash: str,
        deterministic_mode: bool,
        validation_passed: bool,
        response_time_ms: float,
    ):
        """
        Log an LLM interaction for inclusion in snapshots.

        Args:
            prompt_hash: Hash of the input prompt
            model: Model name used
            temperature: Sampling temperature
            cache_hit: Whether response came from cache
            response_hash: Hash of the response
            deterministic_mode: Whether operating in deterministic mode
            validation_passed: Whether response validation passed
            response_time_ms: Response time in milliseconds
        """
        interaction = LLMInteractionLog(
            timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            prompt_hash=prompt_hash,
            model=model,
            temperature=temperature,
            cache_hit=cache_hit,
            response_hash=response_hash,
            deterministic_mode=deterministic_mode,
            validation_passed=validation_passed,
            response_time_ms=response_time_ms,
        )

        cls._llm_interactions.append(interaction)
        logger.debug(
            f"Logged LLM interaction: {prompt_hash[:16]}... (cache_hit: {cache_hit})"
        )

    @classmethod
    def set_snapshot_metadata(
        cls,
        simulation_mode: str,
        master_seed: Optional[int] = None,
        llm_cache_status: Optional[Dict[str, Any]] = None,
        determinism_validation: Optional[Dict[str, Any]] = None,
        reproducibility_features_enabled: Optional[Dict[str, bool]] = None,
    ):
        """
        Set enhanced metadata for snapshots.

        Args:
            simulation_mode: Current simulation mode
            master_seed: Master seed if set
            llm_cache_status: LLM cache statistics
            determinism_validation: Determinism validation results
            reproducibility_features_enabled: Status of reproducibility features
        """
        cls._snapshot_metadata = SnapshotMetadata(
            simulation_mode=simulation_mode,
            master_seed=master_seed,
            llm_cache_status=llm_cache_status or {},
            determinism_validation=determinism_validation or {},
            reproducibility_features_enabled=reproducibility_features_enabled or {},
        )

        logger.debug(
            f"Set snapshot metadata: mode={simulation_mode}, seed={master_seed}"
        )

    @classmethod
    def dump_events_with_metadata(
        cls,
        events: List[Dict[str, Any]],
        git_sha: str,
        run_id: str,
        include_llm_interactions: bool = True,
        include_reproducibility_metadata: bool = True,
    ) -> Optional[Path]:
        """
        Enhanced event dumping with LLM interactions and reproducibility metadata.

        Args:
            events: Event stream to dump
            git_sha: Git SHA for file naming
            run_id: Run ID for file naming
            include_llm_interactions: Whether to include LLM interaction logs
            include_reproducibility_metadata: Whether to include reproducibility metadata

        Returns:
            Path to created snapshot file
        """
        if not events:
            logger.warning("No events to dump. Skipping snapshot creation.")
            return None

        # Prepare enhanced event data
        enhanced_data: Dict[str, Any] = {
            "events": events,
            "snapshot_metadata": {
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "git_sha": git_sha,
                "run_id": run_id,
                "event_count": len(events),
                "snapshot_version": "2.0",
            },
        }

        # Add LLM interactions if requested
        if include_llm_interactions and cls._llm_interactions:
            enhanced_data["llm_interactions"] = [
                asdict(interaction) for interaction in cls._llm_interactions
            ]
            enhanced_data["snapshot_metadata"]["llm_interaction_count"] = len(
                cls._llm_interactions
            )

        # Add reproducibility metadata if available
        if include_reproducibility_metadata and cls._snapshot_metadata:
            enhanced_data["reproducibility_metadata"] = asdict(cls._snapshot_metadata)

        # Metadata belongs to this file. Missing Parquet support must never discard it.
        encoded = json.dumps(enhanced_data, allow_nan=False, indent=2)
        standard = cls.dump_events(events, git_sha, run_id)
        path = standard.with_name(f"{standard.stem}_enhanced.json")
        _write_json(path, encoded)
        return path

    @classmethod
    def load_enhanced_snapshot(cls, file_path: Path) -> Dict[str, Any]:
        """Read recorded evidence only, including legacy files with bare event lists."""
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            data = {"events": data}
        if not isinstance(data, dict) or "events" not in data:
            raise ValueError(f"Missing event list in {file_path}")
        _canonical(data["events"])
        calls = data.get("llm_interactions", [])
        if not isinstance(calls, list) or any(not isinstance(c, dict) for c in calls):
            raise ValueError(f"Invalid interaction list in {file_path}")
        for i, call in enumerate(calls):
            for key in ("prompt_hash", "model", "response_hash"):
                if not isinstance(call.get(key), str) or not call[key].strip():
                    raise ValueError(f"Missing {key} in interaction {i} of {file_path}")
        for name in ("snapshot_metadata", "reproducibility_metadata"):
            if not isinstance(data.get(name, {}), dict):
                raise ValueError(f"Invalid {name} in {file_path}")
        summary = data.get("snapshot_metadata", {})
        for key, rows in (
            ("event_count", data["events"]),
            ("llm_interaction_count", calls),
        ):
            if key in summary and (
                type(summary[key]) is not int or summary[key] != len(rows)
            ):
                raise ValueError(
                    f"{key} in {file_path} does not match the recorded rows"
                )
        return data

    @classmethod
    def validate_snapshot_reproducibility(
        cls,
        snapshot1_path: Path,
        snapshot2_path: Path,
        tolerance_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Validate reproducibility between two snapshots.

        Args:
            snapshot1_path: Path to first snapshot
            snapshot2_path: Path to second snapshot
            tolerance_config: Tolerance configuration for comparisons

        Returns:
            Validation result with detailed analysis
        """
        try:
            # Load both snapshots
            snapshot1 = cls.load_enhanced_snapshot(snapshot1_path)
            snapshot2 = cls.load_enhanced_snapshot(snapshot2_path)

            validation_result: Dict[str, Any] = {
                "is_reproducible": True,
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "snapshot1_path": str(snapshot1_path),
                "snapshot2_path": str(snapshot2_path),
                "issues": [],
                "warnings": [],
                "statistics": {},
            }

            # Compare events
            events1 = snapshot1.get("events", [])
            events2 = snapshot2.get("events", [])

            events_match = cls.compare_event_streams(events1, events2)
            validation_result["events_match"] = events_match

            if not events_match:
                validation_result["is_reproducible"] = False
                validation_result["issues"].append("Event streams do not match")

            # Compare LLM interactions if available
            llm1 = snapshot1.get("llm_interactions", [])
            llm2 = snapshot2.get("llm_interactions", [])

            if llm1 or llm2:
                llm_match = cls._compare_llm_interactions(llm1, llm2, tolerance_config)
                validation_result["llm_interactions_match"] = llm_match

                if not llm_match:
                    validation_result["is_reproducible"] = False
                    validation_result["issues"].append("LLM interactions do not match")

            # Compare reproducibility metadata
            meta1 = snapshot1.get("reproducibility_metadata", {})
            meta2 = snapshot2.get("reproducibility_metadata", {})

            if meta1 or meta2:
                # Compare key reproducibility settings
                key_fields = ["simulation_mode", "master_seed"]
                missing = object()
                for key in key_fields:
                    if meta1.get(key, missing) != meta2.get(key, missing):
                        validation_result["warnings"].append(
                            f"Reproducibility metadata differs: {key}"
                        )

            # Generate statistics
            validation_result["statistics"] = {
                "snapshot1_events": len(events1),
                "snapshot2_events": len(events2),
                "snapshot1_llm_interactions": len(llm1),
                "snapshot2_llm_interactions": len(llm2),
                "events_hash_1": cls.generate_event_stream_hash(events1),
                "events_hash_2": cls.generate_event_stream_hash(events2),
            }

            logger.info(
                f"Snapshot validation: {'PASSED' if validation_result['is_reproducible'] else 'FAILED'}"
            )

            return validation_result

        except (OSError, TypeError, ValueError) as e:
            logger.error(f"Snapshot validation failed: {e}")
            return {
                "is_reproducible": False,
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "error": str(e),
                "issues": [f"Validation error: {e}"],
            }

    @classmethod
    def _compare_llm_interactions(
        cls,
        interactions1: List[Dict[str, Any]],
        interactions2: List[Dict[str, Any]],
        tolerance_config: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Compare LLM interaction logs between snapshots.

        Args:
            interactions1: First set of LLM interactions
            interactions2: Second set of LLM interactions
            tolerance_config: Tolerance for comparisons

        Returns:
            True if interactions match within tolerance
        """
        if len(interactions1) != len(interactions2):
            logger.warning(
                f"LLM interaction count mismatch: {len(interactions1)} vs {len(interactions2)}"
            )
            return False

        tolerance = tolerance_config or {}
        time_tolerance_ms = tolerance.get("time_tolerance_ms", 100.0)

        for i, (int1, int2) in enumerate(zip(interactions1, interactions2)):
            # Compare critical fields
            critical_fields = [
                "prompt_hash",
                "model",
                "temperature",
                "response_hash",
                "deterministic_mode",
                "validation_passed",
            ]

            for key in critical_fields:
                if int1.get(key) != int2.get(key):
                    logger.warning(f"LLM interaction {i} field mismatch: {key}")
                    return False

            # Compare response time with tolerance
            time1 = int1.get("response_time_ms", 0)
            time2 = int2.get("response_time_ms", 0)

            if abs(time1 - time2) > time_tolerance_ms:
                logger.warning(
                    f"LLM interaction {i} response time difference: {abs(time1 - time2)}ms"
                )
                # Don't fail on timing differences, just warn

        return True

    @classmethod
    def clear_llm_interactions(cls):
        """Clear accumulated LLM interaction logs."""
        cls._llm_interactions.clear()
        logger.debug("Cleared LLM interaction logs")

    @classmethod
    def get_llm_interaction_summary(cls) -> Dict[str, Any]:
        """
        Get summary of accumulated LLM interactions.

        Returns:
            Summary statistics of LLM interactions
        """
        if not cls._llm_interactions:
            return {"total_interactions": 0}

        cache_hits = sum(1 for i in cls._llm_interactions if i.cache_hit)
        deterministic_calls = sum(
            1 for i in cls._llm_interactions if i.deterministic_mode
        )
        validation_failures = sum(
            1 for i in cls._llm_interactions if not i.validation_passed
        )

        avg_response_time = sum(
            i.response_time_ms for i in cls._llm_interactions
        ) / len(cls._llm_interactions)

        models_used = set(i.model for i in cls._llm_interactions)

        return {
            "total_interactions": len(cls._llm_interactions),
            "cache_hits": cache_hits,
            "cache_hit_ratio": cache_hits / len(cls._llm_interactions),
            "deterministic_calls": deterministic_calls,
            "validation_failures": validation_failures,
            "average_response_time_ms": avg_response_time,
            "models_used": sorted(models_used),
            "first_interaction": (
                cls._llm_interactions[0].timestamp if cls._llm_interactions else None
            ),
            "last_interaction": (
                cls._llm_interactions[-1].timestamp if cls._llm_interactions else None
            ),
        }
