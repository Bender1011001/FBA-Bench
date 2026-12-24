"""Repeat two Studio policies against the same customers on 32 fixed seeds."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

if __package__:
    from .studio_model import SITE, configuration, simulate
else:
    from studio_model import SITE, configuration, simulate

SEEDS = range(1_000, 1_032)
FORMAT = "fba-studio-pairs/1"
PUBLISHED = SITE / "pairs.json"
EXAMPLES = (
    ({}, {"policy": "match"}),
    ({"adjustment": 5}, {}),
)

Record = dict[str, Any]


def policy(raw: Record) -> Record:
    """Replace the individual run seed with the study's entire seed range."""
    cfg = configuration(raw)
    del cfg["seed"]
    return cfg


def endpoint(run: Record) -> Record:
    end = run["days"][-1]
    return {
        "id": run["id"],
        **{
            key: end[key]
            for key in (
                "cash",
                "revenue",
                "spent",
                "filled",
                "stockouts",
                "price",
                "units",
                "stock",
            )
        },
    }


def repeat(left: Record, right: Record) -> Record:
    a, b = policy(left), policy(right)
    if a["market"] != "fixed" or b["market"] != "fixed":
        raise ValueError("Use fixed customer budgets on both sides.")
    for field in ("days", "scenario", "cash"):
        if a[field] != b[field]:
            raise ValueError(f"Use the same {field} on both sides.")
    if a == b:
        raise ValueError("Change the policy, price adjustment or stock target.")
    pairs = []
    for seed in SEEDS:
        x = simulate({**a, "seed": seed})
        y = simulate({**b, "seed": seed})
        offers = x["days"][-1]["offers"]
        if x["offers_id"] != y["offers_id"] or offers != y["days"][-1]["offers"]:
            raise ValueError(f"Offers differ on seed {seed}. Check market settings.")
        pairs.append(
            {
                "seed": seed,
                "offers_id": x["offers_id"],
                "offers": offers,
                "a": endpoint(x),
                "b": endpoint(y),
            }
        )
    return {"format": FORMAT, "a": a, "b": b, "pairs": pairs}


def published() -> list[Record]:
    return [repeat(a, b) for a, b in EXAMPLES]


def encoded(records: list[Record]) -> bytes:
    return (json.dumps(records, sort_keys=True, separators=(",", ":")) + "\n").encode()


def summary(study: Record) -> Record:
    pairs = study["pairs"]
    changes = {
        column: [r["a"][column] - r["b"][column] for r in pairs]
        for column in ("cash", "stock", "filled")
    }
    cash = changes["cash"]
    return {
        "seeds": len(cash),
        "offers_per_policy": sum(r["offers"] for r in pairs),
        "mean_cash_delta_cents": sum(cash) / len(cash),
        "mean_units_remaining_delta": sum(changes["stock"]) / len(cash),
        "mean_orders_filled_delta": sum(changes["filled"]) / len(cash),
        "higher": sum(d > 0 for d in cash),
        "tied": cash.count(0),
        "lower": sum(d < 0 for d in cash),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--check", action="store_true", help="Verify both published studies"
    )
    action.add_argument(
        "--write", action="store_true", help="Regenerate both published studies"
    )
    action.add_argument(
        "--settings",
        nargs=2,
        type=Path,
        metavar=("A", "B"),
        help="Two exported Studio settings files",
    )
    action.add_argument(
        "--verify",
        type=Path,
        metavar="FILE",
        help="Reproduce a Studio comparison JSON export",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print all per-seed records"
    )
    args = parser.parse_args()
    try:
        if args.settings:
            left, right = [
                json.loads(file.read_text(encoding="utf-8-sig"))
                for file in args.settings
            ]
            records = [repeat(left, right)]
        elif args.verify:
            saved = json.loads(args.verify.read_text(encoding="utf-8-sig"))
            if not isinstance(saved, dict) or saved.get("format") != FORMAT:
                raise ValueError("Supply a paired study exported from the Compare tab.")
            trial = repeat(saved["a"], saved["b"])
            if encoded([saved]) != encoded([trial]):
                raise ValueError(
                    f"Study differs from the T2 rerun. Review {args.verify}."
                )
            records = [trial]
        else:
            records = published()
            if args.check and PUBLISHED.read_text(encoding="utf-8").encode() != encoded(
                records
            ):
                raise ValueError(
                    "Saved pairs differ. Review the market and rerun with --write to update."
                )
            if args.write:
                PUBLISHED.write_bytes(encoded(records))
        if args.json:
            print(encoded(records).decode(), end="")
        else:
            for i, record in enumerate(records, 1):
                values = summary(record)
                print(
                    f"Study {i} · seeds {SEEDS.start}–{SEEDS.stop - 1} · {values['offers_per_policy']:,} offers per policy"
                )
                cents = Decimal(str(values["mean_cash_delta_cents"])).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
                sign = "-" if cents < 0 else "+" if cents > 0 else ""
                units = Decimal(str(values["mean_units_remaining_delta"])).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                orders = Decimal(str(values["mean_orders_filled_delta"])).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                print(
                    f"Mean cash difference (A minus B) {sign}${abs(cents) / 100:,.2f}"
                )
                print(
                    f"A higher {values['higher']} · tied {values['tied']} · lower {values['lower']}"
                )
                print(
                    f"Mean units left difference {units:+.2f} · filled orders {orders:+.2f}"
                )
            if args.check or args.verify:
                print("All per-seed records matched.")
            elif args.write:
                print(f"Wrote {PUBLISHED}")
            else:
                print("Use --json for per-seed records.")
        return 0
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        message = f"Cannot reproduce study. {exc}"
        print(json.dumps({"error": message}) if args.json else message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
