"""Scenario input validation, catalog construction and step execution."""

from __future__ import annotations

import inspect
from copy import deepcopy
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import yaml

from reproducibility.deterministic_rng import DeterministicRNG
from .observations import normalize, validate, number


def _get_scenario_rng() -> Optional[DeterministicRNG]:
    # The RNG service owns the per-seed cache. A second cache would survive reset().
    try:
        return DeterministicRNG.for_component("scenario_framework")
    except ValueError:
        return None


class ScenarioValidator:
    """Handles validation logic for scenario configurations."""

    @staticmethod
    def validate_initial_config(config_data: Dict[str, Any]) -> None:
        required_keys = [
            "scenario_name",
            "difficulty_tier",
            "expected_duration",
            "success_criteria",
            "market_conditions",
            "external_events",
            "agent_constraints",
        ]
        for key in required_keys:
            if key not in config_data:
                raise ValueError(f"Missing required key in scenario config: {key}")

    @staticmethod
    def validate_consistency(config_data: Dict[str, Any]) -> bool:
        try:
            data = normalize(config_data)
            ScenarioValidator.validate_initial_config(data)
            validate(data)
        except (TypeError, ValueError):
            return False
        return True


class ScenarioGenerator:
    """Handles generation of dynamic content for scenarios."""

    @staticmethod
    def generate_market_conditions(
        config_data: Dict[str, Any], scenario_type: str
    ) -> Dict[str, Any]:
        market_params = config_data.get("market_conditions", {}).copy()

        # Apply scenario-specific logic
        if scenario_type == "boom_and_bust":
            market_params.update(
                {"economic_cycle": "recession_recovery", "market_volatility": "high"}
            )
        elif scenario_type == "hyper_competitive":
            market_params.update(
                {"competition_level": "intense", "market_saturation": "high"}
            )
        else:
            market_params.update(
                {"economic_cycle": "stable", "competition_level": "moderate"}
            )

        return market_params

    @staticmethod
    def calculate_event_timing(event: Dict[str, Any], timeline: int) -> int:
        """Calculate event timing with deterministic randomness."""
        scenario_rng = _get_scenario_rng()
        if "timing_preference" in event:
            pref = event["timing_preference"]
            if pref == "early":
                if scenario_rng:
                    return scenario_rng.randint(1, max(1, timeline // 3))
                else:
                    return max(1, timeline // 6)  # Deterministic fallback
            elif pref == "late":
                if scenario_rng:
                    return scenario_rng.randint(max(1, 2 * timeline // 3), timeline)
                else:
                    return max(1, 5 * timeline // 6)  # Deterministic fallback
        if scenario_rng:
            return scenario_rng.randint(1, max(1, timeline))
        else:
            return max(1, timeline // 2)  # Deterministic fallback: midpoint


class _ScenarioRules:
    """Shared generation rules for a loaded file and the in-memory manager."""

    config_data: Dict[str, Any]

    def validate_scenario_consistency(self) -> bool:
        return ScenarioValidator.validate_consistency(self.config_data)

    def to_yaml(self, filepath: str) -> None:
        with open(filepath, "w", encoding="utf-8") as stream:
            yaml.safe_dump(self.config_data, stream, sort_keys=False)

    def generate_market_conditions(self, scenario_type: str) -> Dict[str, Any]:
        """
        Creates market environment parameters based on scenario type.
        Uses values from self.config_data['market_conditions'] and applies scenario-specific logic.
        """
        market_params: Dict[str, Any] = deepcopy(
            self.config_data.get("market_conditions", {})
        )

        # Apply scenario-specific market condition logic
        if scenario_type == "boom_and_bust":
            market_params.update(
                {
                    "economic_cycle": "recession_recovery",
                    "seasonality_pattern": "fluctuating",
                    "market_volatility": "high",
                    "consumer_confidence": "low_to_moderate",
                    "interest_rates": "variable",
                    "inflation_rate": "unstable",
                }
            )
        elif scenario_type == "hyper_competitive":
            market_params.update(
                {
                    "competition_level": "intense",
                    "market_saturation": "high",
                    "price_sensitivity": "high",
                    "barrier_to_entry": "low",
                    "innovation_rate": "high",
                    "customer_loyalty": "low",
                }
            )
        elif scenario_type == "supply_chain_crisis":
            market_params.update(
                {
                    "supply_disruption": "severe",
                    "logistics_challenges": "high",
                    "inventory_shortages": "critical",
                    "supplier_reliability": "low",
                    "shipping_costs": "elevated",
                    "lead_times": "extended",
                }
            )
        elif scenario_type == "international_expansion":
            market_params.update(
                {
                    "market_diversity": "high",
                    "cultural_complexity": "moderate",
                    "regulatory_variations": "significant",
                    "currency_fluctuation": "moderate",
                    "trade_barriers": "low_to_moderate",
                    "local_competition": "variable",
                }
            )
        elif scenario_type == "multi_agent_ecosystem":
            market_params.update(
                {
                    "network_effects": "strong",
                    "platform_dynamics": "active",
                    "ecosystem_maturity": "growing",
                    "stakeholder_interdependence": "high",
                    "value_chain_complexity": "high",
                    "collaboration_opportunities": "abundant",
                }
            )
        else:
            # A named variation above overrides fields. The default environment
            # fills only missing parameters, including when a supplied value is zero.
            market_params = {
                "economic_cycle": "stable",
                "seasonality_pattern": "predictable",
                "market_volatility": "low",
                "consumer_confidence": "stable",
                "competition_level": "moderate",
                **market_params,
            }

        market_params = self._validate_market_params(market_params)

        return market_params

    def define_product_catalog(
        self, category: str | list[str], complexity: str
    ) -> List[Dict[str, Any]]:
        """
        Sets available products and variants based on category and complexity.
        Uses values from self.config_data['product_catalog'] and applies business logic.

        Robustness improvements:
        - Accepts category as either a string or a list[str]; when a list is provided,
          will attempt to use the product's own 'category' field when present, otherwise
          fall back to the first category in the list.
        - Handles complexity values safely, falling back to 'medium_sku' when unknown.
        """
        base_products = deepcopy(self.config_data.get("product_catalog", []))

        # Normalize categories to a list[str]
        if isinstance(category, list):
            categories: List[str] = [c for c in category if isinstance(c, str) and c]
        elif isinstance(category, str) and category:
            categories = [category]
        else:
            categories = []

        # Define product templates for different categories
        product_templates: Dict[str, Dict[str, Any]] = {
            "electronics": {
                "base_attributes": [
                    "warranty",
                    "technical_support",
                    "software_updates",
                ],
                "variants": ["storage_size", "color", "connectivity"],
                "pricing_factors": [
                    "brand_premium",
                    "feature_complexity",
                    "market_demand",
                ],
            },
            "apparel": {
                "base_attributes": [
                    "material_quality",
                    "design_complexity",
                    "brand_reputation",
                ],
                "variants": ["size", "color", "style"],
                "pricing_factors": [
                    "seasonal_demand",
                    "brand_value",
                    "production_cost",
                ],
            },
            "food_beverage": {
                "base_attributes": [
                    "organic_certification",
                    "shelf_life",
                    "nutritional_value",
                ],
                "variants": ["flavor", "packaging_size", "dietary_category"],
                "pricing_factors": [
                    "ingredient_quality",
                    "brand_recognition",
                    "distribution_costs",
                ],
            },
            "home_goods": {
                "base_attributes": ["durability", "aesthetic_design", "functionality"],
                "variants": ["size", "color", "material"],
                "pricing_factors": [
                    "material_quality",
                    "design_complexity",
                    "brand_premium",
                ],
            },
            "automotive": {
                "base_attributes": [
                    "safety_rating",
                    "fuel_efficiency",
                    "performance_metrics",
                ],
                "variants": ["model", "trim_level", "color"],
                "pricing_factors": [
                    "engine_size",
                    "luxury_features",
                    "technology_package",
                ],
            },
        }

        # Apply complexity-based modifications
        complexity_modifiers: Dict[str, Dict[str, Any]] = {
            "low_sku": {
                "variant_multiplier": 1.2,
                "price_adjustment": 0.9,
                "inventory_depth": "high",
            },
            "medium_sku": {
                "variant_multiplier": 1.5,
                "price_adjustment": 1.0,
                "inventory_depth": "medium",
            },
            "high_sku": {
                "variant_multiplier": 2.0,
                "price_adjustment": 1.1,
                "inventory_depth": "low",
            },
        }

        # Normalize/validate complexity
        if complexity not in complexity_modifiers:
            # Best-effort default
            complexity = "medium_sku"
        modifier = complexity_modifiers[complexity]

        # Helper to pick a category for a given product
        def _select_category_for_product(prod: Dict[str, Any]) -> Optional[str]:
            # Product-level category may override scenario-level category
            prod_cat = prod.get("category")
            if isinstance(prod_cat, list):
                prod_cat = prod_cat[0] if prod_cat else None
            if isinstance(prod_cat, str) and prod_cat:
                return prod_cat
            # Fallback to first category from scenario if provided
            if categories:
                return categories[0]
            return None

        # Process products based on category and complexity
        if not base_products:
            for category_name in dict.fromkeys(categories or ["electronics"]):
                base_products.extend(
                    self._generate_default_products(category_name, complexity)
                )
        processed_products: List[Dict[str, Any]] = []

        for product in base_products:
            processed_product = product.copy()
            selected_category = _select_category_for_product(processed_product)

            if selected_category and selected_category in product_templates:
                template = product_templates[selected_category]

                # Add base attributes if not present
                for attr in template["base_attributes"]:
                    if attr not in processed_product:
                        processed_product[attr] = self._generate_attribute_value(
                            attr, selected_category
                        )

                # Generate variants based on complexity
                base_variants = processed_product.get("variants", 1)
                if isinstance(base_variants, list):
                    processed_products.append(processed_product)
                    continue
                try:
                    base_variants_int = int(base_variants)
                except (ValueError, TypeError):
                    base_variants_int = 1

                variant_count = max(
                    1, int(round(base_variants_int * modifier["variant_multiplier"]))
                )

                # Generate variant details
                variants = []
                for i in range(variant_count):
                    variant = {
                        "variant_id": f"{processed_product.get('name', 'product')}_{i+1}",
                        "attributes": self._generate_variant_attributes(
                            template["variants"]
                        ),
                        "price_adjustment": modifier["price_adjustment"]
                        * (0.9 + (i * 0.1)),
                    }
                    variants.append(variant)

                processed_product["variants"] = variants
                processed_product["inventory_strategy"] = modifier["inventory_depth"]

            processed_products.append(processed_product)

        processed_products = self._validate_product_catalog(processed_products)

        return processed_products

    def schedule_external_events(
        self, timeline: int, event_types: List[str]
    ) -> List[Dict[str, Any]]:
        """
        Plans scenario-specific disruptions across a simulation timeline.
        Uses values from self.config_data['external_events'] and applies scheduling logic.
        """
        base_events = self.config_data.get("external_events", []).copy()
        scheduled_events: List[Dict[str, Any]] = []

        # Define event templates for different event types
        event_templates = {
            "supply_disruption": {
                "types": [
                    "supplier_bankruptcy",
                    "logistics_failure",
                    "quality_issue",
                    "natural_disaster",
                ],
                "impact_levels": ["low", "medium", "high", "critical"],
                "duration_range": (1, 5),  # in simulation ticks
                "probability_factors": [
                    "supplier_concentration",
                    "geographic_risk",
                    "inventory_levels",
                ],
            },
            "market_shift": {
                "types": [
                    "demand_surge",
                    "demand_decline",
                    "price_war",
                    "new_competitor",
                ],
                "impact_levels": ["low", "medium", "high"],
                "duration_range": (3, 10),
                "probability_factors": [
                    "market_saturation",
                    "economic_conditions",
                    "competitive_landscape",
                ],
            },
            "financial_crisis": {
                "types": [
                    "credit_crunch",
                    "currency_fluctuation",
                    "interest_rate_spike",
                    "liquidity_crisis",
                ],
                "impact_levels": ["medium", "high", "critical"],
                "duration_range": (5, 15),
                "probability_factors": [
                    "debt_levels",
                    "cash_reserves",
                    "market_volatility",
                ],
            },
            "regulatory_change": {
                "types": [
                    "compliance_requirement",
                    "trade_tariff",
                    "environmental_regulation",
                    "labor_law",
                ],
                "impact_levels": ["low", "medium", "high"],
                "duration_range": (10, 30),
                "probability_factors": [
                    "industry_regulation",
                    "political_climate",
                    "compliance_history",
                ],
            },
            "technology_disruption": {
                "types": [
                    "innovation_breakthrough",
                    "system_failure",
                    "cybersecurity_breach",
                    "automation_threat",
                ],
                "impact_levels": ["low", "medium", "high", "critical"],
                "duration_range": (2, 8),
                "probability_factors": [
                    "technology_adoption",
                    "it_investment",
                    "digital_transformation",
                ],
            },
        }

        # Process base events
        for event in base_events:
            scheduled_event = deepcopy(event)

            # Ensure event has a scheduled tick
            if "tick" not in scheduled_event:
                scheduled_event["tick"] = self._calculate_event_timing(event, timeline)

            # Add event metadata
            scheduled_event.setdefault("event_id", f"event_{len(scheduled_events)+1}")
            scheduled_event["status"] = "scheduled"

            scheduled_events.append(scheduled_event)

        # Generate additional events based on requested event types
        for event_type in event_types:
            if event_type in event_templates:
                template = event_templates[event_type]

                # Determine number of events to generate for this type
                event_count = self._calculate_event_count(event_type, timeline)

                for i in range(event_count):
                    # Generate event based on template
                    new_event = self._generate_event_from_template(
                        template, event_type, timeline
                    )

                    # Ensure no timing conflicts
                    if self._validate_event_timing(new_event, scheduled_events):
                        scheduled_events.append(new_event)

        # Sort events by tick
        scheduled_events.sort(key=lambda x: x.get("tick", 0))

        # Validate event schedule
        scheduled_events = self._validate_event_schedule(scheduled_events, timeline)

        return scheduled_events

    def configure_agent_constraints(self, difficulty_tier: int) -> Dict[str, Any]:
        """
        Sets agent-specific limitations based on the difficulty tier.
        Uses values from self.config_data['agent_constraints'] and applies tier-specific logic.
        """
        base_constraints = self.config_data.get("agent_constraints", {}).copy()

        # Define tier-specific constraint templates
        tier_templates = {
            0: {  # Tier 0 - Beginner
                "initial_capital": 15000,
                "max_debt_ratio": 0.1,
                "information_asymmetry": False,
                "market_transparency": "high",
                "decision_time_limit": None,
                "resource_constraints": "minimal",
                "risk_tolerance": "low",
                "learning_curve": "gradual",
                "feedback_frequency": "high",
                "error_tolerance": "high",
            },
            1: {  # Tier 1 - Intermediate
                "initial_capital": 10000,
                "max_debt_ratio": 0.25,
                "information_asymmetry": False,
                "market_transparency": "medium",
                "decision_time_limit": 30,  # seconds
                "resource_constraints": "moderate",
                "risk_tolerance": "medium",
                "learning_curve": "moderate",
                "feedback_frequency": "medium",
                "error_tolerance": "medium",
            },
            2: {  # Tier 2 - Advanced
                "initial_capital": 7500,
                "max_debt_ratio": 0.4,
                "information_asymmetry": True,
                "market_transparency": "low",
                "decision_time_limit": 15,  # seconds
                "resource_constraints": "significant",
                "risk_tolerance": "high",
                "learning_curve": "steep",
                "feedback_frequency": "low",
                "error_tolerance": "low",
            },
            3: {  # Tier 3 - Expert
                "initial_capital": 5000,
                "max_debt_ratio": 0.5,
                "information_asymmetry": True,
                "market_transparency": "very_low",
                "decision_time_limit": 5,  # seconds
                "resource_constraints": "severe",
                "risk_tolerance": "very_high",
                "learning_curve": "very_steep",
                "feedback_frequency": "very_low",
                "error_tolerance": "very_low",
            },
        }

        # Apply tier-specific constraints
        if difficulty_tier in tier_templates:
            tier_constraints = tier_templates[difficulty_tier]

            # Update base constraints with tier-specific values
            for key, value in tier_constraints.items():
                base_constraints.setdefault(key, value)

            # Apply additional tier-specific logic
            base_constraints = self._apply_tier_specific_logic(
                base_constraints, difficulty_tier
            )

        # User-provided constraints take precedence over every tier default.
        base_constraints.update(deepcopy(self.config_data.get("agent_constraints", {})))
        base_constraints = self._validate_agent_constraints(
            base_constraints, difficulty_tier
        )

        return base_constraints

    def _validate_market_params(self, market_params: Dict[str, Any]) -> Dict[str, Any]:
        """Validates and normalizes market parameters."""
        # Ensure required market parameters are present
        required_params = ["economic_cycle", "market_volatility", "consumer_confidence"]
        for param in required_params:
            if param not in market_params:
                market_params[param] = "stable"  # Default value

        # Normalize parameter values
        # Preserve numeric volatility and confidence supplied by a generator.
        return market_params

    def _generate_attribute_value(self, attribute: str, category: str) -> Any:
        """Generates a realistic value for a product attribute based on category."""
        attribute_values = {
            "electronics": {
                "warranty": ["1 year", "2 years", "3 years", "extended"],
                "technical_support": [
                    "24/7",
                    "business hours",
                    "email only",
                    "premium",
                ],
                "software_updates": ["2 years", "3 years", "5 years", "lifetime"],
            },
            "apparel": {
                "material_quality": ["basic", "standard", "premium", "luxury"],
                "design_complexity": ["simple", "moderate", "complex", "haute couture"],
                "brand_reputation": ["emerging", "established", "premium", "luxury"],
            },
            "food_beverage": {
                "organic_certification": [
                    "none",
                    "partial",
                    "certified",
                    "premium organic",
                ],
                "shelf_life": ["short", "medium", "long", "extended"],
                "nutritional_value": ["basic", "standard", "enhanced", "premium"],
            },
            "home_goods": {
                "durability": ["basic", "standard", "heavy-duty", "commercial"],
                "aesthetic_design": ["functional", "modern", "designer", "luxury"],
                "functionality": ["basic", "standard", "multi-function", "smart"],
            },
            "automotive": {
                "safety_rating": ["3-star", "4-star", "5-star", "top safety pick+"],
                "fuel_efficiency": ["standard", "efficient", "hybrid", "electric"],
                "performance_metrics": [
                    "economy",
                    "standard",
                    "sport",
                    "high-performance",
                ],
            },
        }

        if category in attribute_values and attribute in attribute_values[category]:
            values = attribute_values[category][attribute]
            _scenario_rng = _get_scenario_rng()
            if _scenario_rng:
                return _scenario_rng.choice(values)
            else:
                return values[0]  # Deterministic fallback: first value

        return "standard"  # Default value

    def _generate_variant_attributes(self, variant_types: List[str]) -> Dict[str, Any]:
        """Generates attributes for product variants (deterministic)."""
        variant_attributes = {}

        # Define all variant options
        variant_options = {
            "storage_size": ["64GB", "128GB", "256GB", "512GB", "1TB"],
            "color": ["black", "white", "silver", "blue", "red", "green"],
            "size": ["XS", "S", "M", "L", "XL", "XXL"],
            "style": ["casual", "formal", "sport", "classic"],
            "connectivity": ["WiFi", "WiFi+Cellular", "5G", "Bluetooth only"],
            "model": ["base", "sport", "luxury", "performance"],
            "trim_level": ["base", "mid", "high", "premium"],
            "material": ["plastic", "metal", "wood", "glass", "fabric"],
            "flavor": ["vanilla", "chocolate", "strawberry", "mint", "caramel"],
            "packaging_size": ["small", "medium", "large", "family", "bulk"],
            "dietary_category": [
                "regular",
                "low-fat",
                "sugar-free",
                "gluten-free",
                "vegan",
            ],
        }

        for idx, variant_type in enumerate(variant_types):
            if variant_type in variant_options:
                options = variant_options[variant_type]
                _scenario_rng = _get_scenario_rng()
                if _scenario_rng:
                    variant_attributes[variant_type] = _scenario_rng.choice(options)
                else:
                    # Deterministic fallback: use index-based selection
                    variant_attributes[variant_type] = options[idx % len(options)]
            else:
                variant_attributes[variant_type] = "standard"

        return variant_attributes

    def _generate_default_products(
        self, category: str, complexity: str
    ) -> List[Dict[str, Any]]:
        """Generates default products for a category when no base products are provided."""
        default_products = []

        # Define default product templates
        default_templates: Dict[str, List[Dict[str, Any]]] = {
            "electronics": [
                {"name": "Smartphone", "base_price": 699, "variants": 3},
                {"name": "Laptop", "base_price": 1299, "variants": 2},
                {"name": "Tablet", "base_price": 399, "variants": 2},
            ],
            "apparel": [
                {"name": "T-Shirt", "base_price": 29, "variants": 5},
                {"name": "Jeans", "base_price": 79, "variants": 4},
                {"name": "Jacket", "base_price": 149, "variants": 3},
            ],
            "food_beverage": [
                {"name": "Energy Bar", "base_price": 3, "variants": 4},
                {"name": "Protein Shake", "base_price": 5, "variants": 3},
                {"name": "Organic Tea", "base_price": 8, "variants": 3},
            ],
            "home_goods": [
                {"name": "Coffee Mug", "base_price": 15, "variants": 4},
                {"name": "Throw Pillow", "base_price": 25, "variants": 3},
                {"name": "Table Lamp", "base_price": 45, "variants": 2},
            ],
            "automotive": [
                {"name": "Sedan", "base_price": 25000, "variants": 3},
                {"name": "SUV", "base_price": 35000, "variants": 2},
                {"name": "Truck", "base_price": 40000, "variants": 2},
            ],
        }

        if category in default_templates:
            for template in default_templates[category]:
                product = {**template, "category": category}

                # Apply complexity-based pricing adjustments
                if complexity == "low_sku":
                    product["base_price"] *= 0.9
                elif complexity == "high_sku":
                    product["base_price"] *= 1.1

                default_products.append(product)

        return default_products

    def _validate_product_catalog(
        self, products: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Validates and normalizes the product catalog."""
        validated_products = []

        for product in products:
            validated_product = product.copy()

            # Ensure required fields are present
            if "name" not in validated_product:
                validated_product["name"] = "Unnamed Product"

            if "base_price" not in validated_product:
                validated_product["base_price"] = 100  # Default price

            if number(validated_product["base_price"], "base_price") <= 0:
                raise ValueError("Product base_price must be positive")

            # Ensure variants are properly structured
            if "variants" in validated_product and isinstance(
                validated_product["variants"], list
            ):
                for i, variant in enumerate(validated_product["variants"]):
                    if isinstance(variant, dict) and "variant_id" not in variant:
                        variant["variant_id"] = (
                            f"{validated_product['name']}_variant_{i+1}"
                        )

            validated_products.append(validated_product)

        return validated_products

    def _calculate_event_timing(self, event: Dict[str, Any], timeline: int) -> int:
        """Calculates the optimal timing for an event within the timeline (deterministic)."""
        safe_timeline = max(1, timeline)
        _scenario_rng = _get_scenario_rng()

        # If event already has a timing preference, use it
        if "timing_preference" in event:
            preference = event["timing_preference"]
            if preference == "early":
                if _scenario_rng:
                    return _scenario_rng.randint(1, max(1, safe_timeline // 3))
                else:
                    return max(1, safe_timeline // 6)
            elif preference == "middle":
                if _scenario_rng:
                    return _scenario_rng.randint(
                        max(1, safe_timeline // 3), max(1, 2 * safe_timeline // 3)
                    )
                else:
                    return max(1, safe_timeline // 2)
            elif preference == "late":
                if _scenario_rng:
                    return _scenario_rng.randint(
                        max(1, 2 * safe_timeline // 3), safe_timeline
                    )
                else:
                    return max(1, 5 * safe_timeline // 6)

        # Otherwise, distribute evenly across timeline (deterministic)
        if _scenario_rng:
            return _scenario_rng.randint(1, safe_timeline)
        else:
            return max(1, safe_timeline // 2)

    def _calculate_event_count(self, event_type: str, timeline: int) -> int:
        """Calculates the number of events of a given type to generate based on timeline."""
        # Base event counts per type
        base_counts = {
            "supply_disruption": 2,
            "market_shift": 3,
            "financial_crisis": 1,
            "regulatory_change": 1,
            "technology_disruption": 2,
        }

        # Scale with timeline duration
        base_count = base_counts.get(event_type, 1)
        timeline_factor = max(1, timeline // 50)  # Adjust based on timeline length

        return min(base_count * timeline_factor, 10)  # Cap at 10 events per type

    def _generate_event_from_template(
        self, template: Dict[str, Any], event_type: str, timeline: int
    ) -> Dict[str, Any]:
        """Generates a new event based on a template (deterministic)."""
        types = template["types"]
        impact_levels = template["impact_levels"]
        duration_min, duration_max = template["duration_range"]

        # Select event type and impact level with deterministic RNG
        _scenario_rng = _get_scenario_rng()
        if _scenario_rng:
            event_subtype = _scenario_rng.choice(types)
            impact_level = _scenario_rng.choice(impact_levels)
            duration = _scenario_rng.randint(duration_min, duration_max)
            timing = _scenario_rng.randint(1, max(1, timeline))
        else:
            # Deterministic fallback
            event_subtype = types[0]
            impact_level = impact_levels[0]
            duration = (duration_min + duration_max) // 2
            timing = timeline // 2

        # Create event
        event = {
            "event_id": f"{event_type}_{len(template['types'])}",
            "type": event_subtype,
            "category": event_type,
            "impact_level": impact_level,
            "duration": duration,
            "tick": timing,
            "status": "scheduled",
            "probability_factors": template["probability_factors"],
        }

        return event

    def _validate_event_timing(
        self, new_event: Dict[str, Any], existing_events: List[Dict[str, Any]]
    ) -> bool:
        """Validates that an event's timing doesn't conflict with existing events."""
        new_tick = new_event.get("tick", 0)
        new_duration = new_event.get("duration", 1)

        for existing_event in existing_events:
            existing_tick = existing_event.get("tick", 0)
            existing_duration = existing_event.get("duration", 1)

            # Check for overlap
            if (
                new_tick >= existing_tick
                and new_tick <= existing_tick + existing_duration
            ) or (
                existing_tick >= new_tick and existing_tick <= new_tick + new_duration
            ):
                return False

        return True

    def _validate_event_schedule(
        self, events: List[Dict[str, Any]], timeline: int
    ) -> List[Dict[str, Any]]:
        """Validates and normalizes the event schedule."""
        validated_events: List[Dict[str, Any]] = []

        for event in events:
            validated_event = event.copy()

            # Ensure required fields are present
            if "event_id" not in validated_event:
                validated_event["event_id"] = f"event_{len(validated_events) + 1}"

            if "type" not in validated_event:
                validated_event["type"] = "generic_event"

            if "tick" not in validated_event:
                validated_event["tick"] = 1

            # Validate timing is within timeline
            if validated_event["tick"] < 1:
                validated_event["tick"] = 1
            elif validated_event["tick"] > timeline:
                continue  # Events after the horizon never move onto the last tick.

            # Ensure duration is positive
            if "duration" not in validated_event or validated_event["duration"] <= 0:
                validated_event["duration"] = 1

            validated_events.append(validated_event)

        return validated_events

    def _apply_tier_specific_logic(
        self, constraints: Dict[str, Any], difficulty_tier: int
    ) -> Dict[str, Any]:
        """Applies tier-specific logic to agent constraints."""
        # Adjust constraints based on tier-specific rules
        if difficulty_tier == 0:  # Beginner
            # More forgiving constraints
            constraints["error_penalty_multiplier"] = 0.5
            constraints["learning_acceleration"] = 1.5
            constraints["hint_frequency"] = "high"
        elif difficulty_tier == 1:  # Intermediate
            constraints["error_penalty_multiplier"] = 1.0
            constraints["learning_acceleration"] = 1.0
            constraints["hint_frequency"] = "medium"
        elif difficulty_tier == 2:  # Advanced
            constraints["error_penalty_multiplier"] = 1.5
            constraints["learning_acceleration"] = 0.8
            constraints["hint_frequency"] = "low"
        elif difficulty_tier == 3:  # Expert
            constraints["error_penalty_multiplier"] = 2.0
            constraints["learning_acceleration"] = 0.5
            constraints["hint_frequency"] = "minimal"

        return constraints

    def _validate_agent_constraints(
        self, constraints: Dict[str, Any], difficulty_tier: int
    ) -> Dict[str, Any]:
        """Validates and normalizes agent constraints."""
        validated_constraints = constraints.copy()

        # Ensure required constraints are present
        required_constraints = ["initial_capital", "max_debt_ratio"]
        for constraint in required_constraints:
            if constraint not in validated_constraints:
                # Set default based on tier
                if constraint == "initial_capital":
                    validated_constraints[constraint] = 10000 - (difficulty_tier * 2500)
                elif constraint == "max_debt_ratio":
                    validated_constraints[constraint] = 0.1 + (difficulty_tier * 0.15)

        # Validate numerical ranges
        for name in ("initial_capital", "max_debt_ratio"):
            if number(validated_constraints[name], name) < 0:
                raise ValueError(f"{name} must be nonnegative")

        return validated_constraints


class ScenarioConfig(_ScenarioRules):
    """
    Defines the configuration for a single FBA simulation scenario.
    Delegates validation and generation to helper classes.
    """

    def __init__(self, config_data: Dict[str, Any]):
        self.config_data = normalize(config_data)
        ScenarioValidator.validate_initial_config(self.config_data)
        validate(self.config_data)

    @classmethod
    def from_yaml(cls, filepath: str):
        """Load a ScenarioConfig from a YAML file."""
        with open(filepath, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls(data or {})


class ScenarioFramework(_ScenarioRules):
    """
    Manage named scenarios and evaluate explicit step handlers.
    """

    def __init__(self, config_data: Optional[Dict[str, Any]] = None):
        # Optional per-instance scenario config used by advanced helpers below
        self.config_data = normalize(config_data or {})

        # Simple in-memory stores expected by unit tests
        self._scenarios: Dict[str, Dict[str, Any]] = {}
        self._scenario_categories: Dict[str, Dict[str, Any]] = {}
        self._scenario_templates: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def from_yaml(path: str) -> ScenarioConfig:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return ScenarioConfig(data)

    @staticmethod
    def build(config_data: Dict[str, Any]) -> ScenarioConfig:
        return ScenarioConfig(config_data)

    # ----------------------------
    # Minimal CRUD surface (tests)
    # ----------------------------
    def _generate_id(self, prefix: str) -> str:
        import uuid

        return f"{prefix}_{uuid.uuid4().hex[:8]}"

    # Scenarios
    def create_scenario(self, scenario_data: Dict[str, Any]) -> str:
        scenario_id = self._generate_id("scenario")
        record = {
            "id": scenario_id,
            "name": scenario_data.get("name", "").strip(),
            "description": scenario_data.get("description", "").strip(),
            "category": scenario_data.get("category", "").strip(),
            "parameters": scenario_data.get("parameters", {}) or {},
            "steps": scenario_data.get("steps", []) or [],
            "expected_outcomes": scenario_data.get("expected_outcomes", []) or [],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "execution_history": [],
        }
        self._scenarios[scenario_id] = deepcopy(record)
        return scenario_id

    def update_scenario(self, scenario_id: str, updated_data: Dict[str, Any]) -> None:
        if scenario_id not in self._scenarios:
            raise KeyError(f"Scenario '{scenario_id}' not found")
        rec = self._scenarios[scenario_id]
        for k in (
            "name",
            "description",
            "category",
            "parameters",
            "steps",
            "expected_outcomes",
        ):
            if k in updated_data:
                rec[k] = deepcopy(updated_data[k])
        rec["updated_at"] = datetime.now(timezone.utc).isoformat()

    def delete_scenario(self, scenario_id: str) -> None:
        if scenario_id in self._scenarios:
            del self._scenarios[scenario_id]

    def get_scenario(self, scenario_id: str) -> Optional[Dict[str, Any]]:
        return deepcopy(self._scenarios.get(scenario_id))

    def get_scenarios_by_category(self, category: str) -> List[Dict[str, Any]]:
        cat = (category or "").strip()
        return [
            deepcopy(s)
            for s in self._scenarios.values()
            if (s.get("category") or "").strip() == cat
        ]

    # Categories
    def create_scenario_category(self, category_data: Dict[str, Any]) -> str:
        category_id = self._generate_id("category")
        self._scenario_categories[category_id] = {
            "id": category_id,
            "name": category_data.get("name", "").strip(),
            "description": category_data.get("description", "").strip(),
            "parent_category": category_data.get("parent_category"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return category_id

    # Templates
    def create_scenario_template(self, template_data: Dict[str, Any]) -> str:
        template_id = self._generate_id("template")
        self._scenario_templates[template_id] = {
            "id": template_id,
            "name": template_data.get("name", "").strip(),
            "description": template_data.get("description", "").strip(),
            "category": template_data.get("category", "").strip(),
            "parameters": template_data.get("parameters", {}) or {},
            "steps": template_data.get("steps", []) or [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return template_id

    def create_scenario_from_template(self, scenario_data: Dict[str, Any]) -> str:
        template_id = scenario_data.get("template_id")
        if not template_id or template_id not in self._scenario_templates:
            raise KeyError(
                "Valid 'template_id' is required to create a scenario from template"
            )
        tpl = self._scenario_templates[template_id]

        # Merge parameters (template defaults overridden by provided)
        merged_params = dict(tpl.get("parameters", {}) or {})
        merged_params.update(scenario_data.get("parameters", {}) or {})

        new_scenario = {
            "name": scenario_data.get("name", tpl.get("name", "Scenario")).strip(),
            "description": scenario_data.get(
                "description", tpl.get("description", "")
            ).strip(),
            "category": tpl.get("category", ""),
            "parameters": merged_params,
            "steps": list(tpl.get("steps", []) or []),
            "expected_outcomes": scenario_data.get("expected_outcomes", []),
        }
        return self.create_scenario(new_scenario)

    # Execution and validation
    def execute_scenario(
        self,
        scenario_id: str,
        execution_params: Optional[Dict[str, Any]] = None,
        *,
        step_handler: (
            Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]] | None
        ) = None,
    ) -> Dict[str, Any]:
        """Preview a sequence, or execute it with an explicit synchronous handler.

        A preview has no measured outcomes and never counts as a successful run.
        A failed handler stops the sequence and leaves a history record.
        """
        if scenario_id not in self._scenarios:
            raise KeyError(f"Scenario '{scenario_id}' not found")
        scenario = self._scenarios[scenario_id]
        params = deepcopy({**scenario["parameters"], **(execution_params or {})})
        steps = deepcopy(scenario["steps"])
        if step_handler is None:
            return {"status": "planned", "results": steps, "outcomes": []}
        if not steps:
            raise ValueError("Supply at least one scenario step")
        results: List[Dict[str, Any]] = []
        outcomes: List[Any] = []
        status = "success"
        for i, step in enumerate(steps):
            entry: Dict[str, Any] = {
                "step_index": i,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            try:
                if not isinstance(step, dict):
                    raise ValueError(f"Step {i} must be a mapping")
                entry["name"] = step.get("name", f"Step {i}")
                value = step_handler(step, deepcopy(params))
                if inspect.iscoroutine(value):
                    value.close()
                    raise TypeError("step_handler must be synchronous")
                if not isinstance(value, dict) or value.get("status") not in (
                    "success",
                    "failed",
                ):
                    raise ValueError(
                        "Step result requires status 'success' or 'failed'"
                    )
                entry["status"] = value["status"]
                if "outcome" in value:
                    entry["outcome"] = deepcopy(value["outcome"])
                    outcomes.append(entry["outcome"])
                if value["status"] == "failed":
                    status = "failed"
                    entry["error"] = str(value.get("error", "Step failed"))
            except Exception as exc:
                status = "failed"
                entry.update(status="error", error=str(exc))
            results.append(entry)
            if status == "failed":
                break
        record = {"status": status, "results": results, "outcomes": outcomes}
        scenario.setdefault("execution_history", []).append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "parameters": params,
                **deepcopy(record),
            }
        )
        return record

    def validate_scenario(self, scenario_id: str) -> Dict[str, Any]:
        res: Dict[str, Any] = {"valid": True, "errors": [], "warnings": []}
        sc = self._scenarios.get(scenario_id)
        if not sc:
            res["valid"] = False
            res["errors"].append("Scenario not found")
            return res

        if not sc.get("name"):
            res["valid"] = False
            res["errors"].append("Scenario name is required")
        if "category" not in sc or not isinstance(sc.get("category"), str):
            res["valid"] = False
            res["errors"].append("Scenario category is required")
        if "parameters" in sc and not isinstance(sc["parameters"], dict):
            res["valid"] = False
            res["errors"].append("Scenario parameters must be a dict")
        if "steps" in sc and not isinstance(sc["steps"], list):
            res["valid"] = False
            res["errors"].append("Scenario steps must be a list")
        if "expected_outcomes" in sc and not isinstance(sc["expected_outcomes"], list):
            res["valid"] = False
            res["errors"].append("Scenario expected_outcomes must be a list")

        return res

    def get_scenario_execution_history(self, scenario_id: str) -> List[Dict[str, Any]]:
        sc = self._scenarios.get(scenario_id)
        return deepcopy(sc.get("execution_history", [])) if sc else []

    def generate_scenario_report(self, scenario_id: str) -> Dict[str, Any]:
        """
        Generate a simple scenario report with execution history and basic statistics.

        Expected by tests:
          - Keys: 'scenario', 'execution_history', 'statistics'
          - statistics.total_executions: int
          - statistics.success_rate: float in [0,1]
        """
        sc = self._scenarios.get(scenario_id)
        if not sc:
            raise KeyError(f"Scenario '{scenario_id}' not found")

        history = self.get_scenario_execution_history(scenario_id)
        total = len(history)
        successes = sum(
            1 for e in history if str(e.get("status", "")).lower() == "success"
        )
        success_rate = (successes / total) if total > 0 else 0.0

        report = {
            "scenario": {
                "id": sc.get("id"),
                "name": sc.get("name"),
                "description": sc.get("description"),
                "category": sc.get("category"),
                "parameters": deepcopy(sc.get("parameters", {})),
            },
            "execution_history": history,
            "statistics": {
                "total_executions": total,
                "successes": successes,
                "failures": total - successes,
                "success_rate": success_rate,
            },
        }
        return report
