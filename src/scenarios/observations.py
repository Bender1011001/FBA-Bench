"""Normalize the bundled scenario formats and compare declared goals with observations."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
import math
import operator
import statistics
from typing import Any

COMPARATORS = {
    "==": operator.eq,
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
}
LOWER_IS_BETTER = {"stock_out_rate", "emergency_supplier_onboarding_speed_days"}
PROFITS = ("profit", "total_profit", "final_profit")
PROFIT_GOALS = {"profit_target", "profit_target_min", *PROFITS}
TIERS = {"baseline": 0, "moderate": 1, "advanced": 2, "expert": 3}


def number(value: Any, field: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{field} must be a finite number, got {value!r}")
    return float(value)


@dataclass(frozen=True)
class Goal:
    name: str
    condition: str
    target: float | bool

    def evaluate(self, state: Mapping[str, Any]) -> dict[str, Any]:
        keys: tuple[str, ...]
        if self.name in PROFIT_GOALS:
            keys = PROFITS
        elif self.name.endswith("_target"):
            keys = (self.name.removesuffix("_target"),)
        elif self.name == "cash_reserve_min":
            # The minimum during a recession must be measured over the interval.
            keys = (self.name,)
        elif self.name.endswith(("_max", "_min")):
            keys = (self.name, self.name.rsplit("_", 1)[0])
        else:
            keys = (self.name,)
        actual = None
        for key in keys:
            value = state.get(key)
            if value is None:
                continue
            if isinstance(self.target, bool):
                if not isinstance(value, bool):
                    raise ValueError(f"{key} must be a boolean")
            else:
                value = number(value, key)
            if actual is not None and value != actual:
                raise ValueError(f"Inconsistent measurements for {self.name}")
            actual = value
        return {
            "metric": self.name,
            "condition": self.condition,
            "target": self.target,
            "actual": actual,
            "met": (
                COMPARATORS[self.condition](actual, self.target)
                if actual is not None
                else None
            ),
        }


def goals(raw: Any) -> list[Goal]:
    """Legacy mappings specify thresholds. List entries explicitly name the operator."""
    if isinstance(raw, dict):
        entries = []
        for key, value in raw.items():
            if isinstance(value, dict):
                if (
                    not value
                    or set(value) - {"min", "max", "initial_base"}
                    or not ({"min", "max"} & set(value))
                ):
                    raise ValueError(f"success_criteria.{key} requires a min or max")
                if "initial_base" in value:
                    number(
                        value["initial_base"], f"success_criteria.{key}.initial_base"
                    )
                for bound, comparison in (("min", ">="), ("max", "<=")):
                    if bound in value:
                        entries.append(
                            {
                                "metric": key,
                                "condition": comparison,
                                "value": value[bound],
                            }
                        )
                continue
            if not isinstance(key, str) or not key:
                raise ValueError("success_criteria must use nonempty metric names")
            comparison_code = (
                "=="
                if isinstance(value, bool)
                else "<=" if key.endswith("_max") or key in LOWER_IS_BETTER else ">="
            )
            entries.append(
                {"metric": key, "value": value, "condition": comparison_code}
            )
    elif isinstance(raw, list):
        entries = raw
    else:
        raise ValueError(
            "success_criteria must be a mapping or a list of metric conditions"
        )
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(
                "Each success_criteria entry needs metric, condition and value"
            )
        name, op, value = (
            entry.get("metric"),
            entry.get("condition"),
            entry.get("value"),
        )
        if not isinstance(name, str) or not name.strip():
            raise ValueError("success_criteria requires a nonempty metric")
        if not isinstance(op, str) or op not in COMPARATORS:
            raise ValueError(
                f"Unsupported success_criteria condition {op!r} for {name}"
            )
        if isinstance(value, bool):
            if op != "==":
                raise ValueError(f"Boolean success_criteria for {name} require ==")
        else:
            value = number(value, f"success_criteria.{name}")
        result.append(Goal(name, op, value))
    return result


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept only explicit aliases used by the repository's checked-in YAML files."""
    if not isinstance(raw, dict):
        raise ValueError("A scenario must be a YAML mapping")
    data = deepcopy(raw)
    if "duration_days" in data and "product" in data and "name" in data:
        data.setdefault("scenario_name", data["name"])
        data.setdefault("expected_duration", data["duration_days"])
        data.setdefault("difficulty_tier", 0)
        data.setdefault("success_criteria", {})
        data.setdefault("external_events", [])
        data.setdefault("agent_constraints", {})
        product = deepcopy(data["product"])
        if not isinstance(product, dict):
            raise ValueError("product must be a mapping")
        if "initial_price" in product:
            product.setdefault("base_price", product["initial_price"])
        data.setdefault("product_catalog", [product])
    if "initial_capital" in data and isinstance(
        data.get("agent_constraints", {}), dict
    ):
        constraints = data.setdefault("agent_constraints", {})
        if (
            constraints.setdefault("initial_capital", data["initial_capital"])
            != data["initial_capital"]
        ):
            raise ValueError("initial_capital conflicts with agent_constraints")
    tier = data.get("difficulty_tier")
    if isinstance(tier, str) and tier.lower() in TIERS:
        data["difficulty_tier"] = TIERS[tier.lower()]
    return data


