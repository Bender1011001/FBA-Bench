"""Regression tests for the public study, derived feed and monitor."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from tools import build_live_leaderboard as publisher

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = ROOT / "public_results/agentic/openrouter_tier_runs/t2/summary.json"


def record(name, **metrics):
    return publisher.Record(
        name, "T2", "test", "2026-02-01T12:00:00+00:00", metrics, True
    )


def snapshot(records, **kwargs):
    return publisher.build_leaderboard(
        records, tier="T2", run_id="test", active=False, **kwargs
    )


def test_historical_feed_distinguishes_failed_runs_from_zero_profit():
    records = publisher.load_records(SUMMARY)
    data = publisher.build_leaderboard(
        records, run_id=records[0].run_id, tier="T2", active=False
    )
    rows = data["rankings"]
    assert len(rows) == 6
    assert all(r["rank"] is None for r in rows)
    assert sum(r["record_status"] == "completed" for r in rows) == 2
    assert sum(r["record_status"] == "recorded_errors" for r in rows) == 2
    failed = [r for r in rows if not r["success"]]
    assert len(failed) == 2
    assert all(r["total_profit"] is None and r["roi_pct"] is None for r in failed)
    for field in (
        "avg_total_profit",
        "total_profit_sum",
        "avg_roi_pct",
        "top_performer",
    ):
        assert data["summary"][field] is None


@pytest.mark.parametrize(
    "mode,primary", [("agentic", "total_profit"), ("prompt", "avg_quality_score")]
)
def test_partial_or_nonfinite_scores_do_not_receive_medals(mode, primary):
    records = [
        record("x/zero", **{primary: 0}),
        record("x/invalid", **{primary: float("nan")}),
    ]
    data = snapshot(records)
    assert data["metric_mode"] == mode
    rows = {row["model_name"]: row for row in data["rankings"]}
    key = "quality_score" if mode == "prompt" else "total_profit"
    assert rows["zero"][key] == 0
    assert rows["invalid"][key] is None
    assert all(row["badge"] is None and row["rank"] is None for row in rows.values())
    json.dumps(data, allow_nan=False)


def test_complete_cohort_keeps_order_and_missing_secondary_metrics():
    data = snapshot(
        [record("x/loss", total_profit=-3), record("x/zero", total_profit=0)]
    )
    assert [(row["model_name"], row["rank"]) for row in data["rankings"]] == [
        ("zero", 1),
        ("loss", 2),
    ]
    assert data["summary"]["avg_total_profit"] == -1.5
    assert data["summary"]["avg_roi_pct"] is None
    assert data["summary"]["top_performer"] == "zero"


def test_progress_never_replaces_final_observation_or_creates_a_success():
    live = {
        "active": True,
        "run_id": "test",
        "progress": {
            "x/done": {"profit_so_far": 500},
            "x/active": {"profit_so_far": 3},
        },
    }
    data = publisher.build_leaderboard(
        [record("x/done", total_profit=2)],
        run_id="test",
        tier="T2",
        active=True,
        live=live,
    )
    by_slug = {r["model_slug"]: r for r in data["rankings"]}
    assert by_slug["x/done"]["total_profit"] == 2
    assert by_slug["x/active"]["record_status"] == "in_progress"
    assert by_slug["x/active"]["total_profit"] is None
    assert by_slug["x/active"]["profit_so_far"] == 3
    assert not by_slug["x/active"]["success"]
    assert data["summary"]["top_performer"] is None


def test_stale_live_file_cannot_erase_an_archive(tmp_path):
    status = tmp_path / "live.json"
    status.write_text(json.dumps({"active": False, "run_id": "old"}), encoding="utf-8")
    assert publisher.select_current_run([record("x/done", total_profit=1)], status) == (
        "test",
        False,
    )


def test_public_study_agrees_with_saved_data_and_rejects_drift():
    import generate_github_pages as site
    from tools.render_study import _verify

    data = json.loads(
        (ROOT / "experiments/t2_price_response.json").read_text(encoding="utf-8")
    )
    archive = json.loads(
        (ROOT / "experiments/t2_inventory.json").read_text(encoding="utf-8")
    )
    html = site.study_page()
    assert html == (ROOT / "docs/index.html").read_text(encoding="utf-8")
    assert html.count("data-state=") == len(archive["models"])
    assert html.count("data-price=") == len(data["totals"])
    for row in data["totals"]:
        assert (
            f'data-price="{row["price"]:.2f}" data-relative="{row["relative"]}" data-fixed="{row["fixed"]}"'
            in html
        )
    broken = deepcopy(data)
    broken["totals"][3]["fixed"] += 1
    with pytest.raises(ValueError):
        _verify(broken, archive)


def test_derived_feed_is_current_and_does_not_retimestamp_identical_inputs(tmp_path):
    import generate_github_pages as site

    assert site.site_matches()
    lb = tmp_path / "leaderboard.json"
    top = tmp_path / "top10.json"
    data = snapshot([record("x/a", total_profit=4), record("x/b", total_profit=4)])
    assert data["summary"]["top_performer"] is None
    assert all(row["rank"] == 1 for row in data["rankings"])
    publisher.save_snapshot(data, lb, top)
    before = (lb.read_bytes(), top.read_bytes())
    publisher.save_snapshot({**data, "generated_at": "later"}, lb, top)
    assert before == (lb.read_bytes(), top.read_bytes())


def test_previews_for_different_runs_cannot_receive_a_shared_rank():
    from dataclasses import replace

    rows = [
        record("x/one", total_profit=5),
        replace(record("x/two", total_profit=0), run_id="second"),
    ]
    result = publisher.build_leaderboard(rows, run_id=None, tier="T2", active=False)
    assert result["ranked"] is False
    assert all(row["rank"] is None for row in result["rankings"])


def test_guide_index_routes_have_one_source_each():
    import re
    import generate_github_pages as site

    docs = site.documentation_page()
    names = re.findall('data-file="([^"]+)"', docs)
    assert names and len(names) == len(set(names))
    assert {"README.md", "STARTUP.md", "scenarios_system.md", "api/README.md"} <= set(
        names
    )
    for name in names:
        assert (ROOT / "docs" / name).is_file()
        assert docs.count(f'href="#{name}"') >= 1
    assert "{{NAVIGATION}}" not in docs and "{{SEO}}" not in docs


@pytest.mark.parametrize(
    ("key", "render"),
    [("DOCS_HTML_PATH", "documentation_page"), ("CONTACT_PATH", "contact_page")],
)
def test_site_check_detects_stale_auxiliary_pages(tmp_path, monkeypatch, key, render):
    import generate_github_pages as site

    original = getattr(site, key)
    current = getattr(site, render)()
    assert current == original.read_text(encoding="utf8")
    output = tmp_path / original.name
    output.write_text(current, encoding="utf8")
    if key == "DOCS_HTML_PATH":
        for file in ("guide.js", "guide.css"):
            (tmp_path / file).write_bytes((original.parent / file).read_bytes())
    monkeypatch.setattr(site, key, output)
    assert site.site_matches()
    output.write_text("previous version", encoding="utf8")
    assert not site.site_matches()
