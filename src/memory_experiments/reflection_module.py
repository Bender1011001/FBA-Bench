"""
Reflection Module

Handles daily memory consolidation and sorting, determining which memories
get promoted from short-term to long-term storage using various algorithms.
It also includes an advanced structured reflection system for cognitive analysis.
"""

import json
import logging
import math
import random
import statistics  # For calculating averages in quality metrics
import uuid
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from fba_events.bus import EventBus, get_event_bus
from llm_interface.contract import BaseLLMClient  # Added import for BaseLLMClient

from .dual_memory_manager import DualMemoryManager, MemoryEvent, utc
from .memory_config import ConsolidationAlgorithm, MemoryConfig

logger = logging.getLogger(__name__)


class ReflectionTrigger(Enum):
    """Types of reflection triggers for structured reflection loops."""

    PERIODIC = "periodic"
    EVENT_DRIVEN = "event_driven"
    PERFORMANCE_THRESHOLD = "performance_threshold"


@dataclass
class ReflectionInsight:
    """A structured insight generated from reflection analysis."""

    category: str  # e.g., "strategy", "performance", "behavior", "environment"
    title: str
    description: str
    evidence: List[str]  # Supporting evidence from analysis
    confidence: Optional[float]  # None for descriptive records
    actionability: Optional[float]  # None without a measured intervention
    priority: str = "medium"  # "low", "medium", "high", "critical"
    suggested_actions: List[str] = field(default_factory=list)
    insight_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PolicyAdjustment:
    """A policy adjustment recommendation from reflection."""

    adjustment_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    policy_area: str = field(
        default=""
    )  # e.g., "pricing", "inventory", "marketing", "risk"
    current_parameters: Dict[str, Any] = field(default_factory=dict)
    recommended_parameters: Dict[str, Any] = field(default_factory=dict)
    rationale: str = field(default="")
    expected_impact: Dict[str, float] = field(default_factory=dict)
    confidence: float = field(default=0.0)
    implementation_urgency: str = (
        "next_cycle"  # "immediate", "within_day", "within_week", "next_cycle"
    )
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StructuredReflectionResult:
    """Comprehensive result from structured reflection process."""

    # Use defaults for all fields that appear after a defaulted field to satisfy dataclass ordering rules
    reflection_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    agent_id: str = ""
    trigger_type: ReflectionTrigger = ReflectionTrigger.PERIODIC
    reflection_timestamp: datetime = field(default_factory=datetime.now)
    analysis_period_start: datetime = field(default_factory=datetime.now)
    analysis_period_end: datetime = field(default_factory=datetime.now)

    # Analysis results
    decisions_analyzed: int = 0
    events_processed: int = 0
    performance_metrics: Dict[str, float] = field(
        default_factory=dict
    )  # Ensure default

    # Generated insights
    insights: List[ReflectionInsight] = field(default_factory=list)
    critical_insights_count: int = 0

    # Policy recommendations
    policy_adjustments: List[PolicyAdjustment] = field(default_factory=list)
    high_priority_adjustments: int = 0

    # Reflection quality metrics
    analysis_depth_score: Optional[float] = None
    insight_novelty_score: Optional[float] = None
    actionability_score: Optional[float] = None
    analysis: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["insights"] = [insight.to_dict() for insight in self.insights]
        data["policy_adjustments"] = [adj.to_dict() for adj in self.policy_adjustments]
        return data


@dataclass
class ConsolidationResult:
    """Results from a memory consolidation process."""

    memories_considered: int
    memories_promoted: int
    memories_discarded: int
    algorithm_used: str
    consolidation_time: datetime = field(default_factory=datetime.now)
    quality_metrics: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ConsolidationAlgorithmBase(ABC):
    """Abstract base class for memory consolidation algorithms."""

    @abstractmethod
    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """
        Score memories for consolidation priority.

        Args:
            memories: List of candidate memories for consolidation
            config: Memory configuration

        Returns:
            Dict mapping memory event_id to consolidation score (0.0 to 1.0)
        """

    @abstractmethod
    def get_algorithm_name(self) -> str:
        """Get the name of this consolidation algorithm."""


