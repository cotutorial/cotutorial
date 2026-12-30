# SPDX-License-Identifier: Apache-2.0
"""Unit tests for read-only CoTutorial source vs installed runtime parity preflight."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import venv
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from cotutorial.repo_registry import build_repo_registry, refresh_repo_registry
from cotutorial.runtime_parity import (
    RUNTIME_PARITY_SCHEMA,
    _discovery_snapshot,
    collect_installed_snapshot,
    collect_source_snapshot,
    compare_runtime_snapshots,
    handle_runtime_parity,
    render_runtime_parity_markdown,
)


def _matching_snapshot() -> dict:
    return {
        "version": "0.12.0",
        "pythonVersion": "3.13.12",
        "manifestSha256": "eae9bab8f4baec17b162756c5b1e0db12864a4ce331afcb6d29202477a2f7500",
        "cliFlags": [
            "--domain-name",
            "--help",
            "--include-dockuri-v1",
            "--json",
            "--markdown",
            "--max-operations-per-partition",
            "--output",
            "--partitioned",
            "--root",
            "--ttl-seconds",
        ],
        "operationIds": [f"op:{i}" for i in range(27)],
        "catalogDigest": "sha256:" + "a" * 64,
    }


def test_matching_snapshots_return_parity_ok() -> None:
    snap = _matching_snapshot()
    report = compare_runtime_snapshots(snap, dict(snap), subcommand="repo-registry")
    assert report["schema"] == RUNTIME_PARITY_SCHEMA
    assert report["verdict"] == "PARITY_OK"
    assert report["drifts"] == []
    assert report["mutatesActiveVenv"] is False
    assert report["grantsAuthority"] is False
    assert report["advisoryOnly"] is True
    assert report["discoveryParity"]["catalogDigestMatch"] is True
    assert report["reportDigest"].startswith("sha256:")


def test_missing_cli_flags_and_operations_block_parity() -> None:
    source = _matching_snapshot()
    installed = dict(source)
    installed["cliFlags"] = [
        "--help",
        "--include-dockuri-v1",
        "--json",
        "--output",
        "--root",
        "--ttl-seconds",
    ]
    installed["operationIds"] = [f"op:{i}" for i in range(21)]
    installed["catalogDigest"] = "sha256:" + "b" * 64

    report = compare_runtime_snapshots(source, installed, subcommand="repo-registry")
    assert report["verdict"] == "PARITY_BLOCKED"
    assert report["cliParity"]["missingInInstalled"] == [
        "--domain-name",
        "--markdown",
        "--max-operations-per-partition",
        "--partitioned",
    ]
    assert report["discoveryParity"]["sourceOperationCount"] == 27
    assert report["discoveryParity"]["installedOperationCount"] == 21
    assert len(report["discoveryParity"]["missingOperationIdsInInstalled"]) == 6
    assert report["discoveryParity"]["catalogDigestMatch"] is False
    drift_kinds = {row["kind"] for row in report["drifts"]}
    assert {"cli_flags_mismatch", "operation_catalog_mismatch", "catalog_digest_mismatch"} <= drift_kinds


def test_version_and_manifest_mismatch_block_parity() -> None:
    source = _matching_snapshot()
    installed = dict(source)
    installed["version"] = "0.11.0"
    installed["manifestSha256"] = "0" * 64
    report = compare_runtime_snapshots(source, installed)
    assert report["verdict"] == "PARITY_BLOCKED"
    drift_kinds = {row["kind"] for row in report["drifts"]}
    assert "version_mismatch" in drift_kinds
    assert "manifestSha256_mismatch" in drift_kinds


def test_missing_unknown_fields_fail_closed() -> None:
    source = {
        "version": None,
        "pythonVersion": "3.13.12",
        "manifestSha256": "",
        "cliFlags": [],
    }
    installed = {
        "version": "0.12.0",
        "pythonVersion": "3.13.12",
        "manifestSha256": None,
        "cliFlags": ["--help"],
    }
    report = compare_runtime_snapshots(source, installed)
    assert report["verdict"] == "PARITY_BLOCKED"
    drift_kinds = {row["kind"] for row in report["drifts"]}
    assert {"unknown_version", "unknown_manifestSha256", "unknown_cli_flags"} <= drift_kinds


def test_markdown_renderer_and_host_path_redaction() -> None:
    source = _matching_snapshot()
    installed = dict(source)
    installed["version"] = "0.11.9"
    report = compare_runtime_snapshots(source, installed)
    md = render_runtime_parity_markdown(report)
    assert "# CoTutorial Runtime Parity Preflight" in md
    assert "`PARITY_BLOCKED`" in md
    assert "version_mismatch" in md
    assert "/ho" + "me/" not in md


def test_collect_source_snapshot_on_repo() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    snap = collect_source_snapshot(repo_root, subcommand="repo-registry", python_executable=sys.executable)
    assert snap["version"]
    assert snap["pythonVersion"]
    assert snap["manifestSha256"]
    assert "--partitioned" in snap["cliFlags"]
    assert "--markdown" in snap["cliFlags"]
    # The release check runs this test from the installed wheel. It must
    # catch a packaging omission even if the synthetic RECORD tests pass.
    if os.environ.get("COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS") == "1":
        binary = Path(sys.executable).with_name("cotutorial.exe" if os.name == "nt" else "cotutorial")
        installed = collect_installed_snapshot(binary)
        assert installed["manifestSha256"] == snap["manifestSha256"]
        assert compare_runtime_snapshots(snap, installed)["verdict"] == "PARITY_OK"


@pytest.fixture
def installed_layout(tmp_path, monkeypatch):
    """Run the actual isolated metadata probe against a minimal wheel layout."""
    root = tmp_path / "env"
    venv.EnvBuilder(with_pip=False, symlinks=os.name == "posix").create(root)
    python = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    # Resolving the interpreter symlink would leave the venv. Match the
    # installed layout with a separate entry point beside the interpreter.
    binary = python.with_name("cotutorial.exe" if os.name == "nt" else "cotutorial")
    binary.touch(mode=0o700)
    site = Path(subprocess.check_output(
        [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    ).strip())
    package = site / "cotutorial"
    package.mkdir()
    (package / "__init__.py").write_bytes(b"")
    info = site / "cotutorial-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: cotutorial\nVersion: 1.0\n", encoding="utf-8")
    shared = root / "share" / "cotutorial" / "dockuri.json"
    shared.parent.mkdir(parents=True)

    def record(*paths):
        names = [Path(os.path.relpath(path, site)).as_posix() for path in paths]
        (info / "RECORD").write_text(
            "cotutorial/__init__.py,,\n" + "".join(f"{name},,\n" for name in names),
            encoding="utf-8",
        )

    monkeypatch.setattr("cotutorial.runtime_parity._collect_cli_flags", lambda *a, **k: ["--help"])
    return binary, shared, package / "dockuri.json", record


def test_installed_manifest_uses_recorded_bytes_and_detects_drift(installed_layout) -> None:
    binary, shared, _, record = installed_layout
    data = b'{"revision":1}\r\n'
    shared.write_bytes(data)
    record(shared)
    installed = collect_installed_snapshot(binary)
    assert installed["manifestSha256"] == hashlib.sha256(data).hexdigest()
    assert installed["manifestPath"] == "dockuri.json"
    assert compare_runtime_snapshots(installed, installed)["verdict"] == "PARITY_OK"

    shared.write_bytes(b'{"revision":2}\n')
    drift = compare_runtime_snapshots(installed, collect_installed_snapshot(binary))
    assert drift["verdict"] == "PARITY_BLOCKED"
    assert [row["kind"] for row in drift["drifts"]] == ["manifestSha256_mismatch"]
    assert drift["grantsAuthority"] is False


def test_installed_manifest_requires_unambiguous_ownership(installed_layout) -> None:
    binary, shared, local, record = installed_layout
    record(shared)
    assert collect_installed_snapshot(binary)["manifestSha256"] is None
    shared.write_bytes(b"{}")
    local.write_bytes(b"{}")
    record()
    assert collect_installed_snapshot(binary)["manifestSha256"] is None
    record(shared, local)
    assert collect_installed_snapshot(binary)["manifestSha256"] is None
    record(local)
    assert collect_installed_snapshot(binary)["manifestSha256"] == hashlib.sha256(b"{}").hexdigest()


def test_catalog_comparison_keeps_both_seals_and_verifies_the_same_instant(tmp_path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = now - timedelta(seconds=2)
    source = build_repo_registry([tmp_path], now=start)
    installed = build_repo_registry([tmp_path], now=now)
    original = json.dumps(installed, sort_keys=True)
    left = {**_matching_snapshot(), **_discovery_snapshot(source, start)}
    right = {**_matching_snapshot(), **_discovery_snapshot(installed, start)}
    report = compare_runtime_snapshots(left, right)
    assert report["verdict"] == "PARITY_OK"
    proof = report["discoveryParity"]
    assert proof["sourceObservedDigest"] == source["apiFitCatalog"]["catalogDigest"]
    assert proof["installedObservedDigest"] == installed["apiFitCatalog"]["catalogDigest"]
    assert proof["sourceObservedDigest"] != proof["installedObservedDigest"]
    assert proof["catalogDigestMatch"] and proof["comparisonTime"] == start.isoformat()
    assert json.dumps(installed, sort_keys=True) == original

    shorter = refresh_repo_registry(installed, now=now, ttl_seconds=60)
    drift = compare_runtime_snapshots(left, {**right, **_discovery_snapshot(shorter, start)})
    assert drift["verdict"] == "PARITY_BLOCKED"
    assert "catalog_digest_mismatch" in {d["kind"] for d in drift["drifts"]}
    different = {**right, "comparisonTime": now.isoformat()}
    assert compare_runtime_snapshots(left, different)["verdict"] == "PARITY_BLOCKED"
    assert compare_runtime_snapshots(left, {**right, "observedDigest": None})["verdict"] == "PARITY_BLOCKED"


@pytest.mark.parametrize(
    "change", ["seal", "expiry", "stale", "authority", "time", "stale_observation", "missing_observation_time"],
)
def test_invalid_catalog_cannot_be_resealed_for_parity(tmp_path, change) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    seen = now - timedelta(hours=1) if change == "stale" else now
    registry = build_repo_registry([tmp_path], now=seen)
    if change == "seal":
        registry["apiFitCatalog"]["catalogDigest"] = "sha256:" + "a" * 64
    elif change == "expiry":
        registry = refresh_repo_registry(registry, now=now - timedelta(seconds=10))
    elif change == "authority":
        registry["apiFitCatalog"]["executionAllowed"] = True
    elif change == "time":
        del registry["generatedAt"]
    elif change == "stale_observation":
        registry["repositories"] = [{
            "observedAt": (now - timedelta(hours=1)).isoformat(), "observationTtlSeconds": 300,
        }]
    elif change == "missing_observation_time":
        registry["repositories"] = [{"observationTtlSeconds": 300}]
    snapshot = {**_matching_snapshot(), **_discovery_snapshot(registry, seen)}
    assert snapshot["catalogDigest"] is None
    assert compare_runtime_snapshots(snapshot, snapshot)["verdict"] == "PARITY_BLOCKED"


def test_handle_runtime_parity_exit_codes(monkeypatch, capsys) -> None:
    snap = _matching_snapshot()
    drifted = dict(snap)
    drifted["version"] = "0.11.0"

    monkeypatch.setattr("cotutorial.runtime_parity.collect_source_snapshot", lambda *a, **k: snap)
    monkeypatch.setattr("cotutorial.runtime_parity.collect_installed_snapshot", lambda *a, **k: snap)
    args = Namespace(source_root=".", installed_bin=None, subcommand="repo-registry", probe_root=[], json=True, markdown=False)
    rc_ok = handle_runtime_parity(args)
    out_ok = json.loads(capsys.readouterr().out)
    assert rc_ok == 0
    assert out_ok["verdict"] == "PARITY_OK"

    monkeypatch.setattr("cotutorial.runtime_parity.collect_installed_snapshot", lambda *a, **k: drifted)
    rc_blocked = handle_runtime_parity(args)
    out_blocked = json.loads(capsys.readouterr().out)
    assert rc_blocked == 1
    assert out_blocked["verdict"] == "PARITY_BLOCKED"

    args_md = Namespace(source_root=".", installed_bin=None, subcommand="repo-registry", probe_root=[], json=False, markdown=True)
    rc_md = handle_runtime_parity(args_md)
    assert rc_md == 1
    assert "PARITY_BLOCKED" in capsys.readouterr().out
