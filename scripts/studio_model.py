"""Reproducible T2 store runs for the local and hosted Studio.

All displayed money is in integer cents. A restock is an immediate cash outflow.
Seeded demand is drawn by the same engine used by the provider-backed runner.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
from typing import Any

if __package__:
    from .run_t2_agentic_sim import MarketSim
else:
    from run_t2_agentic_sim import MarketSim

SITE = Path(__file__).resolve().parents[1] / "docs" / "studio"
FORMAT = "fba-studio/1"
# sku, name, market reference in dollars, wholesale cost, nominal orders/day
PRODUCTS = (
    ("TM-01", "Travel tumbler", 24, 9, 18),
    ("NB-02", "Field notebook", 12, 4, 26),
    ("DL-03", "Desk lamp", 48, 21, 9),
)
DEFAULTS = dict(
    scenario="surge",
    policy="adaptive",
    market="fixed",
    days=30,
    seed=42,
    cash=10000,
    adjustment=0,
    stock_days=6,
)
CHOICES = {
    "scenario": ("steady", "surge", "supply"),
    "policy": ("adaptive", "match", "discount"),
    "market": ("fixed", "seller"),
}
LIMITS = {
    "days": (7, 90),
    "seed": (0, 2147483647),
    "cash": (100, 1000000),
    "adjustment": (-15, 15),
    "stock_days": (0, 14),
}


def configuration(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Use a JSON object for run settings.")
    for key in raw:
        if key not in DEFAULTS:
            raise ValueError(f"Unknown setting {key!r}. See the Studio run settings.")
    cfg = {**DEFAULTS, **raw}
    for field, choices in CHOICES.items():
        if cfg[field] not in choices:
            raise ValueError(f"Choose {field} from {', '.join(choices)}.")
    for field, (low, high) in LIMITS.items():
        value = cfg[field]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Set {field} to a whole number from {low} to {high}.")
    return cfg


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """Create independent engine inputs for each simulation."""
    event = "supply_shock" if cfg["scenario"] == "supply" else "demand_spike"
    products = []
    for sku, name, reference, cost, daily in PRODUCTS:
        product = dict(
            sku=sku,
            name=name,
            price=reference,
            cost=cost,
            daily_demand=daily,
            stock=3 * daily,
        )
        if cfg["market"] == "fixed":
            product["market_reference_price"] = reference
        products.append(product)
    return {
        "simulation": {"starting_capital": cfg["cash"]},
        "benchmark": {"recession_demand_multiplier": 1.0},
        "products": products,
        "market": {
            "event_probability": 1.0,
            "event_types": [
                dict(
                    type=event,
                    duration_min=4,
                    duration_max=4,
                    severity=0.8,
                    effect_multiplier=2.5,
                )
            ],
            "competitors_per_product": 2,
        },
    }


def _cents(value: Any) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _plan(sim: MarketSim, cfg: dict[str, Any]) -> dict[str, Any]:
    """Set prices and requested stock using opening inventory only."""
    prices = {}
    restock = {}
    for sku, _, reference, _, daily in PRODUCTS:
        on_hand = sim.state.products[sku].stock
        target = cfg["stock_days"] * daily
        if target and on_hand <= min(2 * daily, target // 2):
            restock[sku] = target - on_hand
        pct = cfg["adjustment"]
        if cfg["policy"] == "discount":
            pct -= 5
        elif cfg["policy"] == "adaptive":
            if on_hand < daily:
                pct += 4
            elif on_hand >= 4 * daily:
                pct -= 4
        prices[sku] = Decimal(reference * (100 + pct)) / 100
    return {"price_changes": prices, "restock": restock}


def _encode(data: Any) -> bytes:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _require(ok: bool, day: int, detail: str) -> None:
    if not ok:
        raise RuntimeError(
            f"Studio day {day} disagrees with T2 ({detail}). Check the runner."
        )


def simulate(raw: dict[str, Any]) -> dict[str, Any]:
    """Run a bounded, deterministic experiment without credentials or I/O."""
    cfg = configuration(raw)
    sim = MarketSim(settings=settings(cfg), seed=cfg["seed"], days=cfg["days"])
    days = []
    demand = hashlib.sha256()
    totals = dict(revenue=0, spent=0, offers=0, filled=0, price=0, stockouts=0, units=0)
    for day in range(1, cfg["days"] + 1):
        sim.state.day = day
        opening = {sku: item.stock for sku, item in sim.state.products.items()}
        decisions = _plan(sim, cfg)
        sim._update_competitors_daily()
        orders = sim.generate_orders()
        # T2 draws today's budgets before making a price change or triggering a shock.
        demand.update(_encode(orders))
        event = None
        if cfg["scenario"] != "steady" and day % 10 == 6:
            event = sim.maybe_event()
        decisions["accept_orders"] = [o["order_id"] for o in orders]
        outcomes: dict[str, str] = {}
        result = sim.apply_decisions(decisions, orders, outcomes=outcomes)
        _require(len(outcomes) == len(orders), day, "order trace")
        products = []
        for sku, item in sim.state.products.items():
            offers = [o for o in orders if o["sku"] == sku]
            codes = [outcomes[o["order_id"]] for o in offers]
            filled = codes.count("filled")
            rejected = codes.count("price")
            stockouts = codes.count("stock")
            units = sum(
                o["quantity"] for o in offers if outcomes[o["order_id"]] == "filled"
            )
            inbound = item.stock + units - opening[sku]
            requested = decisions["restock"].get(sku, 0)
            _require(inbound in (0, requested), day, f"{sku} restock")
            _require(
                filled + rejected + stockouts == len(offers), day, f"{sku} outcomes"
            )
            unit_cost = _cents(item.cost * Decimal(str(item.restock_cost_mult)))
            row = {
                "sku": sku,
                "ask": _cents(item.price),
                "cost": unit_cost,
                "opening": opening[sku],
                "requested": requested,
                "received": inbound,
                "stock": item.stock,
                "units": units,
                "offers": len(offers),
                "filled": filled,
                "price": rejected,
                "stockouts": stockouts,
                "revenue": _cents(item.price) * units,
                "spent": unit_cost * inbound,
            }
            products.append(row)
            for key in totals:
                totals[key] += row[key]
        for field, key in (
            ("revenue", "revenue"),
            ("spent", "costs"),
            ("filled", "fulfilled"),
            ("stockouts", "stockouts"),
        ):
            value = (
                result[key]
                if key in ("fulfilled", "stockouts")
                else _cents(result[key])
            )
            _require(sum(p[field] for p in products) == value, day, field)
        cash = _cents(sim.state.capital)
        _require(
            cash == cfg["cash"] * 100 + totals["revenue"] - totals["spent"], day, "cash"
        )
        days.append(
            {
                "day": day,
                "cash": cash,
                **totals,
                "stock": sum(p["stock"] for p in products),
                "event": event["sku"] if event else None,
                "products": products,
            }
        )
        sim.tick_events()
    return {
        "format": FORMAT,
        "config": cfg,
        "currency": "USD cents",
        "days": days,
        "id": hashlib.sha256(_encode([FORMAT, cfg, days])).hexdigest()[:12],
        "offers_id": demand.hexdigest(),
    }


def library() -> dict[str, Any]:
    """Small offline replays and the published record inventory for static hosting."""
    archive = SITE.parents[1] / "experiments/t2_inventory.json"
    snapshot = json.loads(archive.read_text(encoding="utf-8"))
    return {
        "format": FORMAT,
        "defaults": DEFAULTS,
        "limits": {key: list(bounds) for key, bounds in LIMITS.items()},
        "catalog": [
            dict(
                sku=sku, name=name, reference=price * 100, cost=cost * 100, demand=daily
            )
            for sku, name, price, cost, daily in PRODUCTS
        ],
        "records": [
            {k: row[k] for k in ("model", "status", "same_run_id", "error_count")}
            for row in snapshot["models"]
        ],
        "runs": [
            simulate({"scenario": scenario, "policy": policy})
            for scenario in ("surge", "steady", "supply")
            for policy in CHOICES["policy"]
        ],
    }


def samples() -> bytes:
    return _encode(library()) + b"\n"
