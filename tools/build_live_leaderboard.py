#!/usr/bin/env python3
"""
Build public-facing docs/api/leaderboard.json and docs/api/top10.json from
results/openrouter_tier_runs/<tier>/summary.json (emitted by scripts/batch_runner.py).

This is used by tools/watch_and_build.py for local live updates and can also be
run manually.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_human(ts: Optional[str] = None) -> str:
    try:
        dt = datetime.fromisoformat((ts or _utc_now_iso()).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%B %d, %Y at %H:%M UTC")
    except Exception:
        return ts or "Unknown"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _provider_from_slug(model_slug: str) -> str:
    if "/" in model_slug:
        return model_slug.split("/", 1)[0]
    return "unknown"


def _provider_display(provider: str) -> str:
    p = provider.strip().lower()
    if p in {"x-ai", "xai", "x_ai"}:
        return "X.AI"
    if p == "openai":
        return "OpenAI"
    if p == "anthropic":
        return "Anthropic"
    if p in {"google", "gemini"}:
        return "Google"
    if p == "deepseek":
        return "DeepSeek"
    if p in {"meta", "meta-llama", "meta_llama"}:
        return "Meta"
    return provider[:1].upper() + provider[1:]


def _model_name_from_slug(model_slug: str) -> str:
    # Prefer last path segment and strip variant.
    s = model_slug.split("/")[-1]
    s = s.split(":")[0]
    return s


def _tier_bucket(model_slug: str) -> str:
    return "free" if ":free" in model_slug else "flagship"


@dataclass(frozen=True)
class Record:
    model_slug: str
    tier: str
    run_id: str
    timestamp: str
    metrics: Dict[str, Any]
    success: bool
    in_progress: bool = False

    @property
    def provider(self) -> str:
        return _provider_from_slug(self.model_slug)

    @property
    def is_agentic(self) -> bool:
        # Agentic sim emits profit/ROI metrics; prompt-scoring emits quality metrics.
        m = self.metrics
        return any(
            k in m for k in ("total_profit", "roi_pct", "llm_calls", "avg_call_seconds")
        )

    def number(self, key: str, digits: int = 2) -> Optional[float]:
        value = self.metrics.get(key)
        if value is None or isinstance(value, bool):
            return None
        try:
            x = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return round(x, digits) if math.isfinite(x) else None

    def count(self, key: str) -> Optional[int]:
        value = self.metrics.get(key)
        if type(value) is int and value >= 0:
            return value
        if isinstance(value, str) and value.isascii() and value.isdigit():
            return int(value)
        return None


def load_records(summary_path: Path) -> List[Record]:
    if not summary_path.exists():
        return []
    data = _read_json(summary_path)
    if not isinstance(data, list):
        return []

    out: List[Record] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        model_slug = str(item.get("model_slug") or "")
        if not model_slug:
            continue
        out.append(
            Record(
                model_slug=model_slug,
                tier=str(item.get("tier") or "T2"),
                run_id=str(item.get("run_id") or "unknown"),
                timestamp=str(item.get("timestamp") or ""),
                metrics=dict(item.get("metrics") or {}),
                success=item.get("success") is True,
            )
        )
    return out


def select_current_run(
    records: List[Record], live_json_path: Path
) -> Tuple[Optional[str], bool]:
    if live_json_path.exists():
        try:
            live = _read_json(live_json_path)
            run_id = live.get("run_id")
            if live.get("active") is True and isinstance(run_id, str) and run_id:
                return run_id, True
        except Exception:
            pass

    return latest_run(records), False


def _time(record: Record) -> datetime:
    try:
        value = datetime.fromisoformat(record.timestamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def latest_run(records: List[Record]) -> Optional[str]:
    return max(records, key=_time).run_id if records else None


def _records_from_live_progress(
    *, live: Dict[str, Any], tier: str, run_id: str
) -> List[Record]:
    """Progress updates are provisional and never count as final observations."""
    if live.get("run_id") != run_id or live.get("active") is not True:
        return []
    progress = live.get("progress")
    if not isinstance(progress, dict):
        return []
    out = []
    for slug, item in progress.items():
        if not isinstance(slug, str) or not slug or not isinstance(item, dict):
            continue
        out.append(
            Record(
                model_slug=slug,
                tier=tier,
                run_id=run_id,
                timestamp=str(item.get("timestamp") or live.get("updated_at") or ""),
                metrics={
                    "total_profit": item.get("profit_so_far"),
                    "tokens_used": item.get("tokens_used"),
                    "llm_calls": item.get("llm_calls"),
                },
                success=False,
                in_progress=True,
            )
        )
    return out


def _row(r: Record, agentic: bool) -> Dict[str, Any]:
    errors = r.metrics.get("errors") or []
    error_count = len(errors) if isinstance(errors, list) else 1
    primary = r.number("total_profit") if agentic else r.number("avg_quality_score", 3)
    if r.in_progress:
        status = "in_progress"
    elif not r.success or primary is None or r.is_agentic != agentic:
        status = "missing_output"
    elif error_count:
        status = "recorded_errors"
    else:
        status = "completed"
    has_result = status in ("completed", "recorded_errors")
    return {
        "rank": None,
        "badge": None,
        "record_status": status,
        "model_name": _model_name_from_slug(r.model_slug),
        "model_slug": r.model_slug,
        "provider": _provider_display(r.provider),
        "tier": _tier_bucket(r.model_slug),
        "quality_score": primary if has_result and not agentic else None,
        "success_rate": (
            r.number("success_rate", 3) if has_result and not agentic else None
        ),
        "avg_response_time": (
            r.number("avg_response_time") if has_result and not agentic else None
        ),
        "total_tokens": r.count(
            "tokens_used" if "tokens_used" in r.metrics else "total_tokens"
        ),
        "total_profit": primary if has_result and agentic else None,
        "profit_so_far": primary if r.in_progress and agentic else None,
        "roi_pct": r.number("roi_pct", 3) if has_result and agentic else None,
        "llm_calls": r.count("llm_calls") if agentic else None,
        "avg_call_seconds": (
            r.number("avg_call_seconds") if has_result and agentic else None
        ),
        "error_count": error_count,
        "total_runs": 0 if r.in_progress else 1,
        "timestamp": r.timestamp or None,
        "run_id": r.run_id,
        "success": r.success,
    }


def build_leaderboard(
    records: List[Record],
    *,
    run_id: Optional[str],
    tier: str,
    active: bool,
    live: Optional[Dict[str, Any]] = None,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Rank complete single-run snapshots only. Retain every other row for review."""
    filtered = [
        r
        for r in records
        if r.tier.upper() == tier.upper() and (not run_id or r.run_id == run_id)
    ]
    by_model: Dict[str, Record] = {}
    for r in sorted(filtered, key=_time, reverse=True):
        by_model.setdefault(r.model_slug, r)
    if active and run_id and live:
        for r in _records_from_live_progress(live=live, tier=tier, run_id=run_id):
            by_model.setdefault(r.model_slug, r)
    values = list(by_model.values())
    metric_mode = mode or ("agentic" if any(r.is_agentic for r in values) else "prompt")
    if metric_mode not in ("prompt", "agentic"):
        raise ValueError(f"Unsupported metric mode {metric_mode!r}")
    agentic = metric_mode == "agentic"
    rows = [_row(r, agentic) for r in sorted(values, key=lambda item: item.model_slug)]
    rankable = (
        bool(rows)
        and not active
        and all(row["record_status"] == "completed" for row in rows)
        and len({r.run_id for r in filtered}) == 1
        and all(r.run_id and r.run_id != "unknown" for r in filtered)
    )
    if rankable:
        primary = "total_profit" if agentic else "quality_score"
        rows.sort(key=lambda row: row[primary], reverse=True)
        for i, row in enumerate(rows):
            tied = i > 0 and row[primary] == rows[i - 1][primary]
            rank = rows[i - 1]["rank"] if tied else i + 1
            row["rank"] = rank
            row["badge"] = {1: "gold", 2: "silver", 3: "bronze"}.get(rank, "stable")

    def aggregate(
        key: str, *, mean: bool = False, digits: int = 2, costs: bool = False
    ) -> Any:
        if (
            not rows
            or (not costs and not rankable)
            or any(r[key] is None for r in rows)
        ):
            return None
        total = sum(r[key] for r in rows)
        return round(total / len(rows) if mean else total, digits)

    leading = [r for r in rows if r["rank"] == 1]
    return {
        "generated_at": _utc_human(),
        "benchmark_version": "2026.02-live",
        "metric_mode": metric_mode,
        "active_run": {"active": active, "run_id": run_id, "tier": tier},
        "total_models": len(rows),
        "ranked": rankable,
        "summary": {
            "avg_quality_score": aggregate("quality_score", mean=True, digits=3),
            "avg_success_rate": aggregate("success_rate", mean=True, digits=3),
            "avg_total_profit": aggregate("total_profit", mean=True),
            "avg_roi_pct": aggregate("roi_pct", mean=True, digits=3),
            "total_profit_sum": aggregate("total_profit"),
            "total_llm_calls": aggregate("llm_calls", costs=True),
            "total_tokens": aggregate("total_tokens", costs=True),
            "total_runs": sum(r["total_runs"] for r in rows),
            "top_performer": leading[0]["model_name"] if len(leading) == 1 else None,
        },
        "rankings": rows,
    }


