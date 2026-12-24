"""Check the freshly built FBA-Bench wheel outside the source tree."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def probe() -> dict[str, object]:
    """Run in an isolated child with the packaged modules ahead of dependencies."""
    root = Path.cwd().resolve()
    project = Path(__file__).resolve().parents[1]
    sys.path[:] = [str(root)] + [
        entry
        for entry in sys.path
        if Path(entry).resolve() not in (project, project / "src")
    ]
    import benchmarking.validators as validators
    import fba_bench_api.main as api
    import fba_bench_api.api.routes.templates as templates
    import fba_bench_core.benchmarking as compatibility
    import fba_bench_core.simulation_orchestrator as simulation
    import services.dashboard_api_service as dashboard
    import scenarios.scenario_config as catalogue
    import scenarios.scenario_engine as engine

    modules = (
        validators,
        api,
        compatibility,
        simulation,
        dashboard,
        templates,
        catalogue,
        engine,
    )
    for module in modules:
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError(f"{module.__name__} was imported outside this wheel")
    names = validators.list_validators()
    if "determinism_check" not in names:
        raise RuntimeError(f"Missing determinism_check, found {names}")
    result = validators.ReproducibilityValidator().validate_reproducibility(
        reference_results={"sales": [1]}, current_results={"sales": [1]}
    )
    if not result.overall_reproducible:
        raise RuntimeError("An identical sales record failed validation")
    examples = templates.example_templates().templates
    if {item.name for item in examples} != {"t2-fixed.yaml", "t2-seller.yaml"}:
        raise RuntimeError("Missing public T2 market templates in the wheel")
    manager = catalogue.ScenarioConfigManager()
    scenarios = [
        item.config_data["scenario_name"]
        for tier in range(4)
        for item in manager.get_scenarios_by_tier(tier)
    ]
    if len(set(scenarios)) != 13 or len(scenarios) != len(manager.available_scenarios):
        raise RuntimeError("Check the bundled YAML scenarios and tier mapping")
    engine.ScenarioEngine().load_scenario("scenarios/tier_1_moderate.yaml")
    operations = [
        (method, route.path)
        for route in api.app.routes
        for method in getattr(route, "methods", ())
    ]
    if len(operations) != len(set(operations)):
        raise RuntimeError("Duplicate HTTP route in the wheel")
    count = len(api.app.routes)
    if not count or len(api.get_app().routes) != count:
        raise RuntimeError("The ASGI factory produced inconsistent route counts")
    return {
        "imports": [m.__name__ for m in modules],
        "routes": count,
        "scenarios": len(scenarios),
        "examples": [item.name for item in examples],
        "validators": names,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "wheel",
        nargs="?",
        type=Path,
        help="Wheel from poetry build -f wheel. Defaults to the only FBA wheel under dist/",
    )
    parser.add_argument("--json", action="store_true", help="Emit a structured summary")
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe()))
        return 0
    wheels = [args.wheel] if args.wheel else list(Path("dist").glob("fba_bench-*.whl"))
    if len(wheels) != 1 or not wheels[0].is_file():
        parser.error("Build with poetry build -f wheel and pass the exact .whl path")
    wheel = wheels[0].resolve()
    env = dict(os.environ)
    env.update(
        TESTING="true",
        DATABASE_URL="sqlite:///:memory:",
        OTEL_SDK_DISABLED="true",
        OTEL_EXPORTER_OTLP_ENDPOINT="",
    )
    with tempfile.TemporaryDirectory(prefix="fba-wheel-") as target:
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(target)
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--probe"],
            cwd=target,
            env=env,
            text=True,
            errors="replace",
            capture_output=True,
            timeout=90,
        )
    if proc.returncode:
        error = (proc.stderr or proc.stdout).strip().splitlines()[-1:]
        message = (
            f"{wheel.name} failed. Check package imports and rebuild. {' '.join(error)}"
        )
        print(json.dumps({"error": message}) if args.json else message, file=sys.stderr)
        return 1
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    if args.json:
        print(json.dumps({"wheel": wheel.name, **result}))
    else:
        print(
            f"{wheel.name} passed with {len(result['imports'])} imports, {len(result['validators'])} validators and {result['routes']} routes."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
