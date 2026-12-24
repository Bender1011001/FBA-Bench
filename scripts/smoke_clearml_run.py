"""Replay a scenario schedule offline. Use --track to record a ClearML task."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import yaml

from scenarios.scenario_engine import ScenarioEngine

ROOT = Path(__file__).resolve().parents[1]
FIELDS = (
    "CLEARML_API_SERVER",
    "CLEARML_WEB_SERVER",
    "CLEARML_FILES_SERVER",
    "CLEARML_API_ACCESS_KEY",
    "CLEARML_API_SECRET_KEY",
    "CLEARML_CONFIG_FILE",
    "CLEARML_ACCESS_KEY",
    "CLEARML_SECRET_KEY",
)


def track(args: argparse.Namespace, summary: dict[str, Any]) -> None:
    """Import the optional SDK only for explicit tracking or queue requests."""
    try:
        task_type = import_module("clearml").Task
    except ImportError as exc:
        raise RuntimeError(
            "Install and configure clearml, or omit --track and --enqueue"
        ) from exc
    task = task_type.init(
        project_name=args.project,
        task_name=args.task_name or summary["scenario"],
        auto_connect_arg_parser=False,
        auto_connect_frameworks=False,
        auto_resource_monitoring=False,
    )
    try:
        if args.enqueue:
            task.execute_remotely(queue_name=args.queue)
        task.connect(
            {
                k: summary[k]
                for k in ("scenario", "ticks", "events", "outside_horizon", "mode")
            },
            name="Schedule",
        )
    finally:
        task.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario",
        type=Path,
        default=ROOT / "configs/clearml_smoketest.yaml",
        help="YAML scenario to check",
    )
    parser.add_argument(
        "--project",
        default="FBA-Bench",
        help="ClearML project, used with --track or --enqueue",
    )
    parser.add_argument(
        "--task-name", help="ClearML task name, defaults to the scenario name"
    )
    parser.add_argument(
        "--print-env",
        action="store_true",
        help="Report which ClearML settings are present, without values",
    )
    parser.add_argument(
        "--track",
        action="store_true",
        help="Create a ClearML task using the configured SDK",
    )
    parser.add_argument(
        "--enqueue",
        action="store_true",
        help="Create a ClearML task and submit it to a configured agent",
    )
    parser.add_argument("--queue", default="default", help="Agent queue for --enqueue")
    parser.add_argument("--json", action="store_true", help="Write a JSON summary")
    args = parser.parse_args()
    try:
        result = asyncio.run(ScenarioEngine().run_simulation(str(args.scenario), {}))
        summary = {
            "scenario": result["scenario_name"],
            "mode": result["mode"],
            "ticks": result["simulation_duration"],
            "events": len(result["events"]),
            "outside_horizon": len(result["outside_horizon"]),
            "success_status": result["success_status"],
            "warnings": result["warnings"],
            "tracking": bool(args.track or args.enqueue),
        }
        if summary["tracking"]:
            if args.enqueue and not args.queue.strip():
                raise ValueError("Provide a nonempty --queue with --enqueue")
            track(args, summary)
        if args.print_env:
            summary["configured"] = {key: bool(os.environ.get(key)) for key in FIELDS}
    except (ValueError, OSError, RuntimeError, yaml.YAMLError) as exc:
        print(
            (
                json.dumps({"error": str(exc)})
                if args.json
                else f"Check the schedule or tracker. {exc}"
            ),
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps(summary))
    else:
        print(
            f"{summary['scenario']} passed schedule replay over {summary['ticks']} ticks with {summary['events']} events. No business outcome was scored."
        )
        for note in summary["warnings"]:
            print(note)
        if args.print_env:
            print(json.dumps(summary["configured"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