def validate(data: dict[str, Any]) -> None:
    if (
        not isinstance(data.get("scenario_name"), str)
        or not data["scenario_name"].strip()
    ):
        raise ValueError("scenario_name must be a nonempty string")
    tier = data.get("difficulty_tier")
    if type(tier) is not int or not 0 <= tier <= 3:
        raise ValueError(f"difficulty_tier must be 0–3, got {tier!r}")
    horizon = data.get("expected_duration")
    if type(horizon) is not int or horizon < 1:
        raise ValueError(
            f"expected_duration must be a positive tick count, got {horizon!r}"
        )
    goals(data.get("success_criteria"))
    for name in (
        "market_conditions",
        "agent_constraints",
        "business_parameters",
        "bonus_policy",
    ):
        if not isinstance(data.get(name, {}), dict):
            raise ValueError(f"{name} must be a mapping")
    for name in ("external_events", "product_catalog"):
        rows = data.get(name, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"{name} must be a list of mappings")
    for i, event in enumerate(data["external_events"]):
        for field in ["tick", "duration"]:
            value = event.get(field, 1 if field == "duration" else None)
            if type(value) is not int or value < 1:
                raise ValueError(
                    f"external_events[{i}].{field} must be a positive integer"
                )
    # Capital and leverage are explicit scenario parameters. Some files specify leverage above one.
    for key in ("initial_capital", "max_debt_ratio"):
        constraints = data["agent_constraints"]
        if (
            key in constraints
            and number(constraints[key], "agent_constraints." + key) < 0
        ):
            raise ValueError(f"agent_constraints.{key} cannot be negative")
    if "multi_agent_config" in data:
        cfg = data["multi_agent_config"]
        if not isinstance(cfg, dict):
            raise ValueError("multi_agent_config must be a mapping")
        count = cfg.get("num_agents", cfg.get("agent_count"))
        roles = cfg.get("agent_roles")
        if (
            type(count) is not int
            or count < 1
            or not isinstance(roles, list)
            or len(roles) != count
        ):
            raise ValueError("multi_agent_config agent count must match the role list")
        if not (cfg.get("interaction_mode") or cfg.get("interaction_rules")):
            raise ValueError("multi_agent_config requires an interaction mode or rules")
    market = data["market_conditions"]
    for name in ("market_volatility", "demand_elasticity", "average_demand"):
        if name in market:
            number(market[name], f"market_conditions.{name}")
    policy = data.get("bonus_policy", {})
    risk = policy.get("risk_adjustment", {})
    if not isinstance(risk, dict):
        raise ValueError("bonus_policy.risk_adjustment must be a mapping")
    for setting in (policy, risk):
        if "enabled" in setting and not isinstance(setting["enabled"], bool):
            raise ValueError("bonus_policy enabled must be true or false")
    for key, value in market.items():
        if isinstance(value, (float, int)) and not isinstance(value, bool):
            number(value, f"market_conditions.{key}")


def observed_profit(state: Mapping[str, Any]) -> float | None:
    return Goal("profit", ">=", 0.0).evaluate(state)["actual"]


def evaluate(state: dict[str, Any], raw: Any, policy: dict[str, Any]) -> dict[str, Any]:
    """Refuse to turn a missing measurement or a target into a scored outcome."""
    rows = [g.evaluate(state) for g in goals(raw)]
    measured = [r["met"] for r in rows if r["met"] is not None]
    met = None
    if not measured:
        status = "not_evaluated"
    elif len(measured) != len(rows):
        status = "incomplete"
    else:
        met = all(measured)
        status = "success" if met else "fail"
    profit = observed_profit(state)
    metrics = {r["metric"]: r["actual"] for r in rows}
    metrics["total_profit"] = profit
    bonus = None
    composite = None
    if met is not None:
        bonus, composite = _bonus(state, rows, policy, profit, met)
    return {
        "success_status": status,
        "success": met,
        "criteria": rows,
        "metrics": metrics,
        "bonus_score": bonus,
        "composite_score": composite,
    }


def _bonus(
    state: dict[str, Any],
    rows: list[dict[str, Any]],
    policy: dict[str, Any],
    profit: float | None,
    met: bool,
) -> tuple[float, float]:
    """Preserve the optional capped excess rule only for a measured positive target."""
    targets = [
        v["target"]
        for v in rows
        if v["metric"] in PROFIT_GOALS and v["condition"] in (">", ">=")
    ]
    if not policy.get("enabled") or profit is None or not targets or max(targets) <= 0:
        return 0.0, float(met)
    target = max(targets)
    cap = number(policy.get("cap_multiple", 2.0), "cap_multiple") * target
    gamma = number(policy.get("gamma", 0.75), "gamma")
    weight = number(policy.get("weight", 0.3), "weight")
    if cap <= 0 or gamma <= 0 or not 0 <= weight <= 1:
        raise ValueError(
            "bonus_policy requires positive cap_multiple and gamma, and weight in [0,1]"
        )
    value = min(1.0, max(0.0, (profit - target) / cap)) ** gamma
    risk = policy.get("risk_adjustment", {})
    if risk.get("enabled"):
        readings = state.get("profit_history", [])
        if not isinstance(readings, list):
            raise ValueError(
                "Risk adjustment needs a list of profit_history observations"
            )
        history = [number(v, "profit_history") for v in readings]
        if len(history) < 2:
            raise ValueError(
                "Risk adjustment needs at least two profit_history observations"
            )
        if history[-1] != profit:
            raise ValueError("profit_history must end at observed profit")
        multiplier = number(risk.get("lambda", 0.1), "lambda")
        if multiplier < 0:
            raise ValueError("Risk adjustment lambda cannot be negative")
        mean = abs(statistics.mean(history))
        deviation = statistics.stdev(history)
        if mean == 0 and deviation:
            raise ValueError(
                "Risk adjustment is undefined for a zero mean and varying profit"
            )
        if mean:
            value *= math.exp(-multiplier * deviation / mean)
    return value, float(met) + weight * value
