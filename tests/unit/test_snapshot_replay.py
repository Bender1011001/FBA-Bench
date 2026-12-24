"""Round-trip the exact JSON event stream without an LLM or a Parquet install."""

from copy import deepcopy
import json

import pytest

from reproducibility import event_snapshots as storage
from reproducibility.ci_integration import CIIntegration
from reproducibility.event_snapshots import EventSnapshot as Snap


@pytest.fixture(autouse=True)
def isolated_log(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(Snap, "_llm_interactions", [])
    monkeypatch.setattr(Snap, "_snapshot_metadata", None)


def no_engine(*args, **kwargs):
    raise ImportError("No Parquet engine installed")


def log_call():
    Snap.log_llm_interaction("prompt", "offline", 0, False, "result", True, True, 3.5)
    Snap.set_snapshot_metadata("strict", master_seed=17)


def test_missing_timestamp_is_never_manufactured():
    original = [{"type": "sale", "data": {"price": 10, "units": 4}}]
    other = [{"data": {"units": 4, "price": 10}, "type": "sale"}]
    assert Snap.compare_event_streams(original, other)
    assert Snap.generate_event_stream_hash(original) == Snap.generate_event_stream_hash(
        other
    )
    assert "timestamp" not in original[0] and "event_type" not in original[0]
    assert not Snap.compare_event_streams(original, [dict(original[0], timestamp=None)])


def test_order_and_recorded_times_matter():
    events = [{"timestamp": "2026-01-01", "n": 1}, {"timestamp": "2026-01-02", "n": 2}]
    for other in (events[::-1], [events[0], dict(events[1], timestamp="2026-01-03")]):
        assert not Snap.compare_event_streams(events, other)
        assert Snap.generate_event_stream_hash(
            events
        ) != Snap.generate_event_stream_hash(other)


def test_sparse_rows_preserve_integers_and_absent_keys(monkeypatch):
    monkeypatch.setattr(storage.pd.DataFrame, "to_parquet", no_engine)
    events = [{"event_type": "buy", "quantity": 2**54 + 1}, {"event_type": "close"}]
    path = Snap.dump_events(events, "abc", "sparse")
    assert path.suffix == ".json"
    assert "NaN" not in path.read_text(encoding="utf-8")
    assert Snap.load_events(path) == events
    other = [dict(events[0], quantity=2**54), events[1]]
    assert not Snap.compare_event_streams(events, other)


def test_ci_capture_and_verify_use_the_same_directory(monkeypatch):
    monkeypatch.setattr(CIIntegration, "get_current_git_sha", lambda: "abc")
    events = [{"tick": 1}, {"tick": 2}]
    path = CIIntegration.capture_golden_snapshot(events, "repeat")
    assert path and path.is_file()
    assert CIIntegration.verify_reproducibility(deepcopy(events), "abc", "repeat")
    assert not CIIntegration.verify_reproducibility(events[::-1], "abc", "repeat")


def test_legacy_file_cannot_inherit_other_runs(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text('[{"tick": 4}]', encoding="utf-8")
    log_call()
    record = Snap.load_enhanced_snapshot(path)
    assert record == {"events": [{"tick": 4}]}


def test_json_only_enhanced_snapshot_retains_its_own_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(storage.pd.DataFrame, "to_parquet", no_engine)
    log_call()
    events = [{"data": {"units": 3}, "type": "sale"}]
    path = Snap.dump_events_with_metadata(events, "abc", "first")
    assert path and path.name == "abc_first_enhanced.json"
    Snap.clear_llm_interactions()
    Snap.set_snapshot_metadata("other", master_seed=0)
    saved = Snap.load_enhanced_snapshot(path)
    assert saved["events"] == events
    assert saved["reproducibility_metadata"]["master_seed"] == 17
    assert saved["llm_interactions"][0]["model"] == "offline"
    assert saved["snapshot_metadata"]["llm_interaction_count"] == 1
    assert Snap.load_events(tmp_path / "abc_first.json") == events
    assert Snap.validate_snapshot_reproducibility(path, path)["is_reproducible"]


def pair(tmp_path, a, b):
    paths = [tmp_path / name for name in ("first.json", "second.json")]
    for path, value in zip(paths, (a, b)):
        path.write_text(json.dumps(value), encoding="utf-8")
    return Snap.validate_snapshot_reproducibility(*paths)


def test_one_sided_call_log_breaks_the_match(tmp_path):
    saved = {"events": [{"timestamp": "T", "tick": 1}]}
    with_log = dict(
        saved,
        llm_interactions=[
            {"model": "offline", "response_hash": "r", "prompt_hash": "p"}
        ],
    )
    for first, second in [(saved, with_log), (with_log, saved)]:
        result = pair(tmp_path, first, second)
        assert result["events_match"] and not result["llm_interactions_match"]
        assert not result["is_reproducible"]


def test_missing_seed_is_reported_separately_from_event_equality(tmp_path):
    record = {"events": [{"timestamp": "T", "tick": 1}]}
    result = pair(
        tmp_path, record, dict(record, reproducibility_metadata={"master_seed": 0})
    )
    assert result["events_match"]
    assert any("master_seed" in w for w in result["warnings"])


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"events": [2]},
        {"events": None},
        {"events": [], "llm_interactions": True},
        {"events": [], "snapshot_metadata": {"event_count": 1}},
    ],
)
def test_invalid_record_cannot_count_as_a_match(tmp_path, bad):
    result = pair(tmp_path, bad, bad)
    assert not result["is_reproducible"]
    assert result["issues"]


def test_empty_and_failed_interactions_cannot_pass_as_successful(tmp_path):
    record = {"events": [{"tick": 1, "timestamp": "T"}]}
    incomplete = dict(record, llm_interactions=[{}])
    assert not pair(tmp_path, incomplete, incomplete)["is_reproducible"]
    call = {
        "prompt_hash": "q",
        "response_hash": "a",
        "model": "offline",
        "validation_passed": True,
    }
    first = dict(record, llm_interactions=[call])
    failed = dict(record, llm_interactions=[dict(call, validation_passed=False)])
    assert not pair(tmp_path, first, failed)["is_reproducible"]


def test_bad_write_does_not_damage_an_existing_baseline():
    good = [{"tick": 1}]
    path = Snap.dump_events(good, "abc", "save")
    with pytest.raises(ValueError):
        Snap.dump_events([{"value": float("nan")}], "abc", "save")
    assert Snap.load_events(path) == good


def test_invalid_numeric_event_fails_ci_without_crashing():
    Snap.dump_events([{"tick": 1}], "abc", "save")
    assert not CIIntegration.verify_reproducibility(
        [{"tick": float("inf")}], "abc", "save"
    )
