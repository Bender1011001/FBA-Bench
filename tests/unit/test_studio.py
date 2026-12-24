"""Check Studio's order trace, money, inventory and local server offline."""

import json
import threading
from http.client import HTTPConnection
from decimal import Decimal

import pytest

from scripts import studio
from scripts.run_t2_agentic_sim import MarketSim
from scripts.studio_model import (
    PRODUCTS,
    SITE,
    configuration,
    library,
    settings,
    simulate,
)


def test_all_nine_published_runs_are_reproducible_and_paired_by_scenario():
    data = library()
    assert data == json.loads((SITE / "samples.json").read_bytes())
    assert len({r["id"] for r in data["runs"]}) == 9
    for scenario in ("steady", "surge", "supply"):
        runs = [r for r in data["runs"] if r["config"]["scenario"] == scenario]
        assert len(runs) == 3
        assert len({r["offers_id"] for r in runs}) == 1
        assert len({r["days"][-1]["cash"] for r in runs}) > 1


def test_studio_matches_an_independent_run_without_tracing():
    """Replay recorded decisions through the uninstrumented market."""
    run = simulate(dict(scenario="supply", seed=550, stock_days=3, policy="discount"))
    cfg = run["config"]
    engine = MarketSim(settings=settings(cfg), seed=cfg["seed"], days=cfg["days"])
    totals = [0, 0, 0]
    for day in run["days"]:
        engine.state.day = day["day"]
        engine._update_competitors_daily()
        orders = engine.generate_orders()
        if day["day"] % 10 == 6:
            assert engine.maybe_event()["sku"] == day["event"]
        plan = {
            "accept_orders": [o["order_id"] for o in orders],
            "price_changes": {
                p["sku"]: Decimal(p["ask"]) / 100 for p in day["products"]
            },
            "restock": {p["sku"]: p["requested"] for p in day["products"]},
        }
        result = engine.apply_decisions(plan, orders)
        totals[0] += result["fulfilled"]
        totals[1] += result["stockouts"]
        totals[2] += len(orders)
        assert totals == [day["filled"], day["stockouts"], day["offers"]]
        assert day["cash"] == round(engine.state.capital * 100)
        assert day["stock"] == sum(p.stock for p in engine.state.products.values())
        engine.tick_events()


@pytest.mark.parametrize(
    "options",
    [
        dict(seed=0, days=7, cash=100, stock_days=0),
        dict(seed=2**31 - 1, days=90, stock_days=14, cash=1000000, adjustment=-15),
        dict(market="seller", days=29, adjustment=15),
        dict(policy="match", cash=100, adjustment=-15, stock_days=14),
    ],
)
def test_economic_identities_and_boundaries(options):
    run = simulate(options)
    cash = run["config"]["cash"] * 100
    inventories = {sku: 3 * demand for sku, _, _, _, demand in PRODUCTS}
    for i, day in enumerate(run["days"], start=1):
        assert day["day"] == i
        assert day["offers"] == day["filled"] + day["price"] + day["stockouts"]
        for p in day["products"]:
            assert inventories[p["sku"]] == p["opening"]
            assert p["stock"] == p["opening"] + p["received"] - p["units"]
            assert p["revenue"] == p["units"] * p["ask"]
            assert p["spent"] == p["received"] * p["cost"]
            assert p["received"] in {0, p["requested"]}
            inventories[p["sku"]] = p["stock"]
            cash += p["revenue"] - p["spent"]
        assert cash == day["cash"] >= 0
    if not options.get("stock_days", 1):
        assert day["spent"] == 0 and day["stockouts"] > 0


def test_order_trace_is_optional_and_does_not_change_results():
    cfg = configuration({})
    sims = [MarketSim(settings=settings(cfg), seed=1, days=1) for _ in range(2)]
    orders = [
        dict(sku="TM-01", order_id=str(i), quantity=size, customer_max_price=limit)
        for i, (size, limit) in enumerate([(1, 24), (1, 23.99), (99, 25), (1, 30)])
    ]
    plan = {"accept_orders": ["0", "1", "2"]}
    trace = {}
    assert sims[0].apply_decisions(plan, orders) == sims[1].apply_decisions(
        plan, orders, outcomes=trace
    )
    assert trace == {"0": "filled", "1": "price", "2": "stock", "3": "declined"}
    assert sims[0].state == sims[1].state


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"cash": False},
        {"days": 0},
        {"days": 91},
        {"seed": 1.5},
        {"seed": "1"},
        {"policy": "unknown"},
        {"market": None},
        {"extra": 1},
        {"adjustment": 16},
    ],
)
def test_invalid_settings_are_rejected(data):
    with pytest.raises(ValueError):
        simulate(data)


