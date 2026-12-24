"""Build scenario variations without modifying the template or global RNG."""

from __future__ import annotations

import random
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List

import yaml

from .observations import number
from .scenario_framework import ScenarioConfig


class DynamicScenarioGenerator:
    """A seed fixes the sequence of generated variations for this instance."""

    def __init__(
        self, template_dir: str | Path | None = None, *, seed: int | None = None
    ):
        self.template_dir = (
            Path(template_dir)
            if template_dir is not None
            else Path(__file__).resolve().parent / "business_types"
        )
        self.rng = random.Random(seed)

    def generate_scenario(
        self, base_template_name: str, randomization_config: Dict[str, Any]
    ) -> ScenarioConfig:
        return self.generate_from_file(
            self.template_dir / f"{base_template_name}.yaml", randomization_config
        )

    def generate_from_file(self, path: Path, rules: Dict[str, Any]) -> ScenarioConfig:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            raise ValueError(f"Check the YAML in {path}: {error}") from error
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must contain a scenario mapping")
        result = self.randomize_parameters(raw, rules)
        result["scenario_name"] = (
            f"{result.get('scenario_name',result.get('name','DynamicScenario'))}_{self.rng.randint(1000,9999)}"
        )
        return ScenarioConfig(result)

    def randomize_parameters(
        self, parameter_set: Dict[str, Any], constraints: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Change only the requested parameters and retain all other values."""
        if not isinstance(parameter_set, dict) or not isinstance(constraints, dict):
            raise ValueError(
                "Parameter values and randomization rules must be mappings"
            )
        result = deepcopy(parameter_set)
        for name, rule in constraints.items():
            if name not in parameter_set:
                raise ValueError(f"Unknown scenario parameter {name!r}")
            value = parameter_set[name]
            if isinstance(rule, bool) and isinstance(value, bool):
                if rule and self.rng.random() < 0.5:
                    result[name] = not value
            elif not isinstance(rule, dict):
                raise ValueError(f"Use choices or a range to vary {name}")
            elif set(rule) == {"choices"}:
                choices = rule["choices"]
                if not isinstance(choices, list) or not choices:
                    raise ValueError(f"{name} needs a nonempty list of choices")
                result[name] = deepcopy(self.rng.choice(choices))
            elif set(rule) == {"range"}:
                bounds = rule["range"]
                if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                    raise ValueError(f"Use [minimum, maximum] for {name} range")
                low, high = bounds
                if number(low, name) > number(high, name):
                    raise ValueError(f"Reversed range for {name}")
                result[name] = (
                    self.rng.randint(low, high)
                    if type(low) is int and type(high) is int
                    else self.rng.uniform(low, high)
                )
            elif isinstance(value, dict):
                result[name] = self.randomize_parameters(value, rule)
            else:
                raise ValueError(f"Use one range or choices rule for {name}")
        return result

    def schedule_random_events(
        self, event_pool: List[Dict[str, Any]], timeline: int
    ) -> List[Dict[str, Any]]:
        """Draw a subset of independent event copies and place them within the horizon."""
        if type(timeline) is not int or timeline < 1:
            raise ValueError("timeline must be a positive number of ticks")
        if not event_pool:
            return []
        count = self.rng.randint(1, min(5, len(event_pool)))
        events = deepcopy(self.rng.sample(event_pool, count))
        for event in events:
            event["tick"] = self.rng.randint(1, timeline)
        return sorted(events, key=lambda e: e["tick"])

    def scale_difficulty(
        self, base_scenario_config: ScenarioConfig, target_tier: int
    ) -> ScenarioConfig:
        """
        Adjusts complexity based on target tier requirements.
        This modifies an existing ScenarioConfig instance.
        """
        # Load the base scenario's data
        if type(target_tier) is not int or not 0 <= target_tier <= 3:
            raise ValueError("target_tier must be 0–3")
        scenario_data = deepcopy(base_scenario_config.config_data)

        # Adjust general parameters
        scenario_data["difficulty_tier"] = target_tier
        if target_tier == 0:
            scenario_data["market_conditions"]["competition_levels"] = "low"
            scenario_data["agent_constraints"]["initial_capital"] = (
                scenario_data["agent_constraints"].get("initial_capital", 10000) * 2
            )
            scenario_data["external_events"] = []  # No disruptions
        elif target_tier == 1:
            scenario_data["market_conditions"]["competition_levels"] = "moderate"
            scenario_data["agent_constraints"]["max_debt_ratio"] = min(
                0.4, scenario_data["agent_constraints"].get("max_debt_ratio", 0.5)
            )
            # Up to two events from the original schedule
            scenario_data["external_events"] = self.schedule_random_events(
                scenario_data.get("external_events", []),
                scenario_data.get("expected_duration", 1),
            )[:2]
        elif target_tier == 2:
            scenario_data["market_conditions"]["competition_levels"] = "high"
            scenario_data["agent_constraints"]["max_debt_ratio"] = min(
                0.6, scenario_data["agent_constraints"].get("max_debt_ratio", 0.5)
            )
            # Up to three events from the original schedule
            scenario_data["external_events"] = self.schedule_random_events(
                scenario_data.get("external_events", []),
                scenario_data.get("expected_duration", 1),
            )[:3]
        elif target_tier == 3:
            scenario_data["market_conditions"]["competition_levels"] = "extreme"
            scenario_data["agent_constraints"]["initial_capital"] = (
                scenario_data["agent_constraints"].get("initial_capital", 10000) * 0.5
            )  # Less capital
            scenario_data["agent_constraints"]["information_asymmetry"] = True
            # Introduce more frequent/severe events
            base_events = scenario_data.get("external_events", [])

            # If no base events, create some default challenging events for tier 3
            if not base_events:
                base_events = [
                    {
                        "event_type": "market_crash",
                        "severity": "high",
                        "description": "Major market disruption affecting all sectors",
                    },
                    {
                        "event_type": "supply_shortage",
                        "severity": "medium",
                        "description": "Critical supply chain disruption",
                    },
                    {
                        "event_type": "competitor_entry",
                        "severity": "high",
                        "description": "Aggressive new competitor enters market",
                    },
                ]

            scenario_data["external_events"] = self.schedule_random_events(
                base_events,
                scenario_data.get("expected_duration", 1),
            )

        if "initial_capital" in scenario_data:
            scenario_data["initial_capital"] = scenario_data["agent_constraints"][
                "initial_capital"
            ]
        # Role counts and interaction rules form one contract in multi-agent scenarios.
        # Scaling market pressure must preserve the specified participants.
        return ScenarioConfig(scenario_data)

    def ensure_scenario_validity(self, generated_scenario: ScenarioConfig) -> bool:
        return generated_scenario.validate_scenario_consistency()
