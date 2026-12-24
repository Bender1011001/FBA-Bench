"""Observed execution for scenarios driven by per-tick agent decisions."""

from __future__ import annotations

import inspect
import math
import statistics
from collections.abc import Callable, Mapping
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

Record = dict[str, Any]


def setting(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    extra = getattr(obj, "extra", None)
    fallback = extra.get(name, default) if isinstance(extra, Mapping) else default
    return getattr(obj, name, fallback)


def identifier(obj: Any, *names: str) -> str:
    for candidate in (obj, setting(obj, "config")):
        for name in names:
            value = setting(candidate, name)
            if isinstance(value, str) and value.strip():
                return value.strip()
    raise ValueError(f"Provide an explicit {' or '.join(names)}")


async def call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    result = fn(*args, **kwargs)
    return await result if inspect.isawaitable(result) else result


def finite(value: Any, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def numeric_metrics(raw: Any) -> Record:
    """Normalize the two bundled metric result formats without a fallback score."""
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        out = deepcopy(dict(raw))
        if not all(isinstance(k, str) and k.strip() for k in out):
            raise ValueError("Metrics need nonempty names")
        for key, reading in out.items():
            if (
                key == "score"
                or isinstance(reading, (float, int))
                and not isinstance(reading, bool)
            ):
                finite(reading, key)
        group = out.get("aggregated")
        if isinstance(group, Mapping) and "score" in group:
            score = finite(group["score"], "aggregated.score")
            if "score" in out and score != out["score"]:
                raise ValueError("Scenario and aggregated scores disagree")
            out["score"] = score
        return out
    if not isinstance(raw, (tuple, list)):
        raise ValueError("Expected a metric mapping or a list of named metric results")
    metrics = {}
    for item in raw:
        name = identifier(item, "name")
        if name in metrics:
            raise ValueError(f"Duplicate metric {name}")
        metrics[name] = metric_value(item, name)
    return metrics


def metric_value(value: Any, name: str) -> float:
    if not isinstance(value, (float, int)):
        value = setting(value, "value", setting(value, "score"))
    return finite(value, name)


async def observe_ticks(
    scenario: Any,
    agents: Record,
    *,
    start: bool = True,
    on_tick: Callable[[int], None] | None = None,
) -> Record:
    """Every agent observes the same pre-tick state. Apply all decisions together.

    The caller owns resource setup for the agents and teardown for the scenario.
    Only a scenario's evaluation hook can supply a performance score.
    """
    config = setting(scenario, "config", {})
    name = identifier(scenario, "name")
    ticks = setting(config, "duration_ticks", setting(scenario, "duration_ticks"))
    if type(ticks) is not int or ticks <= 0:
        raise ValueError(f"{name} needs a positive integer duration_ticks")
    if not agents:
        raise ValueError("Supply at least one agent for a benchmark")
    update = getattr(scenario, "update_tick", None)
    if not callable(update):
        raise ValueError(f"{name} must implement update_tick(tick, state)")
    handlers: dict[str, Callable[..., Any]] = {}
    for aid, agent in agents.items():
        handler = getattr(agent, "process_stimulus", None) or getattr(
            agent, "process_input", None
        )
        if not callable(handler):
            raise ValueError(
                f"Agent {aid} must implement process_stimulus or process_input"
            )
        handlers[aid] = handler
    params = deepcopy(setting(config, "parameters", {}))
    if not start:
        params = deepcopy(setting(scenario, "parameters", params))
    if start:
        initialize = getattr(scenario, "initialize", None)
        if callable(initialize):
            await call(initialize, params)
    setup = getattr(scenario, "setup_for_agent", None)
    if callable(setup):
        for aid in agents:
            await call(setup, aid)
    counts = dict.fromkeys(agents, 0)
    for tick in range(1, ticks + 1):
        state = {
            "tick": tick,
            "scenario": name,
            "scenario_id": setting(scenario, "scenario_id", name),
            "parameters": params,
            "global_state": setting(scenario, "global_state", {}),
        }
        decisions = {}
        for aid, fn in handlers.items():
            decision = await call(fn, {**deepcopy(state), "agent_id": aid})
            if decision is not None:
                decisions[aid] = deepcopy(decision)
                counts[aid] += 1
        await call(update, tick, {**state, "actions": decisions})
        if on_tick is not None:
            on_tick(tick)

    evaluate = getattr(scenario, "evaluate_agent_performance", None)
    scores = []
    agent_results: Record = {}
    for aid in agents:
        output = await call(evaluate, aid) if callable(evaluate) else {}
        metrics = numeric_metrics(output)
        if "score" in metrics:
            scores.append(finite(metrics["score"], f"{aid}.score"))
        agent_results[aid] = {
            "agent_id": aid,
            "metrics": metrics,
            "calls": ticks,
            "actions": counts[aid],
        }
    context: Record = {
        "scenario": name,
        "agents": list(agents),
        "agent_results": agent_results,
        "total_ticks": ticks,
    }
    if len(scores) == len(agents):
        context["score"] = statistics.mean(scores)
    return context


def verdict(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    readings = [
        setting(value, key)
        for key in ("is_valid", "passed", "valid", "result", "success")
        if setting(value, key) is not None
    ]
    if not readings or not all(type(v) is bool and v == readings[0] for v in readings):
        raise ValueError(
            "A validator must return a boolean or an explicit validation result"
        )
    return readings[0]


async def assess(
    context: Record, metrics: Record, validators: Record
) -> tuple[Record, list[str]]:
    """Measure each requested metric once and record actual validator responses."""
    readings: Record = {}
    problems = []
    for name, metric in metrics.items():
        try:
            value = await call(metric.calculate, deepcopy(context))
            measured = metric_value(value, name)
            row = {
                "value": measured,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            unit = setting(value, "unit")
            if isinstance(unit, str):
                row["unit"] = unit
            readings[name] = row
        except Exception as exc:
            problems.append(f"Metric {name} failed: {exc}")

    validations = []
    for name, validator in validators.items():
        try:
            value = await call(
                validator.validate, deepcopy({**context, "metrics": readings})
            )
            passed = verdict(value)
            validations.append({"name": name, "type": "validation", "result": passed})
            if not passed:
                problems.append(f"Validator {name} rejected this run")
        except Exception as exc:
            problems.append(f"Validator {name} failed: {exc}")
            validations.append(
                {"name": name, "type": "validation", "result": None, "error": str(exc)}
            )
    if validations:
        readings["validation_results"] = validations
    return readings, problems


def aggregate(rows: list[Record]) -> Record:
    """Report coverage and withhold overall scores for failed or unscored runs."""
    scores = []
    durations = []
    successes = 0
    for row in rows:
        if row.get("execution_time") is not None:
            elapsed = finite(row["execution_time"], "execution_time")
            if elapsed < 0:
                raise ValueError("execution_time must be nonnegative")
            durations.append(elapsed)
        if row.get("status") != "completed":
            continue
        successes += 1
        metrics = row.get("metrics", {})
        score = metrics.get("score")
        if "score" not in metrics and isinstance(metrics.get("aggregated"), dict):
            score = metrics["aggregated"].get("score")
        if score is not None:
            scores.append(finite(score, "score"))
    return {
        "overall_score": (
            statistics.mean(scores) if scores and len(scores) == len(rows) else None
        ),
        "average_execution_time": statistics.mean(durations) if durations else None,
        "success_rate": successes / len(rows) if rows else None,
        "completed": successes,
        "runs": len(rows),
        "scored": len(scores),
    }
