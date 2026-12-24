"""Exercise price decisions against the market service for a fixed horizon."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fba_events.pricing import SetPriceCommand

from ..core.observations import Record, identifier
from .market_trial import Market, MarketOptions, MarketScenario, dollars


class PriceOptimizationScenario(MarketScenario):
    default_asin = "B0CPRODUCTOPT"

    async def measure(
        self, market: Market, options: MarketOptions, agent: Any
    ) -> Record:
        asin = options.product_asin
        for tick in range(1, self.duration_ticks + 1):
            await market.advance(tick)
            current = market.world.get_product_price(asin)
            if current is None:
                raise ValueError(f"Missing product price for {asin}")
            decision = await self.decision(
                agent,
                {
                    "current_product_price": str(current),
                    "product_asin": asin,
                    "current_tick": tick,
                    "sales_history": [dict(row) for row in self.receipts],
                },
            )
            if decision.get("new_price") is not None:
                proposed = dollars(decision["new_price"])
                await market.deliver(
                    SetPriceCommand(
                        event_id=uuid4().hex,
                        timestamp=datetime.now(timezone.utc),
                        agent_id=identifier(agent, "agent_id", "id"),
                        asin=asin,
                        new_price=proposed,
                        reason="Price optimization trial",
                    )
                )
                observed = market.world.get_product_price(asin)
                if observed is None or observed.cents != proposed.cents:
                    raise ValueError(
                        f"Market did not accept the proposed price for {asin} at tick {tick}"
                    )
            receipt = await market.sell(asin)
            self.receipts.append({"tick": tick, **receipt})
            self.current_tick = tick
        last = self.receipts[-1]
        return {
            "current_price_cents": last["price_cents"],
            "units_sold_this_tick": last["units_sold"],
            "revenue_this_tick_cents": last["revenue_cents"],
            "total_revenue_cents": sum(r["revenue_cents"] for r in self.receipts),
            "total_units_sold": sum(r["units_sold"] for r in self.receipts),
        }

    @classmethod
    def get_config_schema(cls) -> Record:
        return MarketOptions.model_json_schema()
