# SPDX-License-Identifier: Apache-2.0
"""Unit tests for read-only CoTutorial source vs installed runtime parity preflight."""

from __future__ import annotations

import json
import sys
from argparse import Namespace
from pathlib import Path

from cotutorial.runtime_parity import (
    RUNTIME_PARITY_SCHEMA,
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
