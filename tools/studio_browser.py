"""Package the standard-library portion of the T2 runner for browser Python."""

import ast
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _through(name: str, definition: str) -> str:
    """Include a module up to the end of a particular top-level definition."""
    source = (SCRIPTS / name).read_text(encoding="utf-8")
    nodes = ast.parse(source).body
    end = next(
        node.end_lineno
        for node in nodes
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == definition
    )
    if end is None:
        raise ValueError(f"Could not locate the end of {definition} in {name}")
    return "\n".join(source.splitlines()[:end]) + "\n"


def engine_sources() -> bytes:
    """Keep provider code and the file-backed archive out of the browser."""
    modules = {
        "run_t2_agentic_sim.py": _through("run_t2_agentic_sim.py", "MarketSim"),
        "studio_model.py": _through("studio_model.py", "simulate"),
    }
    return (json.dumps(modules, separators=(",", ":")) + "\n").encode()
