"""Exercise Studio's pinned comparison protocol without a model service."""

import json

import pytest

from scripts import studio_trials as trials


def example():
    return json.loads(trials.PUBLISHED.read_bytes())[0]


def test_saved_pairs_keep_order_hashes_and_cash_identities():
    default, markup = json.loads(trials.PUBLISHED.read_bytes())
    for study in (default, markup):
        assert [p["seed"] for p in study["pairs"]] == list(range(1000, 1032))
        for row in study["pairs"]:
            for key in ("a", "b"):
                v = row[key]
                assert v["cash"] == study[key]["cash"] * 100 + v["revenue"] - v["spent"]
                assert row["offers"] == v["filled"] + v["stockouts"] + v["price"]
    for x, y in zip(default["pairs"], markup["pairs"]):
        assert x["offers_id"] == y["offers_id"]
        assert x["a"] == y["b"]
    for study, delta, n in [(default, 5288816, 32), (markup, -24800720, 0)]:
        s = trials.summary(study)
        assert s["mean_cash_delta_cents"] * 32 == delta
        assert s["offers_per_policy"] == 56732
        assert (s["higher"], s["lower"], s["tied"]) == (n, 32 - n, 0)


def test_user_study_replays_and_detects_one_cent_change(tmp_path, monkeypatch, capsys):
    file = tmp_path / "trial.json"
    result = example()
    file.write_text(json.dumps(result), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["studio_trials", "--verify", str(file), "--json"])
    assert trials.main() == 0
    assert json.loads(capsys.readouterr().out) == [result]
    result["pairs"][20]["b"]["cash"] += 1
    file.write_text(json.dumps(result), encoding="utf-8")
    assert trials.main() == 1
    assert "differs" in json.loads(capsys.readouterr().err)["error"]


@pytest.mark.parametrize(
    "changes",
    [
        {"market": "seller"},
        {"cash": 200},
        {"days": 10},
        {"scenario": "supply"},
        {"seed": 999},
    ],
)
def test_not_a_controlled_comparison(changes):
    with pytest.raises(ValueError):
        trials.repeat({}, changes)


def test_never_summarize_a_pair_with_different_customer_budgets(monkeypatch):
    def fake(cfg):
        return {"offers_id": cfg["policy"], "days": [{"offers": 15}]}

    monkeypatch.setattr(trials, "simulate", fake)
    with pytest.raises(ValueError, match="Offers differ on seed 1000"):
        trials.repeat({}, {"policy": "discount"})


def test_ties_and_no_orders_filled():
    record = trials.repeat(
        {"policy": "match", "adjustment": 15, "days": 7, "stock_days": 0},
        {"policy": "match", "adjustment": 14, "days": 7, "stock_days": 0},
    )
    assert trials.summary(record)["tied"] == 32
    assert all(p["a"]["filled"] == p["b"]["filled"] == 0 for p in record["pairs"])
