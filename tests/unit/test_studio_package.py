"""Validate the downloadable artifact from its own files, outside the checkout."""

import json
import os
import subprocess
import sys
import zipfile

from tools.portable_studio import FOLDER, OUTPUT, build, contents, matches


def test_portable_studio_distribution(tmp_path):
    assert matches(), "Rebuild the Studio ZIP with python generate_github_pages.py"
    with zipfile.ZipFile(OUTPUT) as archive:
        archive.extractall(tmp_path)

    # Ignore system packages, user site packages and the project checkout.
    folder = tmp_path / FOLDER
    environment = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "TEMP", "TMP", "WINDIR", "SYSTEMROOT", "COMSPEC"}
    }
    result = subprocess.run(
        [sys.executable, "-B", "-S", "scripts/studio.py", "--check", "--json"],
        check=True,
        cwd=folder,
        env=environment,
        capture_output=True,
        timeout=60,
    )
    assert json.loads(result.stdout) == {"ok": True, "runs": 9}
    for path in ["LICENSE", "README.md", "FBA-Studio.cmd", "docs/STARTUP.md"]:
        assert (folder / path).is_file()
    assert b"\r\n" in (folder / "FBA-Studio.cmd").read_bytes()
    assert not (folder / "docs/studio/web-sim.js").exists()


def test_archive_check_rejects_missing_changed_and_unexpected_entries(tmp_path):
    target = tmp_path / "test.zip"
    assert not matches(target)
    build(target)
    assert matches(target)
    original = target.read_bytes()
    build(target)
    assert original == target.read_bytes()
    for mutation in ("missing", "changed", "unexpected"):
        files = contents()
        name = f"{FOLDER}/LICENSE"
        if mutation == "missing":
            del files[name]
        elif mutation == "changed":
            files[name] = b"X" * len(files[name])
        else:
            files["unexpected.txt"] = b"extra"
        with zipfile.ZipFile(target, "w") as archive:
            for key, body in files.items():
                archive.writestr(key, body)
        assert not matches(target)
