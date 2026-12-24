"""Trace two prices through three orders and a minimum-volume check, offline."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

# (maximum unit price, number of units)
ORDERS = ((8, 2), (5, 3), (10, 1))
UNIT_COST = 4
MINIMUM_UNITS = 3
Row = dict[str, Any]


class Orders:
    name = "orders"
    duration_ticks = len(ORDERS)

    def initialize(self, parameters: Row) -> None:
        self.filled = 0
        self.margin = 0
        self.trace: list[Row] = []

    def update_tick(self, tick: int, state: Row) -> None:
        maximum, requested = ORDERS[tick - 1]
        price = state["actions"]["seller"]["price"]
        units = requested if price <= maximum else 0
        self.filled += units
        self.margin += units * (price - UNIT_COST)
        self.trace.append({"tick": tick, "price": price, "filled": units})

    def evaluate_agent_performance(self, agent_id: str) -> Row:
        return {"score": self.margin, "units": self.filled}


class FixedPrice:
    agent_id = "seller"

    def __init__(self, price: int):
        self.price = price

    def process_stimulus(self, stimulus: Row) -> Row:
        return {"price": self.price}


class Volume:
    name = "volume"

    def calculate(self, context: Row) -> int:
        return context["agent_results"]["seller"]["metrics"]["units"]


class MinimumVolume:
    name = "minimum_volume"

    def validate(self, context: Row) -> bool:
        return context["metrics"]["volume"]["value"] >= MINIMUM_UNITS


async def probe(price: int) -> Row:
    from benchmarking.core.classic import BenchmarkEngine

    engine = BenchmarkEngine()
    orders = Orders()
    engine.register_scenario(orders)
    engine.register_agent(FixedPrice(price))
    engine.register_metric(Volume())
    engine.register_validator(MinimumVolume())
    report = await engine.run_benchmark(scenario_name="orders")
    data = report.results
    return {
        "price": price,
        "ticks": data["run"]["total_ticks"],
        "decisions": data["run"]["agent_results"]["seller"]["actions"],
        "fills": [point["filled"] for point in orders.trace],
        "margin": data["run"]["score"],
        "units": data["volume"]["value"],
        "accepted": data["validation_results"][0]["result"],
        "status": report.status.value,
        "overall_score": report.overall_score,
    }


async def run() -> list[Row]:
    return [await probe(price) for price in (7, 9)]


def check(rows: list[Row]) -> bool:
    # Independent hand calculation. A rejection must preserve the raw margin.
    return rows == [
        {
            "price": 7,
            "ticks": 3,
            "decisions": 3,
            "fills": [2, 0, 1],
            "margin": 9,
            "units": 3,
            "accepted": True,
            "status": "completed",
            "overall_score": 9,
        },
        {
            "price": 9,
            "ticks": 3,
            "decisions": 3,
            "fills": [0, 0, 1],
            "margin": 5,
            "units": 1,
            "accepted": False,
            "status": "failed",
            "overall_score": None,
        },
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if the trace differs from the hand calculation.",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print both measured traces as JSON."
    )
    args = parser.parse_args()
    try:
        rows = asyncio.run(run())
    except ImportError as exc:
        print(
            f"Could not import {exc.name}. Run 'poetry install' and use 'poetry run python scripts/benchmark_probe.py'.",
            file=sys.stderr,
        )
        return 2
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        print(
            f"Incomplete trace ({exc}). Run 'poetry run python -m pytest tests/unit/test_observed_benchmark.py'.",
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps(rows, allow_nan=False))
    else:
        print("price   filled   margin   volume check   eligible score")
        for row in rows:
            eligible = row["overall_score"]
            print(
                f'{row["price"]:5}   {row["units"]:6g}   {row["margin"]:6g}   {"pass" if row["accepted"] else "fail":12}   {eligible if eligible is not None else "withheld"}'
            )
    if args.check and not check(rows):
        print(
            "Unexpected trace. Compare --json with docs/benchmarking_system.md.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
