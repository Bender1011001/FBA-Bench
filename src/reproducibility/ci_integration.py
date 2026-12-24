import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from reproducibility.event_snapshots import EventSnapshot


class CIIntegration:
    """
    Handles CI-related tasks for reproducibility, such as:
    - Capturing event streams after builds for golden snapshot comparisons.
    - Providing utilities for verifying reproducibility in CI environments.
    """

    @staticmethod
    def get_current_git_sha() -> str:
        """
        Retrieves the current Git commit SHA.
        Returns 'unknown_sha' if not in a Git repository or command fails.
        """
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
                cwd=Path.cwd(),
                timeout=10,
            )
            return result.stdout.strip()
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            subprocess.TimeoutExpired,
        ):
            return "unknown_sha"

    @staticmethod
    def capture_golden_snapshot(
        events: List[Dict[str, Any]], run_id: str
    ) -> Optional[Path]:
        """
        Captures a golden event snapshot, typically after a successful build/test run in CI.
        The snapshot is named using the current Git SHA and a unique run_id.
        """
        git_sha = CIIntegration.get_current_git_sha()
        if git_sha == "unknown_sha":
            print(
                "Warning: Not in a Git repository. Cannot capture golden snapshot with SHA."
            )
            return None

        print(f"Capturing golden snapshot for Git SHA: {git_sha} and Run ID: {run_id}")
        return EventSnapshot.dump_events(events, git_sha, run_id)

    @staticmethod
    def verify_reproducibility(
        current_events: List[Dict[str, Any]],
        baseline_git_sha: str,
        baseline_run_id: str,
    ) -> bool:
        """
        Compares the current event stream against a previously captured golden snapshot.
        This function is designed to be used in CI to detect reproducibility regressions.

        Args:
            current_events (List[Dict[str, Any]]): The event stream from the current run.
            baseline_git_sha (str): The Git SHA of the baseline snapshot.
            baseline_run_id (str): The Run ID of the baseline snapshot.

        Returns:
            bool: True if event streams are identical, False otherwise.
        """
        # A JSON fallback supersedes a Parquet copy for the same run.
        stem = f"{baseline_git_sha}_{baseline_run_id}"
        directory = EventSnapshot.directory()
        path = directory / f"{stem}.json"
        if not path.exists():
            path = directory / f"{stem}.parquet"
        try:
            baseline_events = EventSnapshot.load_events(path)
            is_reproducible = EventSnapshot.compare_event_streams(
                current_events, baseline_events
            )
        except (OSError, ImportError, TypeError, ValueError, RuntimeError) as error:
            print(
                f"Could not compare run with {path}. Check both event streams and the file format. {error}"
            )
            return False

        if is_reproducible:
            print("Reproducibility check: PASSED. Event streams are identical.")
        else:
            print("Reproducibility check: FAILED. Event streams differ.")

        return is_reproducible


def _demo() -> int:
    """Exercise the writer and reader in an isolated directory."""
    import argparse
    import json
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__ or _demo.__doc__)
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable results"
    )
    args = parser.parse_args()
    events = [
        {
            "timestamp": "2026-01-01T00:00:00Z",
            "event_type": "order",
            "data": {"units": 4},
        },
        {
            "timestamp": "2026-01-01T00:05:00Z",
            "event_type": "shipment",
            "data": {"id": "A"},
        },
    ]
    with TemporaryDirectory() as folder:

        class Example(EventSnapshot):
            ARTIFACTS_DIR = Path(folder)

        path = Example.dump_events(events, "example", "offline")
        saved = Example.load_events(path)
        result = {
            "events": len(saved),
            "format": path.suffix[1:],
            "matches": Example.compare_event_streams(events, saved),
            "rejects_reorder": not Example.compare_event_streams(events[::-1], saved),
        }
    if args.json:
        print(json.dumps(result))
    else:
        print(f"{result['events']} events via {result['format']}")
        print(f"Exact replay matched: {result['matches']}")
        print(f"Reversed order rejected: {result['rejects_reorder']}")
    return 0 if result["matches"] and result["rejects_reorder"] else 1


if __name__ == "__main__":
    raise SystemExit(_demo())
