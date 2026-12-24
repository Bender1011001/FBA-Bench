"""Describe recorded episodes. A trend alone cannot establish learning or model identity."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

OPTIONAL = (
    "market_share",
    "inventory_turnover_rate",
    "stock_out_rate",
    "customer_satisfaction",
    "on_time_delivery_rate",
    "composite_score",
    "bonus_score",
)


def _find_latest_results(base_root: Path = Path("results/gpt5_learning_full")) -> Path:
    paths = [
        p for p in base_root.glob("*/metrics.csv") if not p.parent.name.startswith(".")
    ]
    if not paths:
        raise ValueError(
            "No metrics.csv found. Specify --results-dir with a recorded run"
        )
    return max(paths, key=lambda p: p.stat().st_mtime_ns).parent


def _numeric(raw: str, name: str, episode: int) -> float:
    try:
        value = float(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Episode {episode} needs a numeric {name}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Episode {episode} needs a finite {name}")
    return value


def _rows(folder: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    ids: set[int] = set()
    with (folder / "metrics.csv").open(newline="", encoding="utf-8-sig") as data:
        reader = csv.DictReader(data, strict=True)
        header = reader.fieldnames or []
        if len(header) != len(set(header)) or not {
            "episode",
            "profit",
            "success",
        }.issubset(header):
            raise ValueError(
                "metrics.csv needs unique columns including episode, profit and success"
            )
        for raw in reader:
            if None in raw or None in raw.values():
                raise ValueError(
                    f"Check column count at line {reader.line_num} of metrics.csv"
                )
            record: dict[str, Any] = dict(raw)
            try:
                ep = int(raw["episode"])
            except ValueError as exc:
                raise ValueError(
                    f"Invalid episode ID on line {reader.line_num}"
                ) from exc
            if ep < 1 or ep in ids:
                raise ValueError(f"Duplicate or invalid episode {ep}")
            ids.add(ep)
            record["episode"] = ep
            if raw["success"] not in ("0", "1"):
                raise ValueError(f"Episode {ep} needs a success value of 0 or 1")
            record["success"] = int(raw["success"])
            record["profit"] = _numeric(raw["profit"], "profit", ep)
            for field in OPTIONAL:
                if field in raw:
                    record[field] = (
                        _numeric(raw[field], field, ep) if raw[field].strip() else None
                    )
            if raw.get("simulation_duration", "").strip():
                ticks = int(raw["simulation_duration"])
                if ticks <= 0:
                    raise ValueError(
                        f"Episode {ep} needs a positive simulation_duration"
                    )
                record["simulation_duration"] = ticks
            result.append(record)
    if not result:
        raise ValueError("metrics.csv contains no episode observations")
    return sorted(result, key=lambda row: row["episode"])


def _trend(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    observations = [(r["episode"], r[field]) for r in rows if r.get(field) is not None]
    slope = None
    if len(observations) >= 2:
        xs, ys = zip(*observations)
        center = statistics.mean(xs)
        average = statistics.mean(ys)
        slope = math.fsum(
            (x - center) * (y - average) for x, y in observations
        ) / math.fsum((x - center) ** 2 for x in xs)
    return {
        "slope": slope,
        "end": rows[-1].get(field),
        "observations": len(observations),
    }


def analyze(results_dir: Path) -> dict[str, Any]:
    rows = _rows(results_dir)
    episodes = [r["episode"] for r in rows]
    summary_path = results_dir / "summary.json"
    if summary_path.is_file():
        meta = json.loads(summary_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("summary.json must be a mapping")
        count = meta.get("episodes_run")
        if type(count) is not int or count != len(rows):
            raise ValueError("summary.json episodes_run does not match metrics.csv")
        if "episode_ids" in meta and meta["episode_ids"] != episodes:
            raise ValueError("summary.json episode_ids do not match metrics.csv")
        if "profit_series" in meta and meta["profit_series"] != [
            r["profit"] for r in rows
        ]:
            raise ValueError("summary.json profit_series does not match metrics.csv")
    series = [r["profit"] for r in rows]
    delta = series[-1] - series[0]
    changes = len(series) - 1
    report = {
        "results_dir": str(results_dir),
        "episodes": len(rows),
        "episode_ids": episodes,
        "success_rate": statistics.mean(r["success"] for r in rows),
        "profit": {
            **_trend(rows, "profit"),
            "start": series[0],
            "delta": delta,
            "pct_change": delta * 100 / series[0] if series[0] > 0 else None,
            "mean": statistics.mean(series),
            "median": statistics.median(series),
            "monotonicity": (
                sum(b >= a for a, b in zip(series, series[1:])) / changes
                if changes
                else None
            ),
            "best_episode": episodes[series.index(max(series))],
            "worst_episode": episodes[series.index(min(series))],
            "series": series,
        },
        "market_share": _trend(rows, "market_share"),
        "customer_satisfaction": _trend(rows, "customer_satisfaction"),
        "summary_present": summary_path.is_file(),
        "interpretation": "Descriptive statistics on supplied episodes. The data alone cannot establish learning.",
    }
    rendered = json.dumps(report, indent=2, allow_nan=False)
    with (results_dir / "metrics_enhanced.csv").open(
        "w", newline="", encoding="utf-8"
    ) as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (results_dir / "analysis_report.json").write_text(rendered + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results-dir",
        type=Path,
        help="Folder with metrics.csv. Defaults to the latest recorded run",
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON summary")
    args = parser.parse_args()
    try:
        folder = args.results_dir or _find_latest_results()
        report = analyze(folder)
        if args.json:
            print(json.dumps(report, allow_nan=False))
        else:
            print(
                f"{report['episodes']} observations. Success rate {report['success_rate']:.1%}. Profit change {report['profit']['delta']:+.2f}."
            )
            print(report["interpretation"])
            print(folder / "analysis_report.json")
    except (OSError, ValueError, OverflowError, csv.Error) as exc:
        print(
            (
                json.dumps({"error": str(exc)})
                if args.json
                else f"Cannot summarize episodes. {exc}"
            ),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