def test_fixed_market_keeps_bids_identical_across_price_changes():
    assert simulate({"adjustment": 10})["offers_id"] == simulate({})["offers_id"]
    assert (
        simulate({"market": "seller", "adjustment": 10})["offers_id"]
        != simulate({})["offers_id"]
    )


def test_local_server_runs_the_same_engine_with_no_provider(tmp_path):
    with studio.server(0) as srv:
        worker = threading.Thread(
            target=srv.serve_forever, kwargs={"poll_interval": 0.02}
        )
        worker.start()
        try:
            assert srv.server_address[0] == "127.0.0.1"
            with_http = HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            for request, expected in [({"days": 7}, 200), ({"cash": True}, 400)]:
                with_http.request(
                    "POST",
                    "/api/run",
                    json.dumps(request),
                    {"Content-Type": "application/json"},
                )
                reply = with_http.getresponse()
                payload = json.load(reply)
                assert reply.status == expected
                if expected == 200:
                    assert payload == simulate(request)
                else:
                    assert "cash" in payload["error"]
            with_http.close()
        finally:
            srv.shutdown()
            worker.join(timeout=2)
        assert not worker.is_alive()


def test_cli_saves_replays_without_overwriting(monkeypatch, tmp_path, capsys):
    config = tmp_path / "options.json"
    config.write_text('{"days": 7, "policy": "match"}')
    out = tmp_path / "example.json"
    monkeypatch.setattr(
        "sys.argv", ["studio", "--run", str(config), "--output", str(out), "--json"]
    )
    assert studio.main() == 0
    summary = json.loads(capsys.readouterr().out)
    run = json.loads(out.read_bytes())
    assert (
        run == simulate({"days": 7, "policy": "match"}) and run["id"] == summary["id"]
    )
    out.write_text("keep this replay")
    assert studio.main() == 1 and out.read_text() == "keep this replay"
    assert "--output" in json.loads(capsys.readouterr().err)["error"]


def test_browser_bundle_runs_the_same_market_without_local_imports(tmp_path):
    import subprocess
    import sys

    from tools.studio_browser import engine_sources

    blob = (SITE / "engine.json").read_text(encoding="utf-8")
    assert engine_sources().decode() == blob
    modules = json.loads(blob)
    assert set(modules) == {"run_t2_agentic_sim.py", "studio_model.py"}
    assert "class ModelAgent" not in modules["run_t2_agentic_sim.py"]
    for name, source in modules.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    cases = [
        {},
        {
            "seed": 0,
            "days": 90,
            "scenario": "supply",
            "market": "seller",
            "stock_days": 14,
        },
        {
            "seed": 2147483647,
            "days": 7,
            "cash": 100,
            "scenario": "steady",
            "stock_days": 0,
            "adjustment": -15,
        },
    ]
    check = (
        "import sys, json, os; sys.path.insert(0, os.getcwd()); "
        "from studio_model import simulate; "
        "print(json.dumps([simulate(settings) for settings in json.load(sys.stdin)]))"
    )
    output = subprocess.run(
        [sys.executable, "-I", "-S", "-c", check],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        timeout=30,
    )
    assert json.loads(output.stdout) == [simulate(c) for c in cases]


def test_guide_changes_the_adjustment_and_keeps_the_same_customers():
    original = simulate({})
    changed = simulate({"adjustment": 5})
    assert changed["offers_id"] == original["offers_id"]
    before, after = (r["days"][-1] for r in [original, changed])
    assert before["offers"] == after["offers"] == 1706
    assert (before["filled"], after["filled"]) == (951, 540)
    assert (before["cash"], after["cash"]) == (3059740, 2178848)
