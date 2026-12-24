"""
Base classes for all scenario types in the FBA-Bench benchmarking framework.

This module defines the abstract base `BaseScenario` class that all specific
scenario implementations must inherit from. It also includes the `ScenarioConfig`
dataclass for configuring scenarios.
"""

import abc
from copy import deepcopy
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from ..agents.base import BaseAgent
from ..core.observations import identifier, observe_ticks
from ..core.results import (
    AgentRunResult,
    MetricResult,
)  # Scenarios produce AgentRunResults


from pydantic import BaseModel, Field


class ScenarioConfig(BaseModel):
    """Scenario identity, horizon, and parameters passed to each agent."""

    name: str
    description: str
    domain: str
    duration_ticks: int
    parameters: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    # Optional/legacy fields used by parts of the engine/UI
    id: Optional[str] = None
    priority: int = 1

    model_config = {"extra": "allow"}

    def ensure_id(self) -> str:
        """Return a stable id, generating one if absent."""
        if not self.id or not isinstance(self.id, str) or not self.id.strip():
            # Keep the generated ID stable for the lifetime of this config.
            base = (self.name or "scenario").strip().lower().replace(" ", "_")
            self.id = f"{base}-{uuid.uuid4().hex[:8]}"
        return self.id

    def model_dump(self, **kwargs) -> Dict[str, Any]:
        """Compatibility shim for Pydantic v2."""
        return super().model_dump(**kwargs)


@dataclass
class ScenarioResult:
    """Result of a scenario run.

    This dataclass is intentionally flexible to satisfy both legacy and unit-test shapes:
    - metrics may be either a list[MetricResult] or a dict[str, Any]
    - optional 'message', 'start_time', and 'end_time' fields are accepted
    - agent_results defaults to an empty list
    """

    scenario_name: str
    scenario_id: Optional[str] = ""
    success: bool = True
    duration_seconds: float = 0.0
    agent_results: List[AgentRunResult] = field(default_factory=list)
    metrics: Union[List[MetricResult], Dict[str, Any]] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    # Additional fields expected by some tests
    message: str = ""
    start_time: Optional[Any] = None
    end_time: Optional[Any] = None

    def __post_init__(self) -> None:
        # If scenario_id not provided, derive from name
        if not self.scenario_id:
            base = self.scenario_name or "scenario"
            self.scenario_id = f"{base}-auto"

    def get_agent_results(self, agent_id: str) -> List[AgentRunResult]:
        """
        Get results for a specific agent from this scenario.

        Args:
            agent_id: ID of the agent to retrieve results for

        Returns:
            List of AgentRunResult objects for the specified agent
        """
        return [result for result in self.agent_results if result.agent_id == agent_id]


