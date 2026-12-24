"""Opt-in in-memory services and measured receipts for a single market trial."""

from __future__ import annotations

import asyncio
from abc import abstractmethod
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from fba_events.bus import InMemoryEventBus
from fba_events.time_events import TickEvent
from money import Money
from pydantic import BaseModel, ConfigDict, Field
from services.market_simulator import MarketSimulationService
from services.marketing_service import MarketingService
from services.supply_chain_service import SupplyChainService
from services.world_store import WorldStore

from ..core.observations import Record, call, identifier
from ..core.results import AgentRunResult
from .base import BaseScenario, ScenarioConfig


def dollars(value: Any) -> Money:
    """Reject invalid amounts instead of relying on a zero-valued conversion."""
    if isinstance(value, Money):
        if value.cents <= 0:
            raise ValueError("Amount must be positive")
        return value
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Supply a positive dollar amount") from exc
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Supply a positive dollar amount")
    result = Money.from_dollars(str(amount))
    if result.cents <= 0 or amount != Decimal(result.cents) / 100:
        raise ValueError("Supply an exact positive number of cents")
    return result


class MarketOptions(BaseModel):
    """Common options under ScenarioConfig.parameters."""

    model_config = ConfigDict(allow_inf_nan=False)
    product_asin: str = Field(min_length=1)
    initial_inventory: int = Field(1000, ge=0)
    initial_product_price: Decimal = Field(Decimal("25.00"), gt=0, decimal_places=2)
    demand_per_tick: int = Field(100, ge=0)
    demand_elasticity: float = Field(1.5, ge=0)
    seed: int = 0


@dataclass
class Market:
    bus: InMemoryEventBus
    world: WorldStore
    simulator: MarketSimulationService
    ads: MarketingService | None = None
    supply: SupplyChainService | None = None

    async def deliver(self, event: Any) -> None:
        await self.bus.publish(event)
        await self.settle()

    async def settle(self) -> None:
        await asyncio.wait_for(self.bus.wait_until_idle(), timeout=5)

    async def advance(self, tick: int) -> None:
        await self.deliver(
            TickEvent(
                event_id=uuid4().hex,
                timestamp=datetime.now(timezone.utc),
                tick_number=tick,
            )
        )

    async def sell(self, asin: str) -> Record:
        result = await self.simulator.process_for_asin(asin)
        await self.settle()
        if (
            not isinstance(result, dict)
            or result.get("skipped") is not False
            or result.get("asin") != asin
        ):
            raise ValueError(f"Market did not return a sale receipt for {asin}")
        for key in (
            "units_demanded",
            "units_sold",
            "inventory_before",
            "inventory_after",
            "price_cents",
            "revenue_cents",
        ):
            if type(result.get(key)) is not int or result[key] < 0:
                raise ValueError(f"Expected nonnegative integer {key} for {asin}")
        sold = result["units_sold"]
        if (
            sold > result["units_demanded"]
            or result["inventory_before"] - sold != result["inventory_after"]
        ):
            raise ValueError(f"Sales and inventory disagree for {asin}")
        if self.world.get_product_inventory_quantity(asin) != result["inventory_after"]:
            raise ValueError(f"World inventory did not settle for {asin}")
        if sold * result["price_cents"] != result["revenue_cents"]:
            raise ValueError(f"Sales and revenue disagree for {asin}")
        return result


@asynccontextmanager
async def local_market(options: MarketOptions) -> AsyncIterator[Market]:
    """Create and close a fresh product world without touching the global event bus."""
    bus = InMemoryEventBus()
    world = WorldStore(event_bus=bus)
    simulator = MarketSimulationService(
        world_store=world,
        event_bus=bus,
        base_demand=options.demand_per_tick,
        demand_elasticity=options.demand_elasticity,
    )
    ads = MarketingService(world_store=world, event_bus=bus)
    supply = SupplyChainService(world_store=world, event_bus=bus, seed=options.seed)
    async with AsyncExitStack() as stack:
        await bus.start()
        stack.push_async_callback(bus.stop)
        await world.start()
        stack.push_async_callback(world.stop)
        await ads.start()
        stack.push_async_callback(ads.stop)
        await supply.start()
        stack.push_async_callback(supply.stop)
        yield Market(bus, world, simulator, ads, supply)


