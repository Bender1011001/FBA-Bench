"""Compare seller-relative and fixed customer budgets across prices, entirely offline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .price_anchor_check import DAYS, draw, fill, market
else:
    from price_anchor_check import DAYS, draw, fill, market

PRICES = tuple(c / 100 for c in range(900, 1101, 25)) + (20.0,)
REFERENCE = 10.0
SEEDS = range(32, 64)
RESULTS = Path(__file__).resolve().parents[1] / "experiments" / "t2_price_response.json"
PLOT = RESULTS.with_suffix(".svg")


def trial(seed: int) -> dict[str, Any]:
    """Use paired random draws and reject any change in the fixed market."""
    rows = []
    pairs = []
    for price in PRICES:
        relative = market(seed, price)
        fixed = market(seed, price, reference_price=REFERENCE)
        pairs.append((relative, fixed))
        rows.append({"price": price, "relative": 0, "fixed": 0})

    offers = 0
    for day in range(1, DAYS + 1):
        reference_orders = None
        reference_competitors = None
        for row, (relative, fixed) in zip(rows, pairs, strict=True):
            original = draw(relative, day)
            orders = draw(fixed, day)
            if reference_orders is None:
                reference_orders = orders
                reference_competitors = [c.copy() for c in fixed.state.competitors]
                offers += len(orders)
            if (
                orders != reference_orders
                or fixed.state.competitors != reference_competitors
            ):
                raise ValueError(f"Fixed market drift on seed {seed}, day {day}")
            for a, b in zip(original, orders, strict=True):
                if (a["order_id"], a["sku"], a["quantity"]) != (
                    b["order_id"],
                    b["sku"],
                    b["quantity"],
                ):
                    raise ValueError(f"Unpaired orders on seed {seed}, day {day}")
            if row["price"] == REFERENCE and (
                original != orders
                or relative.state.competitors != fixed.state.competitors
            ):
                raise ValueError(f"Control markets disagree on seed {seed}, day {day}")
            for label, sim, batch in (
                ("relative", relative, original),
                ("fixed", fixed, orders),
            ):
                expected = sum(o["customer_max_price"] >= row["price"] for o in batch)
                fulfilled = fill(sim, batch)
                if fulfilled != expected:
                    raise ValueError(
                        f"Price check disagrees on seed {seed}, day {day}, arm {label}"
                    )
                row[label] += fulfilled
    return {"seed": seed, "offers": offers, "prices": rows}


def experiment() -> dict[str, Any]:
    samples = [trial(seed) for seed in SEEDS]
    totals = []
    for i, price in enumerate(PRICES):
        totals.append(
            {
                "price": price,
                "relative": sum(row["prices"][i]["relative"] for row in samples),
                "fixed": sum(row["prices"][i]["fixed"] for row in samples),
            }
        )
    return {
        "design": {
            "seeds": [SEEDS.start, SEEDS.stop - 1],
            "days_per_seed": DAYS,
            "market_reference_price": REFERENCE,
            "unit": "orders",
        },
        "offers_per_condition": sum(row["offers"] for row in samples),
        "totals": totals,
        "per_seed": samples,
    }


def chart(data: dict[str, Any]) -> str:
    """Show the local price range at uniform spacing, with 20 as a separate check."""
    n = data["offers_per_condition"]
    rows = data["totals"]
    nearby = rows[:-1]
    last = rows[-1]
    ref = data["design"]["market_reference_price"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 464" role="img" aria-labelledby="t d">',
        '<title id="t">How do higher seller prices change the order fill rate?</title>',
        '<desc id="d">Customer budgets tied to seller price keep fills near half. '
        "The fixed market falls as price rises.</desc>",
        '<rect width="960" height="464" rx="16" fill="#101f30"/>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#f3f7fc">',
        '<text x="34" y="45" font-size="25" font-weight="700">What happens when the seller raises the price?</text>',
        f'<text x="34" y="75" font-size="16" fill="#b7c8d9">{n:,} offers per condition across {len(data["per_seed"])} paired seeds. All orders requested.</text>',
    ]
    colors = {"relative": "#f7be65", "fixed": "#54ddcf"}
    labels = {"relative": "Market follows seller", "fixed": f"Market fixed at {ref:g}"}
    for j, key in enumerate(("relative", "fixed")):
        x = 97 + 257 * j
        parts.append(f'<path d="M{x} 116h30" stroke="{colors[key]}" stroke-width="4"/>')
        parts.append(f'<text x="{x+39}" y="121" font-size="16">{labels[key]}</text>')
    for pct in range(0, 101, 25):
        y = 376 - 2.24 * pct
        parts.append(f'<path d="M92 {y:.1f}H642" stroke="#35485c"/>')
        parts.append(
            f'<text x="78" y="{y+5:.1f}" text-anchor="end" font-size="14" fill="#bdccdb">{pct}%</text>'
        )
    for i, row in enumerate(nearby):
        x = 92 + 550 * i / (len(nearby) - 1)
        if i % 2 == 0:
            parts.append(
                f'<text x="{x:.1f}" y="403" font-size="15" text-anchor="middle">{row["price"]:g}</text>'
            )
    parts.append(
        '<text x="367" y="434" text-anchor="middle" font-size="16" fill="#bdccdb">Seller price</text>'
    )
    for key in ("relative", "fixed"):
        points = [
            (92 + 550 * i / (len(nearby) - 1), 376 - 224 * r[key] / n)
            for i, r in enumerate(nearby)
        ]
        coords = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        parts.append(
            f'<polyline points="{coords}" stroke-width="3" stroke="{colors[key]}" fill="none"/>'
        )
        for x, y in points:
            if key == "relative":
                parts.append(
                    f'<rect x="{x-5:.1f}" y="{y-5:.1f}" width="10" height="10" fill="{colors[key]}"/>'
                )
            else:
                parts.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" stroke="{colors[key]}" stroke-width="3" fill="#101f30"/>'
                )
    parts.extend(
        [
            '<rect x="684" y="115" width="242" height="286" rx="12" fill="#1c3047"/>',
            f'<text x="706" y="155" font-size="19" font-weight="600">At a price of {last["price"]:g}</text>',
            '<path d="M706 174h195" stroke="#485d70"/>',
        ]
    )
    for j, key in enumerate(("relative", "fixed")):
        y = 211 + j * 94
        parts.append(f'<text x="706" y="{y}" font-size="16">{labels[key]}</text>')
        parts.append(
            f'<text x="706" y="{y+44}" font-size="34" fill="{colors[key]}" font-weight="bold">{last[key]/n:.2%}</text>'
        )
    parts.append("</g></svg>")
    return "\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check", action="store_true", help="verify every saved row and the chart"
    )
    group.add_argument(
        "--write",
        action="store_true",
        help="replace the generated JSON and SVG in experiments/",
    )
    parser.add_argument(
        "--json", action="store_true", help="include the results of each paired seed"
    )
    args = parser.parse_args()
    try:
        data = experiment()
        svg = chart(data)
        if args.check:
            if data != json.loads(RESULTS.read_bytes()):
                raise ValueError(
                    f"Counts differ from {RESULTS.name}. Compare --json by seed."
                )
            if svg != PLOT.read_text(encoding="utf-8"):
                raise ValueError(
                    f"{PLOT.name} is stale. Review the differences before using --write."
                )
        if args.write:
            RESULTS.write_text(
                json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
            PLOT.write_text(svg, encoding="utf-8", newline="\n")
    except (OSError, ValueError, KeyError) as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json else str(exc), file=sys.stderr
        )
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        n = data["offers_per_condition"]
        print(f"{n:,} offers per condition, {len(SEEDS)} paired seeds, {DAYS} days.")
        print("Seller   Following      Fixed")
        for row in data["totals"]:
            print(
                f"{row['price']:6.2f}   {row['relative']/n:9.2%}  {row['fixed']/n:9.2%}"
            )
        if args.check:
            print("All saved rows and the figure match.")
        if args.write:
            print(f"Wrote experiments/{RESULTS.name} and experiments/{PLOT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
