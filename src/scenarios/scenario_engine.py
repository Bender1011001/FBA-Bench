"""Offline schedule runner for the YAML scenarios in this package.

The engine delivers events to an optional observer and scores explicit readings.
Loading an agent configuration does not invoke a model or create a profit series.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from enum import Enum
from pathlib import Path
from typing import Any

from .observations import evaluate, goals, observed_profit
from .scenario_framework import ScenarioConfig


class ScenarioType(str, Enum):
    SINGLE_AGENT = "single_agent"
    MULTI_AGENT = "multi_agent"
    COMPLEX_DYNAMICS = "complex_dynamics"


class ScenarioComplexity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    EXTREME = "extreme"


class ScenarioOutcome(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    PARTIAL = "partial"
    TIMEOUT = "timeout"


Record = dict[str, Any]
Observation = Mapping[str, Any]
Step = Callable[[int, list[Record], Record], Observation | Awaitable[Observation]]


class ScenarioEngine:
    """Run an event schedule and evaluate a supplied final snapshot."""

    def __init__(self) -> None:
        self.current_scenario: ScenarioConfig | None = None
        self.environment: Record | None = None
        self.agents: Record = {}
        self.current_tick = 0
        self._active = False

    def load_scenario(self, scenario_file_path: str) -> ScenarioConfig:
        if self._active:
            raise RuntimeError("Cannot load another scenario during an active run")
        path = Path(scenario_file_path)
        # Earlier examples referred to scenarios/... relative to the source root.
        if not path.exists() and path.parts[:1] == ("scenarios",):
            path = Path(__file__).resolve().parent.joinpath(*path.parts[1:])
        candidate = ScenarioConfig.from_yaml(str(path))
        self.current_scenario = candidate
        self.environment = None
        self.agents = {}
        self.current_tick = 0
        return candidate

    def initialize_scenario_environment(self, config: ScenarioConfig) -> Record:
        if not config or not config.validate_scenario_consistency():
            raise ValueError("Provide a valid ScenarioConfig before initialization")
        data = config.config_data
        business = data.get("business_parameters", {})
        categories = business.get("product_categories", [])
        complexity = business.get("supply_chain_complexity", "medium_sku")
        if isinstance(complexity, list):
            complexity = complexity[0] if complexity else "medium_sku"
        # Keep supplied products intact. Explicitly requested templates are
        # generated once for the whole category list, never once per product.
        products = (
            config.define_product_catalog(categories, complexity)
            if data.get("product_catalog")
            else []
        )
        self.environment = {
            "market_conditions": config.generate_market_conditions(
                data.get("scenario_type", "default")
            ),
            "products": products,
            "supplier_catalog": deepcopy(data.get("supplier_catalog", [])),
            "constraints": config.configure_agent_constraints(data["difficulty_tier"]),
        }
        return deepcopy(self.environment)

    def inject_scenario_events(
        self, current_tick: int, event_schedule: list[Record]
    ) -> list[Record]:
        """Each event appears once at its start tick. Consumers own their copies."""
        return [deepcopy(e) for e in event_schedule if e["tick"] == current_tick]

    def track_scenario_progress(self, agents: Any, objectives: Any) -> Record:
        """Compare a flat snapshot against goals without fabricating missing values."""
        state = agents if isinstance(agents, Mapping) else {}
        rows = [g.evaluate(state) for g in goals(objectives)]
        return {
            "simulation_tick": self.current_tick,
            "objectives_met_count": sum(r["met"] is True for r in rows),
            "objectives_observed_count": sum(r["met"] is not None for r in rows),
            "total_objectives": len(rows),
        }

    def analyze_scenario_results(self, final_state: Record, objectives: Any) -> Record:
        data = self.current_scenario.config_data if self.current_scenario else {}
        return {
            "scenario_name": data.get("scenario_name", "Unnamed"),
            "tier": data.get("difficulty_tier"),
            **evaluate(final_state, objectives, data.get("bonus_policy", {})),
        }

    async def run_simulation(
        self, scenario_file: str, agent_models: Record, *, step: Step | None = None
    ) -> Record:
        """Replay each tick with an optional sync or async measurement callback.

        The callback receives (tick, events, agents) and returns the current
        snapshot. A missing final reading stays missing. An empty agent mapping
        with no callback produces a schedule preview, never a scored run.
        """
        if self._active:
            raise RuntimeError("Use a separate ScenarioEngine for concurrent runs")
        if agent_models and step is None:
            raise ValueError(
                "Pass a step callback to run agents, or pass {} for a schedule preview"
            )
        config = self.load_scenario(scenario_file)
        self.initialize_scenario_environment(config)
        self._active = True
        try:
            self.agents = dict(agent_models)
            return await self._replay(config, step)
        finally:
            self._active = False

    async def _replay(self, config: ScenarioConfig, step: Step | None) -> Record:
        data = deepcopy(config.config_data)
        horizon = data["expected_duration"]
        schedule = data["external_events"]
        timeline: dict[int, list[Record]] = {}
        future = []
        for event in schedule:
            if event["tick"] > horizon:
                future.append(deepcopy(event))
            else:
                timeline.setdefault(event["tick"], []).append(event)
        warnings = []
        if data.get("deterministic_profit_shaping"):
            warnings.append(
                "Ignored deterministic_profit_shaping. Profit must come from a measurement."
            )
        if future:
            warnings.append(
                f"{len(future)} events start outside the {horizon}-tick horizon."
            )

        events = []
        state: Record = {}
        history = []
        for tick in range(1, horizon + 1):
            self.current_tick = tick
            active = self.inject_scenario_events(tick, timeline.get(tick, []))
            events.extend(active)
            if step is None:
                continue
            value = step(tick, deepcopy(active), self.agents)
            observed = await value if inspect.isawaitable(value) else value
            if not isinstance(observed, Mapping):
                raise ValueError(
                    f"step must return a measurement mapping at tick {tick}"
                )
            state = deepcopy(dict(observed))
            if "profit_history" in state:
                raise ValueError(
                    "Return profit per tick. The engine records profit_history."
                )
            profit = observed_profit(state)
            if profit is not None:
                history.append(profit)
        if len(history) == horizon:
            state["profit_history"] = history

        result = {
            "scenario_name": data["scenario_name"],
            "tier": data["difficulty_tier"],
            **evaluate(state, data["success_criteria"], data.get("bonus_policy", {})),
        }
        result.update(
            mode="observations" if step is not None else "schedule",
            simulation_duration=horizon,
            events=events,
            outside_horizon=future,
            warnings=warnings,
            final_state=state,
        )
        return result