@asynccontextmanager
async def open_market(
    options: MarketOptions, mode: str | None, services: Record
) -> AsyncIterator[Market]:
    """Caller-supplied services must already be running and remain caller-owned."""
    inputs = ("event_bus", "world_store", "market_simulator")
    if mode == "local":
        if any(
            services.get(k) is not None
            for k in (*inputs, "supply_chain_service", "marketing_service")
        ):
            raise ValueError("Choose a local market or supply live service instances")
        async with local_market(options) as market:
            yield market
        return
    if mode is not None:
        raise ValueError("Unknown market. Set parameters.market to local")
    if not all(services.get(k) is not None for k in inputs):
        raise ValueError(
            "Set parameters.market to local or supply event_bus, world_store and market_simulator"
        )
    yield Market(
        services["event_bus"],
        services["world_store"],
        services["market_simulator"],
        services.get("marketing_service"),
        services.get("supply_chain_service"),
    )


class MarketScenario(BaseScenario):
    """Each config run owns a full horizon. The caller owns its agent."""

    uses_market = True
    requires_plan = True
    initial_price = "25.00"
    default_asin = ""

    def __init__(self, config: ScenarioConfig | Record):
        if isinstance(config, dict):
            values = {
                "name": type(self).__name__,
                "description": "",
                "domain": "retail",
                "duration_ticks": 1,
                **config,
            }
            config = ScenarioConfig(**values)
        super().__init__(config)
        self.parameters = dict(config.parameters)
        self.receipts: list[Record] = []

    async def setup(self, *args: Any, **kwargs: Any) -> None:
        await self.initialize(kwargs.get("parameters", self.config.parameters))
        self.receipts = []
        self.current_tick = 0

    def options(self) -> MarketOptions:
        return MarketOptions.model_validate(
            {
                "product_asin": self.default_asin,
                "initial_product_price": self.initial_price,
                **self.parameters,
            }
        )

    async def run(
        self, agent: Any, run_number: int, *args: Any, **kwargs: Any
    ) -> AgentRunResult:
        if not self.is_initialized:
            await self.setup()
        if not callable(getattr(agent, "decide", None)):
            raise ValueError("This market scenario requires agent.decide(observation)")
        if self.duration_ticks < 1:
            raise ValueError("Use a positive duration_ticks")
        aid = identifier(agent, "agent_id", "id")
        self.receipts = []
        start = datetime.now(timezone.utc)
        options = self.options()
        asin = options.product_asin
        async with open_market(
            options, self.parameters.get("market"), kwargs
        ) as market:
            await market.settle()
            if market.world.get_product_state(asin) is None:
                market.world.initialize_product(
                    asin,
                    dollars(options.initial_product_price),
                    initial_inventory=options.initial_inventory,
                )
            measurements = await self.measure(market, options, agent)
        end = datetime.now(timezone.utc)
        return AgentRunResult.from_observations(
            agent_id=aid,
            scenario_name=self.config.name,
            run_number=run_number,
            start_time=start,
            end_time=end,
            duration_seconds=(end - start).total_seconds(),
            metrics={**measurements, "receipts": list(self.receipts)},
        )

    async def decision(self, agent: Any, payload: Record) -> Record:
        result = await call(agent.decide, payload)
        if not isinstance(result, dict):
            raise ValueError("Return a decision mapping or an empty mapping to hold")
        return result

    @abstractmethod
    async def measure(
        self, market: Market, options: MarketOptions, agent: Any
    ) -> Record: ...

    async def teardown(self, *args: Any, **kwargs: Any) -> None:
        self.receipts = []
        await super().teardown()

    async def get_progress(self) -> Record:
        return {
            "current_tick": self.current_tick,
            "total_ticks": self.duration_ticks,
            "last_receipt": dict(self.receipts[-1]) if self.receipts else None,
        }
