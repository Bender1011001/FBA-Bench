"""Render the public T2 experiment from the checked numerical records."""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path
from typing import Any

LABELS = {
    "no_recorded_errors": "No recorded errors",
    "recorded_errors": "Parsing error",
    "missing_output": "Missing output",
}
COLS = ("relative", "fixed")
START_PRICE = 10.5


def _verify(data: dict[str, Any], archive: dict[str, Any]) -> None:
    """Stop the build if the inputs no longer support the accompanying prose."""
    design = data["design"]
    trials = data["per_seed"]
    totals = data["totals"]
    prices = [9 + i / 4 for i in range(9)] + [20]
    failure = "Recheck the study text and data using scripts/price_response.py --check"
    if (
        [row["price"] for row in totals] != prices
        or design["unit"] != "orders"
        or design["market_reference_price"] != 10
        or [row["seed"] for row in trials]
        != list(range(design["seeds"][0], design["seeds"][1] + 1))
        or sum(row["offers"] for row in trials) != data["offers_per_condition"]
        or not trials
        or data["offers_per_condition"] <= 0
    ):
        raise ValueError(failure)
    for trial in trials:
        if [row["price"] for row in trial["prices"]] != prices:
            raise ValueError(failure)
        for row in trial["prices"]:
            if any(not 0 <= row[key] <= trial["offers"] for key in COLS):
                raise ValueError(failure)
        control = trial["prices"][4]
        if control["relative"] != control["fixed"]:
            raise ValueError(failure)
    for i, row in enumerate(totals):
        if any(row[key] != sum(t["prices"][i][key] for t in trials) for key in COLS):
            raise ValueError(f"Per-seed totals disagree at {row['price']}. {failure}")
    if totals[0]["fixed"] != data["offers_per_condition"] or totals[-1]["fixed"] != 0:
        raise ValueError(failure)
    models = archive["models"]
    if (
        len(models) != 6
        or len({m["model"] for m in models}) != 6
        or archive["different_run_ids"] != 2
        or any(sum(m["status"] == key for m in models) != 2 for key in LABELS)
        or any(m["same_run_id"] != (m["status"] != "missing_output") for m in models)
    ):
        raise ValueError(
            "Recheck the archive text using scripts/audit_t2_records.py --check"
        )


def _chart(totals: list[dict[str, Any]], offers: int) -> str:
    """Use a linear dollar scale. The $20 stress case stays in the table."""
    points = totals[:-1]

    def x(price: float) -> float:
        return 64 + (price - 9) * 230

    def y(rate: float) -> float:
        return 20 + (1 - rate) * 220

    parts = [
        '<svg viewBox="0 0 552 282" role="img" aria-labelledby="chart-name chart-note">',
        '<title id="chart-name">Share of orders filled from $9 to $11</title>',
        '<desc id="chart-note">The original rule stays near half. The fixed market drops from all orders filled to near zero. All counts are in the table below.</desc>',
    ]
    for rate in (1, 0.75, 0.5, 0.25, 0):
        parts.append(f'<path class="grid" d="M64 {y(rate):g}H524"/>')
        parts.append(
            f'<text x="51" y="{y(rate)+5:g}" text-anchor="end">{rate:.0%}</text>'
        )
    for price in (9, 9.5, 10, 10.5, 11):
        parts.append(
            f'<text x="{x(price):g}" y="270" text-anchor="middle">${price:g}</text>'
        )
    parts.append(
        f'<path class="guide" id="guide" d="M0 15V248" transform="translate({x(START_PRICE):g} 0)"/>'
    )
    for key, cls in (("relative", "relative"), ("fixed", "fixed-line")):
        coords = [(x(r["price"]), y(r[key] / offers)) for r in points]
        pairs = " ".join(f"{cx:g},{cy:.3f}" for cx, cy in coords)
        parts.append(f'<polyline class="line {cls}" points="{pairs}"/>')
        for i, (cx, cy) in enumerate(coords):
            if key == "fixed":
                shape = '<path class="diamond" d="M0 -6.5L6.5 0L0 6.5L-6.5 0Z"/>'
            else:
                shape = '<circle class="dot" r="5"/>'
            scale = 1.65 if points[i]["price"] == START_PRICE else 1
            parts.append(
                f'<g data-point="{i}" data-x="{cx:g}" data-y="{cy:.3f}" transform="translate({cx:g} {cy:.3f}) scale({scale})">{shape}</g>'
            )
    parts.append("</svg>")
    return "\n          ".join(parts)


def render(root: Path, metadata: str) -> str:
    """Return a self-contained data view with optional interactive controls."""
    experiments = root / "experiments"
    data = json.loads(
        (experiments / "t2_price_response.json").read_text(encoding="utf-8")
    )
    archive = json.loads(
        (experiments / "t2_inventory.json").read_text(encoding="utf-8")
    )
    _verify(data, archive)
    totals = data["totals"]
    offers = data["offers_per_condition"]
    by_price = {row["price"]: row for row in totals}
    start = by_price[START_PRICE]
    rows = []
    for row in totals:
        attrs = " data-selected" if row == start else ""
        rows.append(
            f'<tr data-price="{row["price"]:.2f}" data-relative="{row["relative"]}" data-fixed="{row["fixed"]}"{attrs}>'
            f'<th scope="row">${row["price"]:.2f}</th><td>{row["relative"]:,}</td><td>{row["fixed"]:,}</td></tr>'
        )
    models = []
    for model in sorted(archive["models"], key=lambda item: item["model"]):
        provider, name = model["model"].split("/", 1)
        status = model["status"]
        models.append(
            f'<tr data-state="{status}"><th scope="row">{escape(name)}<small>{escape(provider)}</small></th>'
            f"<td>{LABELS[status]}</td></tr>"
        )
    fields = {
        "STUDY_META": metadata.strip(),
        "N_OFFERS": f"{offers:,}",
        "RATE_REL": f'{start["relative"] * 100 / offers:.2f}',
        "RATE_FIXED": f'{start["fixed"] * 100 / offers:.2f}',
        "ORDERS_REL": f'{start["relative"]:,}',
        "ORDERS_FIXED": f'{start["fixed"]:,}',
        "PRICE_CHART": _chart(totals, offers),
        "AT_PRICE": str(totals.index(start)),
        "LAST_PRICE": str(len(totals) - 2),
        "INITIAL_PRICE": f"{START_PRICE:.2f}",
        "AT_ELEVEN": f'{by_price[11]["fixed"] * 100 / offers:.2f}',
        "AT_TEN": f'{by_price[10]["fixed"]:,}',
        "STRESS_REL": f'{by_price[20]["relative"]:,}',
        "STRESS_FIXED": f'{by_price[20]["fixed"]:,}',
        "N_SEEDS": str(len(data["per_seed"])),
        "DAYS": str(data["design"]["days_per_seed"]),
        "N_PRICES": str(len(totals)),
        "RAW_OFFERS": str(offers),
        "COUNTS_TABLE": "\n              ".join(rows),
        "RUN_TABLE": "\n            ".join(models),
    }
    template = (root / "site/study.html.in").read_text(encoding="utf-8")
    tokens = r"<!-- ([A-Z_]+) -->"
    if set(re.findall(tokens, template)) != fields.keys():
        raise ValueError(
            "The study template and data fields differ. Check site/study.html.in"
        )
    return re.sub(tokens, lambda m: fields[m.group(1)], template)
