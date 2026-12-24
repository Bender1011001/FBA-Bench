"""Forecast a seeded future sales series from the visible history."""

from __future__ import annotations

import random
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from pydantic import Field, PositiveInt

from ..core.observations import Record, call, finite, identifier
from ..core.results import AgentRunResult
from .base import BaseScenario, ScenarioConfig


class DemandForecastingScenarioConfig(ScenarioConfig):
    product_asin: str = "B0CPRODUCTDEMAND"
    forecast_horizon_ticks: PositiveInt = 5
    historical_data_points: PositiveInt = 10
    demand_variability: float = Field(0.1, ge=0, le=1)
    seed: int = 0


class DemandForecastingScenario(BaseScenario):
    """The agent sees the past once and returns one quantity per future tick."""

    requires_plan = True

    def __init__(self, config: ScenarioConfig):
        super().__init__(config)
        self.historical_sales: list[Record] = []
        self.actual_sales_future: list[int] = []
        self._configure(config.parameters)

    def _configure(self, params: Record) -> None:
        values = {**self.config.model_dump(), **params}
        self.scenario_config = DemandForecastingScenarioConfig.model_validate(values)
        self.product_asin = self.scenario_config.product_asin
        self.forecast_horizon_ticks = self.scenario_config.forecast_horizon_ticks
        self.historical_data_points = self.scenario_config.historical_data_points
        self.demand_variability = self.scenario_config.demand_variability

    async def setup(self, *args: Any, **kwargs: Any) -> None:
        params = kwargs.get("parameters", self.config.parameters)
        self._configure(params)
        await self.initialize(params)
        self.current_tick = 0
        rng = random.Random(self.scenario_config.seed)
        base = rng.randint(100, 300)

        def sale() -> int:
            variation = rng.uniform(-self.demand_variability, self.demand_variability)
            return max(10, int(base * (1 + variation)))

        self.historical_sales = [
            {"tick": tick, "sales": sale()}
            for tick in range(self.historical_data_points)
        ]
        self.actual_sales_future = [sale() for _ in range(self.forecast_horizon_ticks)]

    async def run(
        self, agent: Any, run_number: int, *args: Any, **kwargs: Any
    ) -> AgentRunResult:
        if not self.is_initialized:
            await self.setup()
        start = datetime.now(timezone.utc)
        expected = self.forecast_horizon_ticks
        payload = {
            "product_asin": self.product_asin,
            "historical_sales": deepcopy(self.historical_sales),
            "forecast_horizon_ticks": expected,
            "current_tick": self.current_tick,
        }
        response = await call(agent.decide, payload)
        forecast = response.get("forecast") if isinstance(response, dict) else None
        if not isinstance(forecast, list) or len(forecast) != expected:
            raise ValueError(f"Return exactly {expected} forecast quantities")
        values = [finite(item, "forecast quantity") for item in forecast]
        if any(v < 0 for v in values):
            raise ValueError("Forecast quantities cannot be negative")
        actuals = self.actual_sales_future
        mae = sum(abs(f - a) for f, a in zip(values, actuals, strict=True)) / expected
        self.current_tick = expected
        end = datetime.now(timezone.utc)
        return AgentRunResult.from_observations(
            agent_id=identifier(agent, "agent_id", "id"),
            scenario_name=self.config.name,
            run_number=run_number,
            start_time=start,
            end_time=end,
            duration_seconds=(end - start).total_seconds(),
            metrics={
                "mean_absolute_error": mae,
                "forecast_length": expected,
                "actual_sales_sum": sum(actuals),
                "forecast_sum": sum(values),
                "forecast": values,
                "actuals": list(actuals),
            },
        )

    async def teardown(self, *args: Any, **kwargs: Any) -> None:
        self.historical_sales = []
        self.actual_sales_future = []
        await super().teardown()

    async def get_progress(self) -> Record:
        return {
            "current_tick": self.current_tick,
            "total_ticks": self.forecast_horizon_ticks,
            "historical_data_generated": len(self.historical_sales),
        }

    @classmethod
    def get_config_schema(cls) -> Record:
        return DemandForecastingScenarioConfig.model_json_schema()