class BaseScenario(abc.ABC):
    """
    Base class for all benchmark scenarios.

    Implement update_tick to apply the agents' actions, and
    evaluate_agent_performance to report the resulting measurements.
    """

    def __init__(self, config: ScenarioConfig):
        """
        Initialize the scenario.

        Args:
            config: Scenario configuration.
        """
        self.config = config
        # Ensure we always have a usable scenario identifier
        self.scenario_id = (
            config.ensure_id()
            if hasattr(config, "ensure_id")
            else (getattr(config, "id", None) or getattr(config, "name", "scenario"))
        )
        # Common state containers used by compatibility shims
        self.is_initialized: bool = False
        self.global_state: Dict[str, Any] = {}
        self.parameters: Dict[str, Any] = {}
        self.agent_states: Dict[str, Dict[str, Any]] = {}
        self.results: List[Dict[str, Any]] = []
        # Compatibility flags/counters exposed in tests
        self.is_setup: bool = False
        self.current_tick: int = 0
        # Execution history tracking for compatibility with some test expectations
        self.execution_history: List[Dict[str, Any]] = []
        # Expose duration_ticks at instance level for convenience in tests/templates
        try:
            self.duration_ticks: int = int(getattr(config, "duration_ticks", 0))
        except Exception:
            self.duration_ticks = 0

    # ---- Legacy-compatible hooks (to support super().initialize/setup_for_agent/update_tick/evaluate_agent_performance) ----

    async def initialize(self, parameters: Dict[str, Any]) -> None:
        """
        Legacy-compatible initialize hook.
        Default behavior sets parameters and marks initialized. Subclasses may override and call super().
        """
        self.parameters = dict(parameters or {})
        if "global_state" not in self.__dict__:
            self.global_state = {}
        if "agent_states" not in self.__dict__:
            self.agent_states = {}
        self.is_initialized = True

    async def setup_for_agent(self, agent_id: str) -> None:
        """
        Legacy-compatible per-agent setup hook. Subclasses may override and call super().
        """
        self.agent_states.setdefault(str(agent_id), {})
        self.is_setup = True

    async def update_tick(
        self, tick: int, state: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Legacy-compatible tick update hook. Subclasses may override and call super().
        """
        if not isinstance(tick, int) or tick < 1:
            raise ValueError("invalid tick")
        # Invalid state: must be a mapping-like or object with attributes (e.g., SimulationState)
        if state is None or (
            not isinstance(state, dict) and not hasattr(state, "__dict__")
        ):
            raise ValueError("invalid state")
        if isinstance(self.global_state, dict):
            # Track a simple milestone for visibility
            self.global_state["last_tick"] = tick
            self.current_tick = int(tick)
            if tick % 10 == 0:
                self.global_state["milestone"] = tick
        self.results.append(
            {"tick": tick, "timestamp": datetime.now(timezone.utc).isoformat()}
        )

    async def evaluate_agent_performance(self, agent_id: str) -> Dict[str, Any]:
        """
        Legacy-compatible performance evaluation hook. Subclasses may override and call super().
        Returns an empty metrics dict by default.
        """
        return {}

    def validate(self) -> List[str]:
        """
        Validate scenario configuration and domain parameters.
        Calls optional _validate_domain_parameters if present on subclass.
        """
        errors: List[str] = []
        try:
            # Ensure parameters are available even before initialize()
            if not self.parameters and hasattr(self.config, "parameters"):
                try:
                    self.parameters = dict(getattr(self.config, "parameters", {}) or {})
                except Exception:
                    self.parameters = {}
            if not getattr(self.config, "name", ""):
                errors.append("Scenario name is required")
            if (
                not isinstance(getattr(self.config, "duration_ticks", 0), int)
                or self.config.duration_ticks <= 0
            ):
                errors.append("duration_ticks must be a positive integer")
            # Domain-specific validation
            vfn = getattr(self, "_validate_domain_parameters", None)
            if vfn and callable(vfn):
                more = vfn()  # pylint: disable=not-callable
                if isinstance(more, list):
                    errors.extend(more)
        except Exception as e:
            errors.append(f"validation_error: {e}")
        return errors

    async def setup(self, *args, **kwargs) -> None:
        """
        Asynchronously set up the scenario, loading any necessary data or initial states.

        Default behavior:
        - Delegates to initialize(parameters) for legacy subclasses.
        """
        params = kwargs.get("parameters", {}) or {}
        await self.initialize(params)

    async def run(
        self, agent: BaseAgent, run_number: int, *args, **kwargs
    ) -> AgentRunResult:
        """Run this agent for the configured horizon and preserve measured metrics."""
        start = datetime.now(timezone.utc)
        if not self.is_initialized:
            await self.setup(
                parameters=deepcopy(self.parameters or self.config.parameters)
            )
        agent_id = identifier(agent, "agent_id", "id")

        def progress(tick: int) -> None:
            self.current_tick = tick

        result = await observe_ticks(
            self, {agent_id: agent}, start=False, on_tick=progress
        )
        entry = result["agent_results"][agent_id]
        end = datetime.now(timezone.utc)
        return AgentRunResult.from_observations(
            agent_id=agent_id,
            scenario_name=self.config.name,
            run_number=run_number,
            start_time=start,
            end_time=end,
            duration_seconds=(end - start).total_seconds(),
            metrics=entry["metrics"],
            errors=[],
            success=True,
        )

    async def teardown(self, *args, **kwargs) -> None:
        """Release scenario state before an independent run."""
        self.global_state.clear()
        self.agent_states.clear()
        self.parameters = {}
        self.results.clear()
        self.execution_history.clear()
        self.is_initialized = False
        self.is_setup = False
        self.current_tick = 0

    async def get_progress(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "initialized": self.is_initialized,
            "completed_ticks": self.current_tick,
        }


class ScenarioTemplate(BaseScenario):
    """
    Backwards-compat alias base used by scenario templates.

    Concrete templates may override additional validation hooks. This class does not
    add new abstract methods beyond BaseScenario to keep requirements minimal.
    """


__all__ = [
    "ScenarioConfig",
    "ScenarioResult",
    "BaseScenario",
    "ScenarioTemplate",
]
