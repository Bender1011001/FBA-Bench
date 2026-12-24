"""Measure one campaign using its own delivery events and settled product sales."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fba_events.marketing import AdSpendEvent, RunMarketingCampaignCommand
from pydantic import Field

from ..core.observations import Record, identifier
from .market_trial import Market, MarketOptions, MarketScenario, dollars


class CampaignOptions(MarketOptions):
    campaign_budget: float = Field(1000.0, gt=0)
    campaign_duration_ticks: int = Field(10, gt=0)
    target_audience: str = "all"


class MarketingCampaignScenario(MarketScenario):
    default_asin = "ASIN-MKT-001"
    initial_price = "19.99"

    def options(self) -> CampaignOptions:
        return CampaignOptions.model_validate(
            {**super().options().model_dump(), **self.parameters}
        )

    async def measure(
        self, market: Market, options: MarketOptions, agent: Any
    ) -> Record:
        if not isinstance(options, CampaignOptions) or market.ads is None:
            raise ValueError(
                "Supply a running marketing_service or use parameters.market=local"
            )
        asin = options.product_asin
        decision = await self.decision(
            agent,
            {
                "current_campaign_state": await self.get_progress(),
                "asin": asin,
                "budget": options.campaign_budget,
                "target_audience": options.target_audience,
            },
        )
        budget = dollars(decision.get("budget", options.campaign_budget))
        days = decision.get("duration_days", options.campaign_duration_ticks)
        if type(days) is not int or days < 1:
            raise ValueError("Use a positive integer duration_days")
        if budget.cents > dollars(options.campaign_budget).cents:
            raise ValueError("Campaign exceeds the configured budget")
        if budget.cents < days:
            raise ValueError("The daily budget must cover at least one cent")
        campaign = uuid4().hex
        command = RunMarketingCampaignCommand(
            event_id=campaign,
            timestamp=datetime.now(timezone.utc),
            campaign_type=decision.get("campaign_type", "ppc"),
            budget=budget,
            duration_days=days,
        )
        # The service reads these optional routing fields on the command.
        setattr(command, "agent_id", identifier(agent, "agent_id", "id"))
        setattr(command, "asin", asin)

        charges: dict[str, int] = {}

        async def collect(event: AdSpendEvent) -> None:
            if event.asin == asin and event.campaign_id == campaign:
                charges[event.event_id] = event.spend.cents

        handle = await market.bus.subscribe(AdSpendEvent, collect)
        try:
            await market.deliver(command)
            spent = 0
            for tick in range(1, self.duration_ticks + 1):
                await market.advance(tick)
                total = sum(charges.values())
                if tick <= days and total <= spent:
                    raise ValueError(
                        f"No ad spend event for this campaign at tick {tick}"
                    )
                if total > budget.cents:
                    raise ValueError("Recorded spend exceeded the campaign budget")
                receipt = await market.sell(asin)
                self.receipts.append(
                    {"tick": tick, **receipt, "ad_spend_cents": total - spent}
                )
                self.current_tick = tick
                spent = total
        finally:
            await market.bus.unsubscribe(handle)
        revenue = sum(r["revenue_cents"] for r in self.receipts)
        return {
            "ad_spend_cents": spent,
            "revenue_cents": revenue,
            "acos": spent / revenue if revenue else None,
            "roas": revenue / spent if spent else None,
            "tick": self.current_tick,
            "campaign_active": self.current_tick < days,
        }

    @classmethod
    def get_config_schema(cls) -> Record:
        return CampaignOptions.model_json_schema()
