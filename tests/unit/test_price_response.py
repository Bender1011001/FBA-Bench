"""Validate the price sweep against independent accounting and a closed-form control."""

import json
from xml.etree import ElementTree

import pytest

from scripts import price_response


def test_fixed_reference_always_has_the_same_offer_stream():
    data = json.loads(price_response.RESULTS.read_bytes())
    assert data["design"]["seeds"] == [32, 63]
    assert [r["seed"] for r in data["per_seed"]] == list(range(32, 64))
    for row in data["per_seed"]:
        assert [x["price"] for x in row["prices"]] == list(price_response.PRICES)
        accepted = [x["fixed"] for x in row["prices"]]
        assert accepted == sorted(accepted, reverse=True)
        assert accepted[0] == row["offers"] and accepted[-1] == 0
        control = next(x for x in row["prices"] if x["price"] == 10)
        assert control["fixed"] == control["relative"]
    n = sum(r["offers"] for r in data["per_seed"])
    assert n == data["offers_per_condition"]
    for index, point in enumerate(data["totals"]):
        assert point["price"] == price_response.PRICES[index]
        for key in ("fixed", "relative"):
            assert point[key] == sum(r["prices"][index][key] for r in data["per_seed"])
        # Uniform [9, 11], rounded to cents. At 11, all draws above 10.995 can fill.
        expected = max(0.0, min(1.0, (11.005 - point["price"]) / 2))
        assert point["fixed"] / n == pytest.approx(expected, abs=0.01)
        assert point["relative"] / n == pytest.approx(0.5, abs=0.01)
    assert price_response.trial(32) == data["per_seed"][0]


def test_figure_is_generated_from_the_committed_table():
    data = json.loads(price_response.RESULTS.read_bytes())
    svg = price_response.chart(data)
    assert svg == price_response.PLOT.read_text(encoding="utf-8")
    assert len(ElementTree.fromstring(svg).findall(".//{*}polyline")) == 2


def test_reject_fixed_market_drift(monkeypatch):
    original = price_response.draw

    def drift(sim, day):
        orders = original(sim, day)
        p = sim.state.products["sample"]
        if p.market_reference_price and p.price > 10:
            orders[0]["customer_max_price"] += 1
        return orders

    monkeypatch.setattr(price_response, "draw", drift)
    with pytest.raises(ValueError, match="Fixed market drift"):
        price_response.trial(32)