class ImportanceScoreAlgorithm(ConsolidationAlgorithmBase):
    """Consolidation based on memory importance scores."""

    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """Score memories based on their importance scores and configurable weights."""
        scores: Dict[str, float] = {}
        current_time = (
            utc(current_time)
            if current_time is not None
            else datetime.now(timezone.utc)
        )

        for memory in memories:
            base_score = memory.importance_score

            # Boost score based on access frequency (configurable weight)
            access_boost_factor = config.consolidation_weights.get(
                "access_frequency_boost", 0.05
            )
            access_boost = min(
                config.consolidation_weights.get("max_access_boost", 0.3),
                memory.access_count * access_boost_factor,
            )

            # Boost score for recent access (configurable weight and decay)
            recency_boost = 0.0
            if memory.last_accessed:
                hours_since_access = (
                    current_time - utc(memory.last_accessed)
                ).total_seconds() / 3600
                recency_decay_hours = config.consolidation_weights.get(
                    "recency_decay_hours", 24
                )
                if hours_since_access < recency_decay_hours:
                    recency_boost_factor = config.consolidation_weights.get(
                        "recency_boost_factor", 0.2
                    )
                    recency_boost = recency_boost_factor * (
                        1 - hours_since_access / recency_decay_hours
                    )

            # Domain-specific adjustments (configurable weights from config)
            domain_multiplier = config.consolidation_weights.get(
                "domain_multipliers", {}
            ).get(memory.domain, 1.0)

            final_score = min(
                1.0, (base_score + access_boost + recency_boost) * domain_multiplier
            )
            scores[memory.event_id] = final_score

        return scores

    def get_algorithm_name(self) -> str:
        return "importance_score"


class RecencyFrequencyAlgorithm(ConsolidationAlgorithmBase):
    """Consolidation based on recency and frequency of access."""

    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """Score memories using recency-frequency analysis and configurable parameters."""
        scores: Dict[str, float] = {}
        current_time = (
            utc(current_time)
            if current_time is not None
            else datetime.now(timezone.utc)
        )

        if not memories:
            return scores

        max_access_count = max(1, max(m.access_count for m in memories))

        for memory in memories:
            # Frequency component (configurable weight)
            frequency_weight = config.consolidation_weights.get("frequency_weight", 0.5)
            frequency_score = min(
                frequency_weight,
                memory.access_count / max_access_count * frequency_weight,
            )

            # Recency component (configurable weight and decay)
            recency_weight = config.consolidation_weights.get("recency_weight", 0.5)
            recency_decay_days = config.consolidation_weights.get(
                "recency_decay_days", 7
            )
            recency_score = 0.0
            if memory.last_accessed:
                hours_since_access = (
                    current_time - utc(memory.last_accessed)
                ).total_seconds() / 3600
                if hours_since_access < recency_decay_days * 24:
                    recency_score = max(
                        0.0,
                        recency_weight
                        * (1 - hours_since_access / (recency_decay_days * 24)),
                    )

            scores[memory.event_id] = frequency_score + recency_score

        return scores

    def get_algorithm_name(self) -> str:
        return "recency_frequency"


