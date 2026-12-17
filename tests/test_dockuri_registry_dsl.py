from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "src/registry/dockuri.registry.policy"
SOURCE = ROOT / "dockuri.json"
PROJECTION = ROOT / "src/registry/generated/dockuri.projection.json"
SIDECAR = ROOT / "src/registry/generated/dockuri.projection.json.meta.json"
TOON = ROOT / "src/registry/generated/dockuri.toon"


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _find_registry_src() -> Path | None:
    for parent in ROOT.parents:
        candidate = parent / "wellmanifest" / "registry" / "src"
        if candidate.is_dir():
            return candidate
    return None


def _expected_keys() -> list[str]:
    doc = json.loads(SOURCE.read_text(encoding='utf-8'))
    return [item['uri'] for item in doc['processes']]


def test_registry_projection_parity_and_sidecar() -> None:
    assert PROJECTION.is_file()
    assert SIDECAR.is_file()
    assert TOON.is_file()

    proj = json.loads(PROJECTION.read_text(encoding="utf-8"))
    meta = json.loads(SIDECAR.read_text(encoding="utf-8"))

    expected = sorted(_expected_keys())
    actual = sorted(entry['uri'] for entry in proj["entries"])
    assert actual == expected
    assert meta["entryCount"] == len(expected)
    assert meta["artifactSha256"] == _sha256(PROJECTION)
    assert meta["specSha256"] == _sha256(SPEC)
    assert meta["extraArtifacts"][0]["artifactSha256"] == _sha256(TOON)


def test_projection_pins_the_current_dockuri_source() -> None:
    """Catch a dockuri.json edit (e.g. a release bump) without the registry compiler.

    Rebuild with: wellmanifest_registry.cli build src/registry/dockuri.registry.policy --root .
    """
    proj = json.loads(PROJECTION.read_text(encoding="utf-8"))
    pins = {entry["content_sha256"] for entry in proj["entries"] if entry["source_path"] == "dockuri.json"}
    assert pins == {_sha256(SOURCE)}, "dockuri.json changed: regenerate src/registry/generated"


def test_registry_policy_dsl_check_when_compiler_available() -> None:
    registry_src = _find_registry_src()
    if registry_src is None:
        pytest.skip("wellmanifest/registry checkout not found next to this repository")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(registry_src)
    res = subprocess.run(
        [sys.executable, "-m", "wellmanifest_registry.cli", "check", str(SPEC), "--root", str(ROOT)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "REGISTRY-CHECK-PASS" in res.stdout
