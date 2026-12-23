"""Test whether T2 customer offers move with the seller's starting price.

Run with Python 3.10+ and no third-party packages. No agents or services are used.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .run_t2_agentic_sim import MarketSim
else:
    from run_t2_agentic_sim import MarketSim

REFERENCE = Path(__file__).resolve().parents[1] / "experiments" / "t2_price_anchor.json"
DAYS = 30
SEEDS = 32
UNITS = 100_000


def market(
    seed: int, price: float, *, reference_price: float | None = None
) -> MarketSim:
    product = {
        "sku": "sample",
        "name": "Sample",
        "cost": 2,
        "price": price,
        "stock": UNITS,
        "daily_demand": 40,
    }
    if reference_price is not None:
        product["market_reference_price"] = reference_price
    return MarketSim(
        settings={
            "benchmark": {"recession_demand_multiplier": 1.0},
            "market": {"event_probability": 0.0, "competitors_per_product": 2},
            "products": [product],
        },
        seed=seed,
        days=DAYS,
    )


def draw(sim: MarketSim, day: int) -> list[dict[str, Any]]:
    sim.state.day = day
    sim._update_competitors_daily()
    orders = sim.generate_orders()
    sim.maybe_event()
    return orders


def fill(sim: MarketSim, orders: list[dict[str, Any]]) -> int:
    """Request every order. The runner checks the customer's price limit and stock."""
    result = sim.apply_decisions(
        {"accept_orders": [o["order_id"] for o in orders]}, orders
    )
    sim.tick_events()
    if result["stockouts"] or result["costs"]:
        raise ValueError("Supply or replenishment affected the control")
    return int(result["fulfilled"])


def trial(seed: int) -> dict[str, int]:
    base, doubled, replay = market(seed, 10), market(seed, 20), market(seed, 20)
    row = {"seed": seed, "offers": 0, "base": 0, "doubled": 0, "replay": 0}
    for day in range(1, DAYS + 1):
        low, high = draw(base, day), draw(doubled, day)
        # Use the same day and seller price as the doubled arm. Replace only its offers.
        draw(replay, day)
        if replay.state.competitors != doubled.state.competitors:
            raise ValueError(f"Unmatched competitors on seed {seed}, day {day}")
        for a, b in zip(low, high, strict=True):
            if any(a[key] != b[key] for key in ("order_id", "sku", "quantity")):
                raise ValueError(f"Unmatched orders on seed {seed}, day {day}")
        row["offers"] += len(low)
        row["base"] += fill(base, low)
        row["doubled"] += fill(doubled, high)
        row["replay"] += fill(replay, low)
    return row


def experiment() -> dict[str, Any]:
    rows = [trial(seed) for seed in range(SEEDS)]
    totals = {
        key: sum(r[key] for r in rows)
        for key in ("offers", "base", "doubled", "replay")
    }
    return {
        "runner": "scripts/run_t2_agentic_sim.py:MarketSim",
        "design": {"seeds": SEEDS, "days_per_seed": DAYS, "initial_stock": UNITS},
        "arms": {
            "base": {"seller_price": 10, "offer_anchor": 10},
            "doubled": {"seller_price": 20, "offer_anchor": 20},
            "replay": {"seller_price": 20, "offer_anchor": 10},
        },
        "totals": totals,
        "per_seed": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="include the per-seed counts"
    )
    parser.add_argument(
        "--check", action="store_true", help="compare with the saved experiment"
    )
    args = parser.parse_args()
    try:
        result = experiment()
        if args.check and result != json.loads(REFERENCE.read_bytes()):
            raise ValueError(
                f"Counts differ from {REFERENCE.name}. Compare --json by seed."
            )
    except (OSError, ValueError, KeyError) as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json else str(exc), file=sys.stderr
        )
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        totals = result["totals"]
        print(
            f"{SEEDS} paired seeds x {DAYS} days. {totals['offers']:,} offers per arm."
        )
        for label, arm in result["arms"].items():
            count = totals[label]
            print(
                f"{label:7}  price {arm['seller_price']:2}  offers based on {arm['offer_anchor']:2}"
                f"  filled {count:6,} ({count / totals['offers']:.2%})"
            )
        if args.check:
            print(f"All {SEEDS} rows match {REFERENCE.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
