"""An explicit market reference should decouple future offers from seller repricing."""

import pytest

from scripts.price_anchor_check import draw, fill
from scripts.run_t2_agentic_sim import MarketSim


def product(sku, price, **kw):
    return dict(
        sku=sku, name=sku, cost=2, stock=10000, price=price, daily_demand=40, **kw
    )


def make(*products):
    return MarketSim(
        settings={
            "market": {"competitors_per_product": 2, "event_probability": 0.0},
            "products": list(products),
        },
        seed=13,
        days=30,
    )


def test_fixed_market_replays_the_control_at_a_different_asking_price():
    base = make(product("sample", 10))
    fixed = make(product("sample", 20, market_reference_price=10))
    assert fixed.state.competitors == base.state.competitors
    for day in range(1, 31):
        original, orders = draw(base, day), draw(fixed, day)
        assert orders == original
        assert fixed.state.competitors == base.state.competitors
        assert fill(fixed, orders) == 0
        fill(base, original)


def test_mid_run_reprice_changes_fulfillment_but_leaves_the_market_alone():
    reference = make(product("first", 10), product("second", 12))
    sim = make(
        product("first", 10, market_reference_price="10.00"),
        product("second", 12),
    )
    assert draw(reference, 1) == draw(sim, 1)
    sim.apply_decisions({"price_changes": {"first": 20, "second": 24}}, [])
    orders = draw(sim, 2)
    old = draw(reference, 2)
    pairs = list(zip(orders, old, strict=True))
    assert all(a == b for a, b in pairs if a["sku"] == "first")
    assert all(
        a["customer_max_price"] > b["customer_max_price"]
        for a, b in pairs
        if a["sku"] == "second"
    )
    assert {o["sku"] for o in orders} == {"first", "second"}
    assert fill(sim, [o for o in orders if o["sku"] == "first"]) == 0
    for a, b in zip(sim.state.competitors, reference.state.competitors, strict=True):
        assert (a == b) == (a["sku"] == "first")


@pytest.mark.parametrize(
    "bad", [0, -1, None, "", "NaN", "Infinity", "1e999", True, [], {}]
)
def test_invalid_reference_names_the_product(bad):
    with pytest.raises(ValueError, match="sample.*market_reference_price"):
        make(product("sample", 10, market_reference_price=bad))