def save_snapshot(data: Dict[str, Any], leaderboard: Path, top10: Path) -> None:
    """Maintain the legacy JSON paths and keep timestamps stable on identical reruns."""
    if leaderboard.exists():
        previous = _read_json(leaderboard)
        if isinstance(previous, dict) and previous.get("generated_at"):
            preserved = {**data, "generated_at": previous["generated_at"]}
            if previous == preserved:
                data = preserved
    _write_json(leaderboard, data)
    ranked = [row for row in data["rankings"] if row.get("rank") is not None]
    _write_json(top10, {"generated_at": data["generated_at"], "rankings": ranked[:10]})


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Build docs/api leaderboard JSON from batch_runner results."
    )
    ap.add_argument("--tier", default="T2", help="Tier to build (T0/T1/T2).")
    ap.add_argument(
        "--results-root",
        default="results/openrouter_tier_runs",
        help="Results root directory.",
    )
    ap.add_argument(
        "--output-leaderboard",
        default="docs/api/leaderboard.json",
        help="Output leaderboard.json path.",
    )
    ap.add_argument(
        "--output-top10", default="docs/api/top10.json", help="Output top10.json path."
    )
    ap.add_argument(
        "--live-json",
        default="docs/api/live.json",
        help="Live status/heartbeat JSON path.",
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable publication summary",
    )
    args = ap.parse_args()

    summary_path = Path(args.results_root) / args.tier.lower() / "summary.json"
    records = load_records(summary_path)
    live_payload: Optional[Dict[str, Any]] = None
    live_path = Path(args.live_json)
    if live_path.exists():
        try:
            live_payload = _read_json(live_path)
        except Exception:
            live_payload = None

    run_id, active = select_current_run(records, live_path)
    lb = build_leaderboard(
        records, run_id=run_id, tier=args.tier, active=active, live=live_payload
    )

    save_snapshot(lb, Path(args.output_leaderboard), Path(args.output_top10))
    if args.json:
        print(
            json.dumps(
                {
                    "path": args.output_leaderboard,
                    "records": lb["total_models"],
                    "ranked": lb["ranked"],
                }
            )
        )
    else:
        print(
            f"{lb['total_models']} records, ranked={lb['ranked']}. Saved {args.output_leaderboard}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