class StrategicValueAlgorithm(ConsolidationAlgorithmBase):
    """Consolidation based on strategic business value and configurable weights."""

    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """Score memories based on strategic business importance and configurable parameters."""
        scores: Dict[str, float] = {}
        current_time = (
            utc(current_time)
            if current_time is not None
            else datetime.now(timezone.utc)
        )

        # Strategic event type weights (configurable from config)
        strategic_event_weights = config.consolidation_weights.get(
            "strategic_event_type_weights",
            {
                "SaleOccurred": 0.7,
                "CompetitorPriceUpdated": 0.8,
                "ProductPriceUpdated": 0.6,
                "BudgetWarning": 0.9,
                "BudgetExceeded": 1.0,
                "DemandOscillationEvent": 0.8,
                "FeeHikeEvent": 0.7,
                "ReviewBombEvent": 0.9,
                "ListingHijackEvent": 1.0,
            },
        )

        # Domain strategic importance (configurable from config)
        domain_strategic_weights = config.consolidation_weights.get(
            "domain_strategic_weights",
            {
                "strategy": 1.0,
                "pricing": 0.9,
                "competitors": 0.8,
                "sales": 0.7,
                "operations": 0.6,
            },
        )

        for memory in memories:
            base_weight = strategic_event_weights.get(memory.event_type, 0.3)

            # Adjust for memory age (configurable penalty)
            age_days = (current_time - utc(memory.timestamp)).days
            age_penalty_per_day = config.consolidation_weights.get(
                "age_penalty_per_day", 0.1
            )
            age_penalty = max(0.0, 1.0 - age_days * age_penalty_per_day)

            # Adjust for domain strategic importance
            domain_weight = domain_strategic_weights.get(memory.domain, 0.5)

            scores[memory.event_id] = base_weight * age_penalty * domain_weight

        return scores

    def get_algorithm_name(self) -> str:
        return "strategic_value"


class RandomSelectionAlgorithm(ConsolidationAlgorithmBase):
    """Random consolidation for baseline experiments."""

    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """Assign random scores for baseline comparison."""
        scores: Dict[str, float] = {}
        rng = random.Random(
            config.randomization_seed
        )  # Use config seed for reproducibility
        for memory in memories:
            scores[memory.event_id] = rng.random()

        return scores

    def get_algorithm_name(self) -> str:
        return "random_selection"


