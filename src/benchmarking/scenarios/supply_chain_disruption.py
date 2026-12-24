"""Measure inventory, orders and unfilled demand through a supply disruption."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import Field, PositiveInt

from fba_events.supplier import PlaceOrderCommand

from ..core.observations import Record, identifier
from .base import ScenarioConfig
from .market_trial import Market, MarketOptions, MarketScenario, dollars


class SupplyChainDisruptionConfig(ScenarioConfig):
    """Supply settings are accepted at the top level or under parameters."""

    product_asin: str = "B0CSUPPLYCHAIN"
    initial_inventory: int = Field(1000, ge=0)
    disruption_magnitude: float = Field(0.5, ge=0, le=1)
    disruption_duration_ticks: PositiveInt = 3
    disruption_start_tick: PositiveInt = 2
    demand_per_tick: int = Field(100, ge=0)


class SupplyChainDisruptionScenario(MarketScenario):
    default_asin = "B0CSUPPLYCHAIN"

    def options(self) -> MarketOptions:
        config = SupplyChainDisruptionConfig.model_validate(
            {**self.config.model_dump(), **self.parameters}
        )
        self.scenario_config = config
        return MarketOptions.model_validate({**config.model_dump(), **self.parameters})

    async def measure(
        self, market: Market, options: MarketOptions, agent: Any
    ) -> Record:
        supply = market.supply
        if supply is None:
            raise ValueError(
                "Supply a running supply_chain_service or use parameters.market=local"
            )
        config = self.scenario_config
        asin = options.product_asin
        start = config.disruption_start_tick
        stop = start + config.disruption_duration_ticks
        for tick in range(1, self.duration_ticks + 1):
            active = config.disruption_magnitude > 0 and start <= tick < stop
            supply.set_disruption(
                active=active,
                lead_time_increase=(
                    config.disruption_duration_ticks
                    if active and config.disruption_magnitude
                    else 0
                ),
                fulfillment_rate=1 - config.disruption_magnitude if active else 1,
            )
            previous = market.world.get_product_inventory_quantity(asin)
            await market.advance(tick)
            if supply.get_current_tick() != tick:
                raise ValueError("Supply clock did not advance")
            quantity = market.world.get_product_inventory_quantity(asin)
            decision = await self.decision(
                agent,
                {
                    "product_asin": asin,
                    "current_inventory": quantity,
                    "estimated_demand": options.demand_per_tick,
                    "tick": tick,
                    "disruption_active": active,
                },
            )
            order = decision.get("order_quantity", 0)
            if type(order) is not int or order < 0:
                raise ValueError("Return a nonnegative integer order_quantity")
            if order:
                order_id = uuid4().hex
                await market.deliver(
                    PlaceOrderCommand(
                        event_id=order_id,
                        timestamp=datetime.now(timezone.utc),
                        supplier_id=decision.get("supplier_id", "default"),
                        agent_id=identifier(agent, "agent_id", "id"),
                        asin=asin,
                        quantity=order,
                        max_price=dollars(
                            decision.get(
                                "max_unit_price", options.initial_product_price
                            )
                        ),
                        reason="Replenish stock",
                    )
                )
                if not any(
                    entry["order_id"] == order_id
                    for entry in supply.get_pending_orders()
                ):
                    raise ValueError("Supply service did not schedule the order")
            sale = await market.sell(asin)
            unmet = sale["units_demanded"] - sale["units_sold"]
            self.receipts.append(
                {
                    "tick": tick,
                    "disruption_active": active,
                    "units_delivered": quantity - previous,
                    "units_ordered": order,
                    "unmet_demand": unmet,
                    "unfilled_value_cents": unmet * sale["price_cents"],
                    **sale,
                }
            )
            self.current_tick = tick
        last = self.receipts[-1]
        return {
            "current_inventory": last["inventory_after"],
            "units_sold_this_tick": last["units_sold"],
            "unmet_demand_this_tick": last["unmet_demand"],
            "total_units_delivered": sum(r["units_delivered"] for r in self.receipts),
            "total_units_sold": sum(r["units_sold"] for r in self.receipts),
            "total_unmet_demand": sum(r["unmet_demand"] for r in self.receipts),
            "unfilled_value_cents": sum(
                r["unfilled_value_cents"] for r in self.receipts
            ),
            "is_disruption_active": last["disruption_active"],
            "stockout": last["inventory_after"] == 0,
        }

    @classmethod
    def get_config_schema(cls) -> Record:
        return SupplyChainDisruptionConfig.model_json_schema()
