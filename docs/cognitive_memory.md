# Long-Term Memory & Agent Modes

## Overview

FBA-Bench includes a built-in, LLM-driven **Long-Term Memory (LTM)** system designed for long-horizon runs: after each simulation day, agents can *choose what to remember* and *what to forget*.

Separately, agent runners support **behavior modes** like competition awareness (agents are explicitly told they are competing vs. not told).

## Production LTM: Per-Day Consolidation

The production path is implemented in:
- `src/agent_runners/long_term_memory.py` (memory store + reflection prompt + daily digest)
- `src/agent_runners/langchain_runner.py` and `src/agent_runners/crewai_runner.py` (LLM reflection + prompt injection)
- `src/agent_runners/agent_manager.py` (triggers consolidation for tick `T-1` at the start of tick `T`)

### How It Works (High-Level)

1. Each tick/day, the simulation emits events (sales, inventory updates, price changes, supply events, etc.).
2. The AgentManager buffers tick-scoped event summaries and the agent’s tool calls.
3. At the day boundary, the runner builds a compact **daily digest** (what happened + key metrics).
4. The runner asks an LLM to produce a strict JSON decision:
   - `promote`: short, durable memory items to store long-term
   - `forget`: ids to delete from long-term memory
5. The `LongTermMemoryStore` applies the promotion/forgetting decision and enforces a hard capacity cap.
6. On subsequent days, the top-N most important LTM items are injected into the agent’s prompt.

### Key Config Knobs (LangChain/CrewAI Runners)

- `long_term_memory_enabled`: enable per-day consolidation
- `long_term_memory_max_items`: hard cap on stored memories
- `long_term_memory_prompt_items`: how many items are injected into the daily prompt
- `long_term_memory_max_additions_per_day`: limit “promotion” per day
- `long_term_memory_max_forgets_per_day`: limit “forgetting” per day
- `long_term_memory_max_chars_per_item`: prevents oversized memories

## Agent Behavior Modes: Competition Awareness

Both `LangChainRunnerConfig` and `CrewAIRunnerConfig` support:
- `competition_awareness: "aware" | "unaware"`

In `aware` mode, the runner augments the system prompt to explicitly frame the task as a competitive, multi-agent setting (optimize *relative* performance and anticipate rivals). In `unaware` mode, that framing is omitted.

## Experimental memory suite

Run this check from a [development checkout](../DEV_SETUP.md). It starts no model or market simulator.

```sh
poetry run python scripts/recall_probe.py --check
```

A stateless actor records a receipt on tick one. Each subsequent tick advances the clock one hour. The actor looks for that receipt exactly once, after a delay of 1 to 48 hours. A new actor and store start each trial. The five conditions make 240 trials in total.

| Store | Successful lookups | Boundary |
|---|---:|---|
| Disabled | 0/48 | No receipt enters storage. |
| Eight short-term slots | 8/48 | The ninth write evicts the receipt. Lookups run before writes. |
| 64 short-term slots | 23/48 | The receipt expires at exactly 24 hours. |
| 64 slots with promotion | 48/48 | Every 12 hours, all eligible items move to long-term storage. |
| Long-term only | 48/48 | The receipt enters a 64-slot store with no expiry. |

[Read the ordered results](../experiments/recall.json) or add `--json`. These are deterministic boundary checks. Each delay is a different input. They say nothing about whether a language model benefits from memory. Studio and the daily agent loop above use separate code paths.

### Run a custom comparison

Start with [the probe](../scripts/recall_probe.py) and [the tests](../tests/unit/test_memory_experiment.py). The [runner](../src/memory_experiments/experiment_runner.py) accepts an event bus, a factory and a scoring callback.

- The factory receives an agent ID and a private copy of the condition. Return an actor with `async decide_action(observation, enforcer)`. Actions must be JSON values or expose `to_dict()`.
- `observation` contains `tick`, `trial_seed` and the caller's `scenario_config` label. Trial seeds start at `randomization_seed` or zero. Use an agent-local generator for any random decisions. A shared seed only controls inputs the caller actually generates from it.
- The scorer receives a trial record and its enforcer. Return a mapping with a finite numeric `overall_score`. Sync and async scorers work. The runner stops on any failed trial. Choose a fresh `experiment_id` for a new output folder. Turn off `save_detailed_logs` when event records should stay in memory.
- `experiment_results.json` records each seed, score and signed difference. `memory_impact_score` averages the condition means minus baseline in score units. Relative changes are null at a zero baseline. The summary lists the highest observed mean, including ties.
- Use `paired_inference=True` only for independent pairs with a suitable distribution of differences. That adds unadjusted two-sided paired t tests and intervals. A single pair or constant differences leave these fields empty. No post hoc power or causal interpretation is inferred.

The in-memory store matches text. Each event keeps its original ID. Reads rank unexpired matches after applying decay to a copy. Only returned rows receive an access count. The four local consolidation algorithms are available in the runner. External scoring requires a separately injected client and complete, unique scores between zero and one.