class LLMReflectionAlgorithm(ConsolidationAlgorithmBase):
    """LLM-based reflection for intelligent memory consolidation."""

    def __init__(
        self, llm_client: BaseLLMClient
    ):  # Made llm_client a required dependency
        if llm_client is None:
            raise ValueError(
                "LLM client must be provided for LLMReflectionAlgorithm."
            )  # Explicit error instead of silent fallback
        self.llm_client = llm_client
        # Define a flexible prompt template with placeholders
        self.prompt_template = """
You are an advanced cognitive reflection module for an FBA agent. Your task is to review a list of recent memories (events) and assess their strategic importance for long-term retention.

For each memory, provide a strategic importance score between 0.0 (not important) and 1.0 (critically important).

Consider the following criteria for importance:
- **Impact on long-term business goals:** Does this memory influence strategic decisions, market positioning, or sustained profitability?
- **Novelty/Surprise:** Was this an unexpected event or observation that changes the agent's understanding of the environment?
- **Actionability:** Does this memory directly inform potential future actions or prevent past mistakes?
- **Recurrence:** Is this a pattern or trend that the agent should learn from?
- **Severity/Magnitude:** For negative events, how significant was the impact?

Your output should be a JSON array of objects, each with the `event_id` of the memory and its `strategic_score`.

---

MEMORIES FOR REFLECTION:
{memories_json}

---

Provide your response as a JSON array ONLY:
[
    {{
        "event_id": "...",
        "strategic_score": 0.X
    }},
    ...
]
"""

    async def score_memories(
        self,
        memories: List[MemoryEvent],
        config: MemoryConfig,
        current_time: Optional[datetime] = None,
    ) -> Dict[str, float]:
        """Score memories using LLM-based reflection."""

        memory_summaries = []
        for memory in memories:
            memory_summaries.append(
                {
                    "event_id": memory.event_id,
                    "timestamp": memory.timestamp.isoformat(),
                    "content": memory.content,
                    "domain": memory.domain,
                    "event_type": memory.event_type,
                }
            )

        memories_json = json.dumps(memory_summaries, indent=2)
        full_prompt = self.prompt_template.format(
            memories_json=memories_json
        )  # Use templating

        # The injected client owns its model and generation settings. Never
        # replace an invalid observation with a different scoring algorithm.
        response = await self.llm_client.generate_response(prompt=full_prompt)
        try:
            rows = json.loads(response["choices"][0]["message"]["content"])
        except (KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
            raise ValueError("Expected a JSON array of memory scores") from exc
        ids = {m.event_id for m in memories}
        if not isinstance(rows, list) or len(rows) != len(memories):
            raise ValueError("Expected one score per memory")
        scores: Dict[str, float] = {}
        for item in rows:
            if not isinstance(item, dict):
                raise ValueError("Expected a score object with event_id")
            key = item.get("event_id")
            score = item.get("strategic_score")
            if not isinstance(key, str) or key not in ids or key in scores:
                raise ValueError("Unknown or duplicate event_id in memory scores")
            if (
                isinstance(score, bool)
                or not isinstance(score, (float, int))
                or not 0 <= score <= 1
            ):
                raise ValueError(f"Expected a score in [0, 1] for {key}")
            scores[key] = float(score)
        return scores

    def get_algorithm_name(self) -> str:
        return "llm_reflection"


class ReflectionModule:
    """
    Daily reflection and memory consolidation system.

    Analyzes short-term memories and determines which should be promoted
    to long-term storage using configurable consolidation algorithms.
    It orchestrates the consolidation process and tracks its effectiveness.
    """

    def __init__(
        self,
        memory_manager: DualMemoryManager,
        config: MemoryConfig,
        llm_client: Optional[BaseLLMClient] = None,
    ):  # Added LLM client as optional dependency
        self.memory_manager = memory_manager
        self.config = config
        self.agent_id = memory_manager.agent_id
        self.llm_client = llm_client

        # Initialize consolidation algorithms, passing LLM client if available and needed
        self.algorithms: Dict[ConsolidationAlgorithm, ConsolidationAlgorithmBase] = {
            ConsolidationAlgorithm.IMPORTANCE_SCORE: ImportanceScoreAlgorithm(),
            ConsolidationAlgorithm.RECENCY_FREQUENCY: RecencyFrequencyAlgorithm(),
            ConsolidationAlgorithm.STRATEGIC_VALUE: StrategicValueAlgorithm(),
            ConsolidationAlgorithm.RANDOM_SELECTION: RandomSelectionAlgorithm(),
        }
        if llm_client is not None:
            self.algorithms[ConsolidationAlgorithm.LLM_REFLECTION] = (
                LLMReflectionAlgorithm(llm_client)
            )
        if config.consolidation_algorithm not in self.algorithms:
            raise ValueError(
                "Choose a local consolidation algorithm or inject a client explicitly"
            )

        # Reflection statistics
        self.reflection_history: List[ConsolidationResult] = []
        self.total_reflections = 0

        logger.info(f"ReflectionModule initialized for agent {self.agent_id}")

    async def perform_reflection(
        self, current_time: Optional[datetime] = None
    ) -> ConsolidationResult:
        """
        Perform a comprehensive reflection and memory consolidation cycle.

        Args:
            current_time: Current simulation time (defaults to now).

        Returns:
            ConsolidationResult with details about the consolidation process.
        """
        current_time = (
            utc(current_time) if current_time is not None else self.memory_manager.now()
        )

        logger.info(
            f"Starting memory consolidation for agent {self.agent_id} at {current_time}"
        )

        candidate_memories = await self.memory_manager.get_memories_for_promotion(
            current_time
        )

        if not candidate_memories:
            logger.info(
                "No memories available for consolidation. Skipping consolidation."
            )
            self.memory_manager.last_reflection_time = current_time
            return ConsolidationResult(
                memories_considered=0,
                memories_promoted=0,
                memories_discarded=0,
                consolidation_time=current_time,
                algorithm_used=self.config.consolidation_algorithm.value,
                quality_metrics={},
            )

        algorithm = self.algorithms.get(self.config.consolidation_algorithm)
        if not algorithm:
            raise ValueError(
                f"Unavailable consolidation algorithm {self.config.consolidation_algorithm}"
            )

        # An expired entry cannot return to service through promotion.
        eligible = [
            m
            for m in candidate_memories
            if not self._should_discard_memory(m, current_time)
        ]
        memory_scores = (
            (await algorithm.score_memories(eligible, self.config, current_time))
            if eligible
            else {}
        )
        memories_to_promote = await self._select_memories_for_promotion(
            eligible, memory_scores
        )
        if not await self.memory_manager.promote_memories(
            memories_to_promote, current_time
        ):
            raise RuntimeError("Memory promotion did not complete")
        eligible_ids = {m.event_id for m in eligible}
        memories_to_discard = [
            m for m in candidate_memories if m.event_id not in eligible_ids
        ]

        if memories_to_discard:
            memory_ids_to_discard = [m.event_id for m in memories_to_discard]
            await self.memory_manager.short_term_store.remove(memory_ids_to_discard)
            logger.debug(
                f"Removed {len(memory_ids_to_discard)} old memories from short-term store"
            )

        quality_metrics = await self._calculate_quality_metrics(
            eligible, memories_to_promote, memory_scores
        )

        result = ConsolidationResult(
            memories_considered=len(candidate_memories),
            memories_promoted=len(memories_to_promote),
            memories_discarded=len(memories_to_discard),
            consolidation_time=current_time,
            algorithm_used=algorithm.get_algorithm_name(),
            quality_metrics=quality_metrics,
        )

        self.reflection_history.append(result)
        self.total_reflections += 1
        self.memory_manager.last_reflection_time = (
            current_time  # Update manager's reflection time
        )

        logger.info(
            f"Consolidation completed: {result.memories_promoted} promoted, {result.memories_discarded} discarded. Algorithm: {result.algorithm_used}"
        )

        return result

    async def _select_memories_for_promotion(
        self, candidate_memories: List[MemoryEvent], memory_scores: Dict[str, float]
    ) -> List[MemoryEvent]:
        """Select memories for promotion based on scores, capacity, and configurable thresholds."""

        scored_memories = [
            (memory, memory_scores.get(memory.event_id, 0.0))
            for memory in candidate_memories
        ]
        scored_memories.sort(
            key=lambda x: x[1], reverse=True
        )  # Sort by score, highest first

        total_candidates = len(candidate_memories)

        # Determine max promotions based on consolidation percentage
        consolidation_percentage = self.config.consolidation_percentage
        max_promotions_by_percentage = int(total_candidates * consolidation_percentage)

        # Check long-term memory capacity
        current_long_term_size = await self.memory_manager.long_term_store.size()
        available_capacity = max(
            0, self.config.long_term_capacity - current_long_term_size
        )

        # Final limit on promotions: Minimum of percentage-based and available capacity
        max_promotions = min(max_promotions_by_percentage, available_capacity)

        promotion_threshold = (
            self.config.promotion_score_threshold
        )  # Configurable threshold

        memories_to_promote: List[MemoryEvent] = []
        for memory, score in scored_memories:
            if len(memories_to_promote) >= max_promotions:
                break  # Capacity reached
            if score >= promotion_threshold:  # Only promote if score meets threshold
                memories_to_promote.append(memory)

        return memories_to_promote

    def _should_discard_memory(
        self, memory: MemoryEvent, current_time: datetime
    ) -> bool:
        """Determine if a memory should be discarded from short-term storage based on config."""

        # Check if memory has exceeded short-term retention period
        age = current_time - utc(memory.timestamp)
        max_age = timedelta(days=self.config.short_term_retention_days)
        if self.config.short_term_retention_days > 0 and age >= max_age:
            return True

        # Check if memory has low importance and hasn't been accessed (configurable thresholds)
        low_importance_threshold = self.config.discard_low_importance_threshold
        if (
            memory.importance_score < low_importance_threshold
            and memory.access_count == 0
        ):
            return True

        # Add other potential discard criteria based on configuration
        return False

    async def _calculate_quality_metrics(
        self,
        candidate_memories: List[MemoryEvent],
        promoted_memories: List[MemoryEvent],
        memory_scores: Dict[str, float],
    ) -> Dict[str, float]:
        """Calculate quality metrics for the consolidation process."""
        if not candidate_memories:
            return {
                "promotion_rate": 0.0,
                "avg_promoted_score": 0.0,
                "avg_candidate_score": 0.0,
                "score_selectivity": 0.0,
                "domain_diversity": 0.0,
                "event_type_diversity": 0.0,
            }

        promotion_rate = len(promoted_memories) / len(candidate_memories)

        promoted_scores = [
            memory_scores.get(memory.event_id, 0.0) for memory in promoted_memories
        ]
        avg_promoted_score = (
            statistics.mean(promoted_scores) if promoted_scores else 0.0
        )

        all_scores = [
            memory_scores.get(memory.event_id, 0.0) for memory in candidate_memories
        ]
        avg_candidate_score = statistics.mean(all_scores) if all_scores else 0.0

        score_selectivity = avg_promoted_score - avg_candidate_score

        promoted_domains = set(memory.domain for memory in promoted_memories)
        domain_diversity = len(promoted_domains) / max(
            1, len(self.config.memory_domains)
        )  # Avoid ZeroDivisionError

        promoted_event_types = set(memory.event_type for memory in promoted_memories)
        event_type_diversity = len(
            promoted_event_types
        )  # Can normalize against total possible event types if known

        return {
            "promotion_rate": promotion_rate,
            "avg_promoted_score": avg_promoted_score,
            "avg_candidate_score": avg_candidate_score,
            "score_selectivity": score_selectivity,
            "domain_diversity": domain_diversity,
            "event_type_diversity": event_type_diversity,
        }

    def get_reflection_statistics(self) -> Dict[str, Any]:
        """Get comprehensive statistics about reflection history."""
        if not self.reflection_history:
            return {
                "total_reflections": 0,
                "avg_promotion_rate": 0.0,
                "avg_quality_score": 0.0,
                "total_memories_considered": 0,
                "total_memories_promoted": 0,
                "reflection_history": [],
            }

        total_considered = sum(r.memories_considered for r in self.reflection_history)
        total_promoted = sum(r.memories_promoted for r in self.reflection_history)
        avg_promotion_rate = total_promoted / max(1, total_considered)

        quality_scores_list = []
        for result in self.reflection_history:
            if result.quality_metrics:
                quality_scores_list.append(
                    result.quality_metrics.get("score_selectivity", 0.0)
                    * self.config.reflection_quality_weights.get(
                        "score_selectivity", 0.4
                    )
                    + result.quality_metrics.get("domain_diversity", 0.0)
                    * self.config.reflection_quality_weights.get(
                        "domain_diversity", 0.3
                    )
                    + result.quality_metrics.get("avg_promoted_score", 0.0)
                    * self.config.reflection_quality_weights.get(
                        "avg_promoted_score", 0.3
                    )
                )

        avg_quality_score = (
            statistics.mean(quality_scores_list) if quality_scores_list else 0.0
        )

        return {
            "total_reflections": self.total_reflections,
            "avg_promotion_rate": avg_promotion_rate,
            "avg_quality_score": avg_quality_score,
            "total_memories_considered": total_considered,
            "total_memories_promoted": total_promoted,
            "reflection_history": [
                result.to_dict()
                for result in self.reflection_history[
                    -self.config.reflection_history_size :
                ]
            ],  # Configurable history size
        }

    async def set_consolidation_algorithm(self, algorithm: ConsolidationAlgorithm):
        """Change the consolidation algorithm for future reflections."""
        if algorithm == ConsolidationAlgorithm.LLM_REFLECTION and not self.llm_client:
            raise ValueError(
                "Cannot set LLM_REFLECTION algorithm: LLM client not provided to ReflectionModule."
            )

        if algorithm in self.algorithms:
            self.config.consolidation_algorithm = algorithm
            logger.info(f"Consolidation algorithm changed to {algorithm.value}")
        else:
            raise ValueError(f"Unknown consolidation algorithm: {algorithm}")

    def clear_reflection_history(self):
        """Clear reflection history for fresh experiments."""
        self.reflection_history.clear()
        self.total_reflections = 0
        logger.info("Reflection history cleared")


class ReflectionComponent:
    """Describe observed decisions without assigning causes, confidence or policy gains.

    Callers supply one window of events and decisions at a time. Scored
    decisions require an explicit boolean outcome. Performance comparisons
    require two consecutive, finite observations from the same agent.
    """

    def __init__(
        self,
        agent_id: str,
        memory_manager: DualMemoryManager,
        config: MemoryConfig,
        event_bus: EventBus,
    ):
        self.agent_id = agent_id
        self.memory_manager = memory_manager
        self.config = config
        self.event_bus = event_bus
        self.reflection_history: List[StructuredReflectionResult] = []
        self.last_reflection_time: Optional[datetime] = None

    def get_reflection_status(self) -> Dict[str, Any]:
        return {
            "total_reflections": len(self.reflection_history),
            "last_reflection_time": (
                self.last_reflection_time.isoformat()
                if self.last_reflection_time
                else None
            ),
        }

    async def perform_structured_reflection(
        self,
        trigger_type: ReflectionTrigger,
        current_time: datetime,
        sim_events: List[Dict[str, Any]],
        agent_decisions: List[Dict[str, Any]],
        current_performance: Dict[str, float],
    ) -> StructuredReflectionResult:
        """
        Performs a comprehensive structured reflection cycle.
        """
        now = utc(current_time)
        start = self.last_reflection_time or now - timedelta(
            hours=self.config.reflection_frequency_hours
        )
        if now < start:
            raise ValueError("Reflection time cannot precede the previous window")
        analysis = await self._analyze_recent_decisions(
            agent_decisions, current_performance
        )
        insights = await self._generate_insights(analysis, sim_events, now)
        result = StructuredReflectionResult(
            agent_id=self.agent_id,
            trigger_type=trigger_type,
            reflection_timestamp=now,
            analysis_period_start=start,
            analysis_period_end=now,
            decisions_analyzed=len(agent_decisions),
            events_processed=len(sim_events),
            performance_metrics=dict(current_performance),
            analysis=analysis,
            insights=insights,
            critical_insights_count=sum(i.priority == "critical" for i in insights),
        )
        self.reflection_history.append(result)
        self.last_reflection_time = now
        return result

    async def _analyze_recent_decisions(
        self,
        agent_decisions: List[Dict[str, Any]],
        current_performance: Dict[str, float],
    ) -> Dict[str, Any]:
        previous = (
            self.reflection_history[-1].performance_metrics.get("overall_score")
            if self.reflection_history
            else None
        )
        current = current_performance.get("overall_score")
        if current is not None and (
            isinstance(current, bool) or not math.isfinite(current)
        ):
            raise ValueError("overall_score must be a finite number")
        trend = "unknown"
        if current is not None and previous is not None:
            trend = (
                "improving"
                if current > previous
                else "declining" if current < previous else "stable"
            )

        by_type: Dict[str, List[Dict[str, Any]]] = {}
        for decision in agent_decisions:
            by_type.setdefault(
                str(decision.get("type", "unknown_decision")), []
            ).append(decision)
        summaries: Dict[str, Dict[str, Any]] = {}
        passed = 0
        scored = 0
        for name, rows in by_type.items():
            outcomes = [
                r["success"] for r in rows if isinstance(r.get("success"), bool)
            ]
            values = [
                r["impact_score"]
                for r in rows
                if type(r.get("impact_score")) in (int, float)
                and math.isfinite(r["impact_score"])
            ]
            passed += sum(outcomes)
            scored += len(outcomes)
            summaries[name] = {
                "total_decisions": len(rows),
                "scored": len(outcomes),
                "unscored": len(rows) - len(outcomes),
                "failures": len(outcomes) - sum(outcomes),
                "success_rate": sum(outcomes) / len(outcomes) if outcomes else None,
                "average_impact_score": statistics.mean(values) if values else None,
            }

        return {
            "decisions_analyzed": len(agent_decisions),
            "performance_patterns": {
                "trend": trend,
                "previous_score": previous,
                "current_score": current,
            },
            "decision_effectiveness": summaries,
            "failure_analysis": {
                "total_failures": scored - passed,
                "failure_rate": (scored - passed) / scored if scored else None,
            },
            "success_factors": {
                "total_successes": passed,
                "success_rate": passed / scored if scored else None,
            },
            "recommendations": [],
        }

    async def _generate_insights(
        self,
        analysis_results: Dict[str, Any],
        sim_events: List[Dict[str, Any]],
        current_time: datetime,
    ) -> List[ReflectionInsight]:
        insights = []

        def note(
            category: str, title: str, detail: str, priority: str = "medium"
        ) -> None:
            insights.append(
                ReflectionInsight(
                    category=category,
                    title=title,
                    description=detail,
                    evidence=[detail],
                    confidence=None,
                    actionability=None,
                    priority=priority,
                    created_at=current_time,
                )
            )

        count = sum(event.get("event_type") == "BudgetExceeded" for event in sim_events)
        if count:
            note(
                "environment",
                "Budget exceeded",
                f"The window contains {count} BudgetExceeded events.",
                "critical",
            )
        pattern = analysis_results.get("performance_patterns", {})
        if pattern.get("trend") == "declining":
            note(
                "performance",
                "Lower score than the previous window",
                f"The overall score changed from {pattern['previous_score']} to {pattern['current_score']}.",
            )
        for name, row in analysis_results.get("decision_effectiveness", {}).items():
            if row.get("failures"):
                note(
                    "behavior",
                    f"Failed decisions for {name}",
                    f"{row['failures']} of {row['scored']} scored decisions failed. {row['unscored']} had no recorded outcome.",
                )
        return insights


class StructuredReflectionLoop:  # Old class name, now an alias/wrapper for ReflectionComponent
    """
    DEPRECATED: This class is now a compatibility wrapper for ReflectionComponent.
    Please use `ReflectionComponent` directly.
    """

    def __init__(
        self,
        agent_id: str,
        memory_manager: DualMemoryManager,
        config: MemoryConfig,
        event_bus: Optional[EventBus] = None,
    ):
        logger.warning(
            "StructuredReflectionLoop is deprecated and instantiates ReflectionComponent. "
            "Please update imports to use `ReflectionComponent` directly."
        )
        # Instantiate ReflectionComponent and proxy its methods
        self._component = ReflectionComponent(
            agent_id, memory_manager, config, event_bus or get_event_bus()
        )

        # Directly expose methods that were previously on StructuredReflectionLoop
        self.trigger_reflection = self._component.perform_structured_reflection

        # Expose relevant attributes for compatibility, if any were accessed directly
        self.reflection_history = self._component.reflection_history

    @property
    def last_reflection_time(self) -> Optional[datetime]:
        return self._component.last_reflection_time

    def get_reflection_status(self) -> Dict[str, Any]:
        return {
            "deprecated_wrapper_status": "using_reflection_component",
            **self._component.get_reflection_status(),
        }

    async def analyze_recent_decisions(
        self, event_history: List[Dict[str, Any]], outcomes: Dict[str, Any]
    ) -> Dict[str, Any]:
        return await self._component._analyze_recent_decisions(event_history, outcomes)

    async def generate_insights(
        self, analysis_results: Dict[str, Any]
    ) -> List[ReflectionInsight]:
        return await self._component._generate_insights(
            analysis_results, [], self._component.memory_manager.now()
        )
