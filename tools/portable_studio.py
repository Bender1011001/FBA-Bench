"""Build the small, offline Studio distribution from a fixed set of text files."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from scripts.studio import ASSETS

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "FBA-Bench-Studio"
OUTPUT = ROOT / "docs" / f"{FOLDER}.zip"


def contents() -> dict[str, bytes]:
    """Use the local server's asset list. Browser-only Python files stay online."""
    paths = [
        "FBA-Studio.cmd",
        "LICENSE",
        "docs/STARTUP.md",
        "scripts/studio.py",
        "scripts/studio_model.py",
        "scripts/studio_trials.py",
        "scripts/run_t2_agentic_sim.py",
        "experiments/studio-settings.json",
        "experiments/t2_inventory.json",
        *(f"docs/studio/{name}" for name in ASSETS),
    ]
    files = {}
    for relative in [*paths, "site/portable.md.in"]:
        name = "README.md" if relative == "site/portable.md.in" else relative
        data = (ROOT / relative).read_bytes().replace(b"\r\n", b"\n")
        if name.endswith(".cmd"):
            data = data.replace(b"\n", b"\r\n")
        files[f"{FOLDER}/{name}"] = data
    return dict(sorted(files.items()))


def matches(path: Path = OUTPUT) -> bool:
    """Check names and bytes independent of the local zlib version."""
    expected = contents()
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.namelist() == list(expected) and all(
                archive.getinfo(name).file_size == len(body)
                and archive.read(name) == body
                for name, body in expected.items()
            )
    except (OSError, zipfile.BadZipFile, EOFError, RuntimeError):
        return False


def build(path: Path = OUTPUT) -> None:
    """Leave an up-to-date archive untouched, including on Windows checkouts."""
    if matches(path):
        return
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, body in contents().items():
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(
                entry, body, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    path.write_bytes(out.getvalue())
