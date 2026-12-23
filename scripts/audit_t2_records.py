"""Compare the stored T2 summary with the six model records, offline."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "public_results/agentic/openrouter_tier_runs/t2"
SAVED = ROOT / "experiments/t2_inventory.json"


def index(rows: list[dict[str, Any]], source: str) -> dict[str, dict[str, Any]]:
    records = {}
    for row in rows:
        slug = row["model_slug"]
        if not slug or row["tier"] != "T2" or slug in records:
            raise ValueError(
                f"{source} has a duplicate or invalid T2 model ID: {slug!r}"
            )
        records[slug] = row
    return records


def audit(folder: Path = SOURCE) -> dict[str, Any]:
    summary = index(json.loads((folder / "summary.json").read_bytes()), "summary")
    files = sorted(p for p in folder.glob("*.json") if p.name != "summary.json")
    details = index([json.loads(p.read_bytes()) for p in files], "detail files")
    if not summary or summary.keys() != details.keys():
        raise ValueError(
            f"Check the model files. Unpaired IDs: {sorted(summary.keys() ^ details.keys())}"
        )
    rows = []
    for slug in sorted(summary):
        entry, detail = summary[slug], details[slug]
        same_id = entry["run_id"] == detail["run_id"]
        errors = detail["metrics"]["errors"]
        if "raw output missing" in errors:
            status = "missing_output"
        elif not same_id or entry != detail:
            status = "record_mismatch"
        elif not detail["success"] or detail["exit_code"] != 0:
            status = "failed"
        elif errors:
            status = "recorded_errors"
        else:
            status = "no_recorded_errors"
        rows.append(
            {
                "model": slug,
                "status": status,
                "summary_success": entry["success"],
                "detail_success": detail["success"],
                "same_run_id": same_id,
                "same_record": entry == detail,
                "summary_exit": entry["exit_code"],
                "detail_exit": detail["exit_code"],
                "error_count": len(errors),
            }
        )
    return {
        "counts": dict(sorted(Counter(row["status"] for row in rows).items())),
        "different_run_ids": sum(not row["same_run_id"] for row in rows),
        "models": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="include the model-level classification"
    )
    parser.add_argument(
        "--check", action="store_true", help="check against the published inventory"
    )
    args = parser.parse_args()
    try:
        report = audit()
        if args.check and json.loads(SAVED.read_bytes()) != report:
            raise ValueError(
                f"Inventory differs from {SAVED.name}. Review the rows with --json."
            )
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(
            json.dumps({"error": str(error)}) if args.json else str(error),
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for row in report["models"]:
            note = "" if row["same_run_id"] else " (different run IDs)"
            print(f"{row['model']:<36} {row['status']}{note}")
        print(
            f"{len(report['models'])} models. {report['different_run_ids']} run ID mismatches."
        )
        if args.check:
            print(
                f"Classification matches {SAVED.name}. Historical errors remain in the records."
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
