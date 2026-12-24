"""Replay four small scenarios against isolated, in-memory services."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import Any

from benchmarking.core.classic import BenchmarkEngine

Row = dict[str, Any]


class Policy:
    agent_id = "baseline"

    def decide(self, obs: Row) -> Row:
        if "forecast_horizon_ticks" in obs:
            last = obs["historical_sales"][-1]["sales"]
            return {"forecast": [last + 3] * obs["forecast_horizon_ticks"]}
        if "current_campaign_state" in obs:
            return {"budget": 10, "duration_days": 2}
        if "current_inventory" in obs:
            return {"order_quantity": 17 if obs["tick"] == 1 else 0}
        return {"new_price": 24}


def plan() -> Row:
    options = {
        "market": "local",
        "product_asin": "demo",
        "initial_product_price": 25,
        "demand_per_tick": 10,
        "seed": 7,
    }
    return {
        "name": "Market receipts",
        "benchmark_id": "receipts",
        "agents": [{"id": "baseline"}],
        "metrics": [],
        "execution": {"timeout_seconds": 30},
        "scenarios": [
            {
                "type": "price_optimization",
                "duration_ticks": 3,
                "parameters": {**options, "initial_inventory": 14},
            },
            {
                "type": "marketing_campaign",
                "duration_ticks": 3,
                "parameters": {**options, "initial_inventory": 20},
            },
            {
                "type": "supply_chain_disruption",
                "duration_ticks": 9,
                "parameters": {
                    **options,
                    "initial_inventory": 0,
                    "disruption_magnitude": 0,
                },
            },
            {
                "type": "demand_forecasting",
                "duration_ticks": 1,
                "parameters": {
                    "forecast_horizon_ticks": 4,
                    "demand_variability": 0,
                    "seed": 7,
                },
            },
        ],
    }


async def run() -> dict[str, Row]:
    engine = BenchmarkEngine()
    engine.register_agent(Policy())
    report = await engine.run_benchmark(plan())
    if not report.success:
        raise RuntimeError(" / ".join(report.errors))
    return {
        row["scenario_id"]: {
            "metrics": row["metrics"],
            "observations": row["observations"],
        }
        for row in report.results["scenario_results"]
    }


def measures(rows: dict[str, Row]) -> dict[str, tuple[float, float]]:
    pricing = rows["price_optimization"]["metrics"]
    ads = rows["marketing_campaign"]["metrics"]
    supply = rows["supply_chain_disruption"]["metrics"]
    forecast = rows["demand_forecasting"]["metrics"]
    # Each target follows directly from the configured inventory, price or policy.
    return {
        "Units sold at $24": (pricing["total_units_sold"], 14),
        "Sales value in cents": (pricing["total_revenue_cents"], 14 * 2400),
        "Campaign spend in cents": (ads["ad_spend_cents"], 1000),
        "Campaign product sales in cents": (ads["revenue_cents"], 20 * 2500),
        "Units delivered": (supply["total_units_delivered"], 17),
        "Units sold after delivery": (supply["total_units_sold"], 17),
        "Units of unfilled demand": (supply["total_unmet_demand"], 9 * 10 - 17),
        "Mean absolute forecast error": (forecast["mean_absolute_error"], 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print all metrics and per-tick observations.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Require agreement with all eight hand calculations.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Include informational service logs on stderr.",
    )
    args = parser.parse_args()
    previous = logging.root.manager.disable
    if not args.verbose:
        logging.disable(max(previous, logging.INFO))
    try:
        rows = asyncio.run(run())
        values = measures(rows)
    except (KeyError, RuntimeError, ValueError) as exc:
        print(
            f"Market replay failed ({exc}). Run poetry run python -m pytest tests/unit/test_market_receipts.py.",
            file=sys.stderr,
        )
        return 1
    finally:
        logging.disable(previous)
    if args.json:
        print(json.dumps(rows, sort_keys=True, allow_nan=False))
    else:
        for name, (value, _) in values.items():
            print(f"{name:34} {value:g}")
    if args.check:
        failures = [
            f"{key} expected {expected}, got {value}"
            for key, (value, expected) in values.items()
            if value != expected
        ]
        if failures:
            print(
                "Review the --json receipts. " + " / ".join(failures), file=sys.stderr
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
