# Memory and episode analysis

Two questions have different tests. Can a store return a receipt after time has passed? Do the supplied results change across episodes?

## Test delayed retrieval

Run `poetry run python scripts/recall_probe.py --check` to replay 240 synthetic trials. Five conditions cover delays of 1 to 48 simulated hours. A fresh actor and store start every trial, so this measures retention within a trial. The [memory experiment](cognitive_memory.md) describes the controls and results.

## Compare recorded episodes

Follow [the three-episode example](scenarios_system.md) to score supplied outcomes and inspect each criterion. The [analysis script](../src/benchmarking/integration/analyze_gpt5_learning.py) reports the success rate, profit series and slope. If market share or satisfaction is missing it gives the observation count for that metric. An increase in profit can come from a different market, a different policy or chance.

To study learning, record the state that carries across episodes. Compare against a reset condition on matched market seeds. Keep the scoring rule fixed and account for failed runs. The offline example deliberately supplies its observations and makes no inference about learning.

## Code map

- [Episodic learning](../src/learning/episodic_learning.py) stores episode experience.
- [Curriculum learning](../src/learning/curriculum_learning.py) implements task progression.
- [Meta-learning](../src/learning/meta_learning.py) and [reinforcement learning](../src/learning/reinforcement_learning.py) contain separate experimental components.
- [Outcome analysis](../src/services/outcome_analysis_service.py) summarizes simulation events.

These components require explicit integration into a runner. Selecting an episode count in the offline replay does not train an agent.
