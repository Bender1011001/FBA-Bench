"""Regression tests for the two offline checks in the README."""

import json

import pytest

from scripts.audit_t2_records import SAVED, audit
from scripts.price_anchor_check import REFERENCE, experiment, market


def test_price_anchor_counts_match_all_seeds():
    data = experiment()
    assert data == json.loads(REFERENCE.read_bytes())
    assert [row["seed"] for row in data["per_seed"]] == list(range(32))
    for row in data["per_seed"]:
        assert 0 < row["base"] < row["offers"]
        assert 0 < row["doubled"] < row["offers"]
        assert row["replay"] == 0


def test_a_price_change_does_not_rewrite_the_current_offer():
    sim = market(17, 10)
    orders = sim.generate_orders()
    assert orders and all(9 <= o["customer_max_price"] <= 11 for o in orders)
    result = sim.apply_decisions(
        {
            "price_changes": {"sample": 20},
            "accept_orders": [o["order_id"] for o in orders],
        },
        orders,
    )
    assert result["fulfilled"] == 0
    later = sim.generate_orders()
    assert later and all(18 <= o["customer_max_price"] <= 22 for o in later)


def test_public_inventory_is_classified_without_ranking():
    inventory = audit()
    assert inventory == json.loads(SAVED.read_bytes())
    assert inventory["counts"] == {
        "missing_output": 2,
        "recorded_errors": 2,
        "no_recorded_errors": 2,
    }
    assert inventory["different_run_ids"] == 2


def test_audit_rejects_unpaired_and_duplicate_models(tmp_path):
    record = {"model_slug": "demo", "tier": "T2"}
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps([record]))
    with pytest.raises(ValueError, match="Unpaired IDs"):
        audit(tmp_path)
    summary.write_text(json.dumps([record, record]))
    with pytest.raises(ValueError, match="duplicate"):
        audit(tmp_path)


def test_success_flag_cannot_hide_an_error_or_a_mismatched_record(tmp_path):
    record = {
        "model_slug": "demo",
        "tier": "T2",
        "success": True,
        "exit_code": 0,
        "metrics": {"errors": ["parse error"]},
        "run_id": "first",
    }
    (tmp_path / "summary.json").write_text(json.dumps([record]))
    detail = tmp_path / "demo.json"
    detail.write_text(json.dumps(record))
    assert audit(tmp_path)["counts"] == {"recorded_errors": 1}
    record["run_id"] = "second"
    detail.write_text(json.dumps(record))
    assert audit(tmp_path)["counts"] == {"record_mismatch": 1}
