"""Compatibility API for registered tick simulations and explicit scenario plans.

The independent Engine API lives in engine.py. Importing this module creates no
agent manager, storage backend or world. Agents supplied by a caller must be
ready for use, and the caller owns their lifecycle.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import Mapping, Coroutine
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .observations import (
    Record,
    aggregate,
    assess,
    call,
    finite,
    identifier,
    numeric_metrics,
    observe_ticks,
    setting,
)


class BenchmarkError(Exception):
    """An invalid benchmark plan or a failed execution contract."""


class BenchmarkStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"
    TIMEOUT = "timeout"
    NOT_FOUND = "not_found"
    running = "running"
    completed = "completed"


def now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class BenchmarkRun:
    benchmark_id: str
    config: Record
    status: BenchmarkStatus = BenchmarkStatus.CREATED
    start_time: datetime = field(default_factory=now)
    end_time: datetime | None = None
    run_results: list[Record] = field(default_factory=list)

    def add_run_result(self, result: Record) -> None:
        self.run_results.append(deepcopy(result))

    def to_dict(self) -> Record:
        return {
            "benchmark_id": self.benchmark_id,
            "status": self.status.value,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "config": deepcopy(self.config),
            "run_results": deepcopy(self.run_results),
        }


@dataclass(kw_only=True)
class BenchmarkResult:
    """Execution status is independent of the optional measured score."""

    scenario_name: str = ""
    agent_ids: list[str] = field(default_factory=list)
    metric_names: list[str] = field(default_factory=list)
    start_time: datetime | None = None
    end_time: datetime | None = None
    duration_seconds: float | None = None
    success: bool | None = None
    errors: list[str] = field(default_factory=list)
    results: Record = field(default_factory=dict)
    benchmark_id: str = ""
    status: BenchmarkStatus = BenchmarkStatus.COMPLETED
    overall_score: float | None = None
    config: Record = field(default_factory=dict)
    metadata: Record = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.status = BenchmarkStatus(self.status)
        if self.status == BenchmarkStatus.COMPLETED and (
            self.errors or self.success is False
        ):
            self.status = BenchmarkStatus.FAILED
        self.success = self.status == BenchmarkStatus.COMPLETED
        if self.overall_score is not None:
            self.overall_score = (
                finite(self.overall_score, "overall_score") if self.success else None
            )
        self.benchmark_id = self.benchmark_id or self.scenario_name or "benchmark"
        self.scenario_name = self.scenario_name or self.config.get(
            "name", self.benchmark_id
        )
        if self.duration_seconds is None and self.start_time and self.end_time:
            self.duration_seconds = (self.end_time - self.start_time).total_seconds()

    def to_dict(self) -> Record:
        return deepcopy(
            {
                "scenario_name": self.scenario_name,
                "agent_ids": self.agent_ids,
                "metric_names": self.metric_names,
                "start_time": self.start_time.isoformat() if self.start_time else None,
                "end_time": self.end_time.isoformat() if self.end_time else None,
                "duration_seconds": self.duration_seconds,
                "success": self.success,
                "errors": self.errors,
                "results": self.results,
                "benchmark_id": self.benchmark_id,
                "status": self.status.value,
                "overall_score": self.overall_score,
                "config": self.config,
                "metadata": self.metadata,
            }
        )


def _sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Retain the synchronous API for clients that already own a loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _select(available: Record, names: list[str] | None, kind: str) -> Record:
    if names is None:
        return dict(available)
    if not isinstance(names, list) or any(
        not isinstance(x, str) or not x.strip() for x in names
    ):
        raise BenchmarkError(f"Supply a list of {kind} names")
    if len(names) != len(set(names)):
        raise BenchmarkError(f"Duplicate {kind} identifiers")
    for name in names:
        if name not in available:
            raise BenchmarkError(f"{kind} {name!r} not registered")
    return {key: available[key] for key in names}


def _flag(options: Any, key: str, default: bool) -> bool:
    value = setting(options, key, default)
    if type(value) is not bool:
        raise BenchmarkError(f"Use true or false for {key}")
    return value


def _limit(value: Any, label: str) -> float | None:
    if value is None:
        return None
    seconds = finite(value, label)
    if seconds < 0:
        raise BenchmarkError(f"{label} must be nonnegative")
    return seconds or None


def _id(obj: Any, *fields: str) -> str:
    try:
        return identifier(obj, *fields)
    except ValueError as exc:
        raise BenchmarkError(str(exc)) from exc


class BenchmarkEngine:
    """Run tick hooks by name or execute a configuration with scenario.run."""

    def __init__(
        self,
        config_or_manager: Any = None,
        integration_manager: Any = None,
        **kwargs: Any,
    ):
        source = (
            config_or_manager if config_or_manager is not None else kwargs.get("config")
        )
        manager = kwargs.get("config_manager")
        if (
            manager is None
            and source is not None
            and hasattr(source, "validate_config")
        ):
            manager = source
        self.config_manager = manager
        self.config = source if source is not manager else None
        self.benchmark_config = self.config
        self.integration_manager = integration_manager
        self.scenarios: Record = {}
        self.agents: Record = {}
        self.metrics: Record = {}
        self.validators: Record = {}
        self.results: list[Record] = []
        self.active_runs: dict[str, BenchmarkRun] = {}
        self.completed_runs: list[BenchmarkRun] = []
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._initialized = True
        self.is_running = False
        self.current_tick = 0
        self.metric_suite = kwargs.get("metric_suite")
        self.event_bus = kwargs.get("event_bus")
        self.world_store = kwargs.get("world_store")
        self.agent_manager = kwargs.get("agent_manager")
        self._services = {
            key: kwargs[key]
            for key in (
                "world_store",
                "event_bus",
                "market_simulator",
                "marketing_service",
                "supply_chain_service",
            )
            if kwargs.get(key) is not None
        }

    async def initialize(self) -> None:
        self._initialized = False
        for manager in (self.config_manager, self.integration_manager):
            initialize = getattr(manager, "initialize", None)
            if callable(initialize):
                try:
                    await call(initialize)
                except Exception as exc:
                    raise BenchmarkError(f"Cannot initialize benchmark: {exc}") from exc
        self._initialized = True

    def register_scenario(self, scenario: Any) -> None:
        self.scenarios[_id(scenario, "name")] = scenario

    def register_agent(self, agent: Any) -> None:
        self.agents[_id(agent, "agent_id", "id")] = agent

    def register_metric(self, metric: Any) -> None:
        name = _id(metric, "name")
        if name in ("run", "validation_results", "correlation_analysis"):
            raise BenchmarkError(f"Reserved metric name: {name}")
        self.metrics[name] = metric

    def register_validator(self, validator: Any) -> None:
        cfg = setting(validator, "config")
        name = (
            setting(validator, "name")
            or setting(cfg, "name")
            or type(validator).__name__
        )
        self.validators[name] = validator

    def _agents(self, items: list[Any] | None) -> Record:
        if items is None:
            return dict(self.agents)
        chosen: Record = {}
        for item in items:
            key = item if isinstance(item, str) else _id(item, "agent_id", "id")
            if key in chosen:
                raise BenchmarkError(f"Duplicate agent {key!r}")
            if callable(getattr(item, "process_stimulus", None)) or callable(
                getattr(item, "process_input", None)
            ):
                chosen[key] = item
            elif key in self.agents:
                chosen[key] = self.agents[key]
            else:
                raise BenchmarkError(
                    f"Agent {key!r} not registered. Pass an agent instance or call register_agent"
                )
        return chosen

    def run_benchmark(
        self,
        config: Any = None,
        *,
        scenario: Any = None,
        agent_configs: list[Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        """The scenario= form returns a dict. Await named or configuration runs."""
        if scenario is not None:
            if config is not None:
                raise BenchmarkError("Supply a config or a direct scenario, not both")
            return _sync(self.run_scenario(scenario, agent_configs, **kwargs))
        if agent_configs is not None:
            raise BenchmarkError("agent_configs requires a direct scenario")
        return self._run_benchmark_async(config, **kwargs)

    def run_benchmark_sync(self, config: Any = None, **kwargs: Any) -> Any:
        result = self.run_benchmark(config, **kwargs)
        return _sync(result) if inspect.iscoroutine(result) else result

    async def run_scenario(
        self,
        scenario: Any,
        agent_configs: list[Any] | None = None,
        *,
        metric_names: list[str] | None = None,
    ) -> Record:
        """Async equivalent of the direct scenario= call."""
        result = await self._registered(
            scenario, self._agents(agent_configs), metric_names
        )
        observed = result.results.get("run", {})
        agents = [
            {
                "agent_id": aid,
                "metrics": {**item["metrics"], "actions": item["actions"]},
            }
            for aid, item in observed.get("agent_results", {}).items()
        ]
        return {
            "scenario": {
                "name": result.scenario_name,
                "is_complete": bool(result.success),
            },
            "agents": agents,
            "metrics": {
                "total_ticks": observed.get("total_ticks", self.current_tick),
                "execution_time": result.duration_seconds,
            },
            "execution_time": result.duration_seconds,
            "success": result.success,
            "errors": result.errors,
            "results": result.results,
            "overall_score": result.overall_score,
        }

    async def _run_benchmark_async(
        self,
        config: Any = None,
        *,
        scenario_name: str | None = None,
        agent_ids: list[str] | None = None,
        metric_names: list[str] | None = None,
    ) -> BenchmarkResult:
        if not self._initialized:
            raise BenchmarkError("Call initialize before retrying the failed setup")
        if scenario_name is not None:
            if config is not None:
                raise BenchmarkError("Choose a plan or a named tick simulation")
            if scenario_name not in self.scenarios:
                raise BenchmarkError(f"Scenario {scenario_name!r} not registered")
            return await self._registered(
                self.scenarios[scenario_name],
                _select(self.agents, agent_ids, "Agent"),
                metric_names,
            )
        if agent_ids is not None or metric_names is not None:
            raise BenchmarkError(
                "Use scenario_name to select registered agents and metrics"
            )
        return await self._plan(self.config if config is None else config)

    async def _registered(
        self, scenario: Any, agents: Record, metric_names: list[str] | None
    ) -> BenchmarkResult:
        if not self._initialized:
            raise BenchmarkError("Call initialize before retrying the failed setup")
        if self.is_running or self.active_runs:
            raise BenchmarkError("Use a separate engine for simultaneous tick runs")
        if getattr(scenario, "requires_plan", False):
            raise BenchmarkError(
                "Use a configuration plan for this scenario so its run method receives the agent"
            )
        correlation = _flag(self.config, "correlation_analysis", False)
        persist = _flag(self.config, "save_results", False)
        target = setting(self.config, "results_file")
        if persist and not target:
            raise BenchmarkError("Provide results_file to save the measured run")
        if not agents:
            raise BenchmarkError("Select at least one registered agent")
        name = _id(scenario, "name")
        metrics = _select(self.metrics, metric_names, "Metric")
        validators = self._validators(self.config)
        limit = _limit(setting(self.config, "max_duration"), "max_duration")
        start = now()
        t0 = time.perf_counter()
        self.current_tick = 0
        self.is_running = True
        context: Record = {}
        results: Record = {}
        errors: list[str] = []
        status = BenchmarkStatus.COMPLETED

        def progress(tick: int) -> None:
            self.current_tick = tick

        async def execute() -> None:
            nonlocal context
            context = await observe_ticks(scenario, agents, on_tick=progress)
            outputs, problems = await assess(context, metrics, validators)
            results.update(outputs)
            errors.extend(problems)

        try:
            try:
                await asyncio.wait_for(execute(), limit)
            except asyncio.TimeoutError:
                status = BenchmarkStatus.TIMEOUT
                errors.append(
                    f"Scenario {name} timed out after {self.current_tick} ticks"
                )
            except Exception as exc:
                errors.append(
                    f"Scenario {name} failed after {self.current_tick} ticks: {exc}"
                )
            finally:
                teardown = getattr(scenario, "teardown", None)
                if callable(teardown):
                    try:
                        await call(teardown)
                    except Exception as exc:
                        errors.append(f"Teardown failed: {exc}")
        finally:
            self.is_running = False
        results["run"] = context or {"total_ticks": self.current_tick}
        if correlation:
            results["correlation_analysis"] = {
                "status": "not_evaluated",
                "reason": "A single run cannot provide a correlation matrix.",
            }
        result = BenchmarkResult(
            scenario_name=name,
            agent_ids=list(agents),
            metric_names=list(metrics),
            start_time=start,
            end_time=now(),
            duration_seconds=time.perf_counter() - t0,
            results=results,
            errors=errors,
            status=status,
            overall_score=context.get("score"),
        )
        self.results.append(result.to_dict())
        if persist:
            self._write(Path(target), {"benchmark_results": [result.to_dict()]})
        return result

    def _aggregate_results(self, run_results: list[Record]) -> Record:
        return aggregate(run_results)

    async def _load_scenario(self, spec: Record) -> Any:
        key = _id(spec, "type", "id", "name")
        for key_field in ("id", "name", "type"):
            if spec.get(key_field) in self.scenarios:
                return self.scenarios[spec[key_field]]
        from ..scenarios.registry import scenario_registry
        from ..scenarios.base import ScenarioConfig

        try:
            factory = scenario_registry.get(key)
        except (KeyError, ValueError) as exc:
            raise BenchmarkError(f"Scenario {key!r} is not registered") from exc
        if factory is None:
            raise BenchmarkError(f"Unknown scenario: {key}")
        if not inspect.isclass(factory):
            return factory
        if not inspect.signature(factory).parameters:
            return factory()
        values = {
            "name": key,
            "description": "",
            **spec,
            "domain": spec.get("domain") or "general",
        }
        return factory(config=ScenarioConfig(**values))

    async def _load_agent(self, spec: Record) -> Any:
        agent_id = _id(spec, "id", "agent_id", "framework", "type")
        if agent_id in self.agents:
            return self.agents[agent_id]
        from ..agents.registry import agent_registry

        key = _id(spec, "framework", "type", "id", "agent_id")
        agent = await call(agent_registry.create_agent, key, config=deepcopy(spec))
        if agent is None:
            raise BenchmarkError(f"Agent {key!r} is not registered")
        if _id(agent, "agent_id", "id") != agent_id:
            raise BenchmarkError(f"Resolved agent ID differs from {agent_id!r}")
        return agent

    def _requested_metrics(self, config: Record) -> Record:
        requests = config["metrics"]
        if isinstance(requests, dict):
            if "custom_metrics" in requests or "enabled_metrics" in requests:
                # MetricsCollectionConfig groups are labels, custom_metrics are callables.
                if not _flag(requests, "enabled", True):
                    return {}
                requests = requests.get("custom_metrics", [])
            else:
                requests = [
                    k
                    for k, v in requests.items()
                    if v is not False and _flag(v, "enabled", True)
                ]
        if not isinstance(requests, list):
            raise BenchmarkError("metrics must be a mapping or list")
        names = [
            entry if isinstance(entry, str) else _id(entry, "name", "id", "key")
            for entry in requests
            if _flag(entry, "enabled", True)
        ]
        available = dict(self.metrics)
        for name in names:
            if name not in available:
                from ..metrics.registry import metrics_registry

                registered = metrics_registry.get(name)
                if registered is not None:
                    available[name] = registered
        return _select(available, names, "Metric")

    async def _execute_scenario(
        self,
        scenario_config: Record,
        agent_config: Record,
        full_config: Record,
        run_number: int,
    ) -> Record:
        name = _id(scenario_config, "id", "name", "type")
        aid = _id(agent_config, "id", "agent_id", "framework", "type")
        metrics = self._requested_metrics(full_config)
        validators = self._validators(full_config)
        scenario = await self._load_scenario(scenario_config)
        agent = await self._load_agent(agent_config)
        try:
            setup = getattr(scenario, "setup", None)
            if callable(setup):
                params = scenario_config.get(
                    "parameters", setting(setting(scenario, "config"), "parameters", {})
                )
                signature = inspect.signature(setup)
                if "parameters" in signature.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in signature.parameters.values()
                ):
                    await call(setup, parameters=deepcopy(params))
                else:
                    await call(setup)
            services = self._services if getattr(scenario, "uses_market", False) else {}
            output = await call(
                scenario.run, agent=agent, run_number=run_number, **services
            )
            if hasattr(output, "to_dict"):
                output = output.to_dict()
            if not isinstance(output, Mapping) or not output:
                raise BenchmarkError(f"Scenario {name} returned no result")
            if "agent_id" in output and output["agent_id"] != aid:
                raise BenchmarkError(
                    f"Expected agent {aid!r}, received {output['agent_id']!r}"
                )
            if "run_number" in output and output["run_number"] != run_number:
                raise BenchmarkError(f"Scenario {name} returned the wrong run number")
            status = output.get("status")
            if status == "timeout":
                raise asyncio.TimeoutError
            if (
                ("status" in output and status not in ("completed", "success", "ok"))
                or output.get("success", True) is not True
                or output.get("errors")
                or output.get("error")
            ):
                raise BenchmarkError(
                    str(
                        output.get("error")
                        or output.get("errors")
                        or f"Scenario {name} reported failure"
                    )
                )
            measured = numeric_metrics(output.get("metrics"))
            if "score" in output:
                if "score" in measured and measured["score"] != output["score"]:
                    raise BenchmarkError("Scenario and metric scores disagree")
                measured["score"] = finite(output["score"], "score")
            if not measured and "success" not in output and status is None:
                raise BenchmarkError(
                    f"Scenario {name} supplied no measurements or completion status"
                )
            observations = deepcopy(output.get("observations", {}))
            context: Record = {
                "scenario": name,
                "agents": [aid],
                "agent_results": {aid: {"agent_id": aid, "metrics": measured}},
                "events": deepcopy(output.get("events", [])),
                "observations": observations,
                "run_number": run_number,
            }
            if "score" in measured:
                context["score"] = finite(measured["score"], "score")
            readings, problems = await assess(context, metrics, validators)
            for metric_name, reading in readings.items():
                if metric_name == "validation_results":
                    continue
                if (
                    metric_name in measured
                    and measured[metric_name] != reading["value"]
                ):
                    raise BenchmarkError(f"Conflicting measurements for {metric_name}")
                measured[metric_name] = reading["value"]
            row: Record = {
                "status": "failed" if problems else "completed",
                "metrics": measured,
                "metric_results": readings,
                "events": context["events"],
                "observations": observations,
            }
            if problems:
                row["error"] = "; ".join(problems)
            json.dumps(row, allow_nan=False)
            return row
        finally:
            teardown = getattr(scenario, "teardown", None)
            if callable(teardown):
                await call(teardown)

    def _validators(self, options: Any) -> Record:
        names = setting(options, "validators", setting(self.config, "validators"))
        available = {
            key: val
            for key, val in self.validators.items()
            if _flag(setting(val, "config"), "enabled", True)
        }
        enabled = _flag(
            options,
            "enable_validation",
            setting(self.config, "enable_validation", bool(available or names)),
        )
        if not enabled:
            return {}
        validators = _select(available, names, "validator")
        if not validators:
            raise BenchmarkError("Register a validator before enabling validation")
        return validators

    def _validate_configuration(self, config: Record) -> tuple[bool, list[str]]:
        errors = []
        for key in ("benchmark_id", "name", "agents", "scenarios", "metrics"):
            if key not in config:
                errors.append(f"Missing required field: {key}")
        for key in ("agents", "scenarios"):
            items = config.get(key)
            if (
                not isinstance(items, list)
                or not items
                or not all(isinstance(i, dict) for i in items)
            ):
                errors.append(f"{key} needs a nonempty list of mappings")
        return not errors, errors

    async def _plan(self, source: Any) -> BenchmarkResult:
        if hasattr(source, "model_dump"):
            source = source.model_dump(mode="json")
        elif hasattr(source, "to_dict"):
            source = source.to_dict()
        if not isinstance(source, Mapping):
            raise BenchmarkError(
                "Supply a benchmark config or a registered scenario_name"
            )
        cfg = deepcopy(dict(source))
        valid, errors = self._validate_configuration(cfg)
        if not valid:
            raise BenchmarkError("; ".join(errors))
        validate = getattr(self.config_manager, "validate_config", None)
        if callable(validate):
            validation = await call(validate, deepcopy(cfg))
            if isinstance(validation, tuple) and len(validation) == 2:
                valid, errors = validation
            else:
                valid = setting(validation, "is_valid", False)
                errors = setting(validation, "errors", [])
            if valid is not True:
                raise BenchmarkError(str(errors or "Invalid benchmark configuration"))
        if not _flag(cfg, "enabled", True):
            raise BenchmarkError("Benchmark is disabled")
        bid = _id(cfg, "benchmark_id")
        _id(cfg, "name")
        if self.is_running:
            raise BenchmarkError("Wait for the running tick simulation to finish")
        if self.active_runs and (
            self.scenarios
            or self.agents
            or self.metrics
            or self.validators
            or self._services
        ):
            raise BenchmarkError(
                "Use a separate engine for simultaneous plans with shared instances"
            )
        if bid in self.active_runs:
            raise BenchmarkError(f"Benchmark {bid!r} already running")
        options = cfg.get("execution", {})
        environment = cfg.get("environment", {})
        if isinstance(environment, str):
            environment = {}
        if not isinstance(options, dict) or not isinstance(environment, dict):
            raise BenchmarkError("Use mappings for execution and environment settings")
        jobs = [s for s in cfg["scenarios"] if _flag(s, "enabled", True)]
        available = [a for a in cfg["agents"] if _flag(a, "enabled", True)]
        if not jobs or not available:
            raise BenchmarkError("Select at least one enabled scenario and agent")
        agents = available if _flag(options, "run_all_agents", False) else available[:1]
        for spec in jobs:
            _id(spec, "id", "name", "type")
        ids = [_id(spec, "id", "agent_id", "framework", "type") for spec in agents]
        if len(ids) != len(set(ids)):
            raise BenchmarkError("Duplicate agent identifiers in plan")
        self._requested_metrics(cfg)
        self._validators(cfg)
        repeats = options.get("num_runs", options.get("runs_per_scenario", 1))
        if type(repeats) is not int or repeats < 1:
            raise BenchmarkError("num_runs must be a positive integer")
        timeout = _limit(
            options.get("timeout", options.get("timeout_seconds")), "timeout"
        )
        deadline = _limit(
            options.get("max_duration", cfg.get("max_duration")), "max_duration"
        )
        parallel = _flag(
            options,
            "parallel_execution",
            _flag(environment, "parallel_execution", False),
        )
        workers = (
            options.get("max_workers", environment.get("max_workers", 1))
            if parallel
            else 1
        )
        retries = (
            options.get("max_retries", 3)
            if _flag(options, "retry_on_failure", False)
            else 0
        )
        if type(workers) is not int or workers < 1:
            raise BenchmarkError("max_workers must be a positive integer")
        if type(retries) is not int or retries < 0:
            raise BenchmarkError("max_retries must be a nonnegative integer")
        # Registered instances have mutable state. Registry factories can be used in parallel.
        if (
            self.scenarios
            or self.agents
            or self.validators
            or self.metrics
            or self._services
        ):
            workers = 1
        limit = asyncio.Semaphore(workers)
        run = BenchmarkRun(bid, cfg, status=BenchmarkStatus.RUNNING)
        self.active_runs[bid] = run
        calls = [
            (i * repeats + j + 1, s, a)
            for i, s in enumerate(jobs)
            for j in range(repeats)
            for a in agents
        ]
        rows: dict[int, Record] = {}
        started_rows: dict[int, int] = {}

        async def one(index: int, number: int, scenario: Record, agent: Record) -> None:
            async with limit:
                started = time.perf_counter()
                for attempt in range(retries + 1):
                    started_rows[index] = attempt + 1
                    try:
                        row = await asyncio.wait_for(
                            self._execute_scenario(scenario, agent, cfg, number),
                            timeout,
                        )
                    except asyncio.TimeoutError:
                        row = {
                            "status": "timeout",
                            "error": "Scenario timed out",
                            "metrics": {},
                        }
                    except Exception as exc:
                        row = {
                            "status": "failed",
                            "error": str(exc) or type(exc).__name__,
                            "metrics": {},
                        }
                    if row["status"] == "completed" or attempt == retries:
                        break
                rows[index] = {
                    **row,
                    "scenario_id": _id(scenario, "id", "name", "type"),
                    "agent_id": _id(agent, "id", "agent_id", "framework", "type"),
                    "run_number": number,
                    "attempts": attempt + 1,
                    "execution_time": time.perf_counter() - started,
                }

        async def batch() -> None:
            await asyncio.gather(*(one(i, *entry) for i, entry in enumerate(calls)))

        task = asyncio.create_task(batch())
        self._tasks[bid] = task
        try:
            await asyncio.wait_for(task, deadline)
            if any(item["status"] == "timeout" for item in rows.values()):
                run.status = BenchmarkStatus.TIMEOUT
            elif any(item["status"] != "completed" for item in rows.values()):
                run.status = BenchmarkStatus.FAILED
            else:
                run.status = BenchmarkStatus.COMPLETED
        except asyncio.TimeoutError:
            run.status = BenchmarkStatus.TIMEOUT
        except Exception:
            run.status = BenchmarkStatus.FAILED
            raise
        except asyncio.CancelledError:
            if run.status != BenchmarkStatus.STOPPED:
                run.status = BenchmarkStatus.STOPPED
                raise
        finally:
            for i, (seq, spec, agent) in enumerate(calls):
                if i not in rows:
                    rows[i] = {
                        "status": run.status.value,
                        "metrics": {},
                        "error": f"Plan {run.status.value} before completion",
                        "agent_id": _id(agent, "id", "agent_id", "framework", "type"),
                        "scenario_id": _id(spec, "id", "name", "type"),
                        "run_number": seq,
                        "attempts": started_rows.get(i, 0),
                    }
                run.add_run_result(rows[i])
            run.end_time = now()
            self._tasks.pop(bid, None)
            self.active_runs.pop(bid, None)
            self.completed_runs.append(run)
        report = self._result(run)
        self.results.append(report.to_dict())
        return report

    def _result(self, run: BenchmarkRun) -> BenchmarkResult:
        rows = deepcopy(run.run_results)
        aggregates = aggregate(rows)
        agents = list(
            dict.fromkeys(item["agent_id"] for item in rows if item.get("attempts"))
        )
        names = list(
            dict.fromkeys(key for item in rows for key in item.get("metrics", {}))
        )
        return BenchmarkResult(
            benchmark_id=run.benchmark_id,
            agent_ids=agents,
            metric_names=names,
            status=run.status,
            start_time=run.start_time,
            end_time=run.end_time,
            overall_score=aggregates["overall_score"],
            errors=[
                f"{item['scenario_id']} / {item['agent_id']}: {item['error']}"
                for item in rows
                if item.get("error")
            ],
            config={"benchmark_id": run.benchmark_id, "name": run.config["name"]},
            results={"scenario_results": rows, "aggregates": aggregates},
            metadata={
                "planned_runs": len(rows),
                "completed_runs": aggregates["completed"],
            },
        )

    @staticmethod
    def _write(target: Path, record: Record) -> None:
        """Validate all data before replacing an existing report."""
        data = json.dumps(record, allow_nan=False, indent=2) + "\n"
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_text(data, encoding="utf-8")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)

    async def save_results(self) -> Path:
        """Save the latest finished plan without embedding arbitrary agent options."""
        if not self.completed_runs:
            raise BenchmarkError("No completed runs to save")
        run = self.completed_runs[-1]
        bid = run.benchmark_id
        if bid in (".", "..") or any(char in bid for char in '/\\:*?"<>|\0'):
            raise BenchmarkError(
                "Use a single filename-safe benchmark_id to save results"
            )
        getter = getattr(self.config_manager, "get_output_path", None)
        base = (
            await call(getter)
            if callable(getter)
            else run.config.get("execution", {}).get("output_dir", "./results")
        )
        target = Path(base) / f"{bid}.json"
        self._write(target, self._result(run).to_dict())
        return target

    def get_summary(self) -> Record:
        if not self.completed_runs:
            return {}
        result = self._result(self.completed_runs[-1])
        return {
            "total_duration_seconds": result.duration_seconds,
            "agents_tested": result.agent_ids,
            "status": result.status.value,
            **result.results["aggregates"],
            "scenario_results": result.results["scenario_results"],
        }

    @staticmethod
    def _status(run: BenchmarkRun) -> Record:
        return {
            "benchmark_id": run.benchmark_id,
            "status": run.status,
            "start_time": run.start_time,
            "end_time": run.end_time,
        }

    def get_benchmark_status(self, benchmark_id: str) -> Record:
        run = self.active_runs.get(benchmark_id)
        if run is None:
            run = next(
                (
                    entry
                    for entry in reversed(self.completed_runs)
                    if entry.benchmark_id == benchmark_id
                ),
                None,
            )
        if run is not None:
            return self._status(run)
        return {"benchmark_id": benchmark_id, "status": BenchmarkStatus.NOT_FOUND}

    def list_benchmarks(self) -> list[Record]:
        return [
            self._status(entry)
            for entry in (*self.completed_runs, *self.active_runs.values())
        ]

    def stop_benchmark(self, benchmark_id: str) -> bool:
        """Request cancellation on the running event loop. The plan owns teardown."""
        task = self._tasks.get(benchmark_id)
        if (
            not task
            or task.done()
            or self.active_runs[benchmark_id].status != BenchmarkStatus.RUNNING
        ):
            return False
        self.active_runs[benchmark_id].status = BenchmarkStatus.STOPPED
        return task.cancel()

    def cleanup_completed_runs(self, max_age_days: int = 30) -> None:
        if max_age_days < 0:
            raise BenchmarkError("max_age_days must be nonnegative")
        cutoff = now() - timedelta(days=max_age_days)
        self.completed_runs[:] = [
            run
            for run in self.completed_runs
            if (run.end_time or run.start_time) >= cutoff
        ]
