# Features Overview

This page is the “map” of the major systems in FBA-Bench and where to find the implementation.

## Core Benchmark Modes

- Prompt Battery (`prompt`): fast, model-only evaluation (no tools/memory implied).
- Agentic Simulation (`agentic`): long-horizon, stateful simulation for full agent systems.

See: `docs/benchmark_philosophy.md`

## Simulation Fidelity

- World state + arbitration: `docs/simulation_services.md` (WorldStore)
- Market demand + sales processing: `docs/simulation_services.md` (MarketSimulationService)
- Supply chain disruptions + black swans: `docs/simulation_services.md` (SupplyChainService)
- Fees and unit economics: `docs/simulation_services.md` (FeeCalculationService)
- Trust/reputation signals: `docs/simulation_services.md` (TrustScoreService)

## Security & Adversarial Testing

- Red Team Gauntlet (adversarial injections + scoring): `docs/red_team_gauntlet.md`

## Memory & Agent Modes

- Per-day long-term memory consolidation + competition awareness modes: `docs/cognitive_memory.md`

## Consumers & Demand Modeling

- Utility-based autonomous shoppers: `docs/consumer_utility_model.md`

## Constraints & Fairness

- Token/cost/call budgets and enforcement: `docs/budget_constraints.md`

## Reproducibility

- Deterministic seeding + response caching + golden masters: `docs/reproducibility.md`
- Audit and replay (artifacts, playback paths, and audit layers): `docs/audit_and_replay.md`

## Extensibility

- Plugin framework (scenarios/agents/tools/metrics): `docs/plugin_framework.md`

## Scoring

- Multi-axis metrics suite (finance/ops/trust/stress/adversarial/cost): `docs/metrics_suite.md`

## Observability

- Logs, metrics, tracing, ClearML hooks: `docs/observability_stack.md`

## Learning / Research

- Learning modules and post-run analysis tooling: `docs/learning_systems.md`

## Store simulation and replay

- [Studio](STARTUP.md) runs the T2 market locally. Inspect a day, compare pricing rules or export the replay.
- The [published interface](https://fbabench.com/studio/) includes nine example runs. Change the price or stock target to calculate a new result in the browser. Import and export replays in JSON.
- The [run monitor](https://fbabench.com/monitor.html) shows the available model records separately.
