"""Zero-skip tests for Wellman isolated Git-fixture discrimination probe helpers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from cotutorial import runner, wellman_gate_probe
from cotutorial.models import Tutorial
from cotutorial.wellman_gate_probe import (
    DISCRIMINATION_SCHEMA,
    TUTORIAL_SCHEMA,
    build_isolated_fleet_check_plan,
    classify_wellman_probe_outcome,
    evaluate_fixture_discrimination,
    validate_git_fixture_root,
)


def _setup_fixture_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    # Isolate _TMP_ROOT so tests remain deterministic even when CI clones below /tmp.
    simulated_tmp = tmp_path / "simulated-tmp"
    simulated_tmp.mkdir()
    monkeypatch.setattr(wellman_gate_probe, "_TMP_ROOT", simulated_tmp.resolve())

    valid_repo = tmp_path / "valid-repo"
    (valid_repo / ".git").mkdir(parents=True)
    non_git = tmp_path / "non-git-dir"
    non_git.mkdir()
    return simulated_tmp, valid_repo, non_git


def test_validate_git_fixture_root_enforces_git_non_tmp_and_no_symlink(tmp_path, monkeypatch):
    simulated_tmp, valid_repo, non_git = _setup_fixture_roots(tmp_path, monkeypatch)

    inside_tmp = simulated_tmp / "inside-tmp"
    (inside_tmp / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="GOV-WORKTREE-ADMISSION-001"):
        validate_git_fixture_root(inside_tmp)

    link = tmp_path / "repo-link"
    link.symlink_to(valid_repo)
    with pytest.raises(ValueError, match="GOV-WORKTREE-ADMISSION-001"):
        validate_git_fixture_root(link)

    with pytest.raises(ValueError, match="GOV-WORKTREE-ADMISSION-005"):
        validate_git_fixture_root(non_git)

    assert validate_git_fixture_root(valid_repo) == valid_repo.resolve()


def test_build_isolated_fleet_check_plan_is_read_only_and_valid(tmp_path, monkeypatch):
    _, valid_repo, _ = _setup_fixture_roots(tmp_path, monkeypatch)
    plan = build_isolated_fleet_check_plan(valid_repo)
    assert plan["schema"] == TUTORIAL_SCHEMA
    assert len(plan["steps"]) == 2
    for step in plan["steps"]:
        assert step["actor"] == "machine"
        assert step["kind"] == "read"
        assert step["requires_grant"] is False
        assert step["bang_commands"] == []
        assert step["probe"]["type"] == "shell"

    tut = Tutorial.from_dict(plan)
    assert len(tut.steps) == 2

    plan_path = tmp_path / "isolated-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    loaded, waves = runner.plan_tutorial(str(plan_path))
    assert loaded.plan_hash == tut.plan_hash
    assert [entry["wave"] for entry in waves] == [0, 1]


def test_classify_wellman_probe_outcome_distinguishes_all_states():
    precond = classify_wellman_probe_outcome(
        returncode=1,
        payload={
            "findings": [
                {"code": "GOV-WORKTREE-ADMISSION-005", "severity": "ERROR"},
            ]
        },
    )
    assert precond["classification"] == "PRECONDITION_FAILURE"
    assert precond["preconditionCodes"] == ["GOV-WORKTREE-ADMISSION-005"]
    assert precond["execution_authority"] is False
    assert precond["executionAllowed"] is False

    compliant = classify_wellman_probe_outcome(
        returncode=0,
        payload={"valid": True, "repositories": [{"repository": "example/ok", "findings": []}]},
        receipt={
            "schema": "cotutorial.run-receipt/v1",
            "runId": "run_ok_1",
            "planSha256": "a" * 64,
            "overallStatus": "completed",
        },
    )
    assert compliant["classification"] == "COMPLIANT"
    assert compliant["receiptVerified"] is True
    assert compliant["receiptStatus"] == "completed"

    unverified = classify_wellman_probe_outcome(
        returncode=0,
        payload={"valid": True, "repositories": [{"repository": "example/ok", "findings": []}]},
        receipt={"schema": "cotutorial.run-receipt/v1", "overallStatus": "completed"},
    )
    assert unverified["classification"] == "INCONCLUSIVE"
    assert unverified["receiptVerified"] is False

    noncompliant = classify_wellman_probe_outcome(
        returncode=1,
        payload={
            "valid": False,
            "repositories": [
                {
                    "repository": "example/bad",
                    "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
                }
            ],
        },
    )
    assert noncompliant["classification"] == "NONCOMPLIANT"
    assert noncompliant["errorCodes"] == ["GOV-MANIFEST-MISSING"]
    assert noncompliant["preconditionCodes"] == []

    assert classify_wellman_probe_outcome(
        returncode=1, payload=None, timed_out=True
    )["classification"] == "INCONCLUSIVE"
    assert classify_wellman_probe_outcome(
        returncode=0, payload=None
    )["classification"] == "INCONCLUSIVE"


def test_evaluate_fixture_discrimination_gates_on_preconditions_and_timeouts():
    both_precond = evaluate_fixture_discrimination(
        classify_wellman_probe_outcome(
            returncode=1,
            payload={"findings": [{"code": "GOV-WORKTREE-ADMISSION-005", "severity": "ERROR"}]},
        ),
        classify_wellman_probe_outcome(
            returncode=1,
            payload={"findings": [{"code": "GOV-WORKTREE-ADMISSION-005", "severity": "ERROR"}]},
        ),
        wellman_version="0.29.1",
        cotutorial_revision="c8a0e20",
    )
    assert both_precond["schema"] == DISCRIMINATION_SCHEMA
    assert both_precond["discriminated"] is False
    assert both_precond["preconditionFailures"] == ["GOV-WORKTREE-ADMISSION-005"]

    timed_out = evaluate_fixture_discrimination(
        classify_wellman_probe_outcome(returncode=1, payload=None, timed_out=True),
        classify_wellman_probe_outcome(
            returncode=1,
            payload={
                "valid": False,
                "repositories": [
                    {
                        "repository": "example/bad",
                        "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
                    }
                ],
            },
        ),
        wellman_version="0.29.1",
        cotutorial_revision="c8a0e20",
    )
    assert timed_out["discriminated"] is False

    good = evaluate_fixture_discrimination(
        classify_wellman_probe_outcome(
            returncode=0,
            payload={"valid": True, "repositories": [{"repository": "example/ok", "findings": []}]},
        ),
        classify_wellman_probe_outcome(
            returncode=1,
            payload={
                "valid": False,
                "repositories": [
                    {
                        "repository": "example/bad",
                        "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
                    }
                ],
            },
        ),
        wellman_version="0.29.1",
        cotutorial_revision="c8a0e20",
    )
    assert good["discriminated"] is True
    assert good["preconditionFailures"] == []
    assert good["execution_authority"] is False
    assert good["executionAllowed"] is False
    assert good["acceptance_granted"] is False
    assert good["auto_import"] is False
    assert good["production_gate"] == "HOLD"


def _write_probe_plan(tmp_path: Path, name: str, payload: dict) -> Path:
    cmd = f"{sys.executable} -c \"import json; print(json.dumps({payload!r}))\""
    plan = {
        "schema": TUTORIAL_SCHEMA,
        "id": f"fixture-probe-{name}",
        "title": f"Fixture probe {name}",
        "steps": [
            {
                "id": "check-fleet",
                "title": "Run deterministic fixture probe",
                "actor": "machine",
                "kind": "read",
                "depends_on": [],
                "probe": {"type": "shell", "command": cmd},
                "bang_links": [],
                "bang_commands": [],
                "boundary_code": None,
                "requires_grant": False,
                "status": "pending",
                "human_input": {},
                "actions": [{"cmd": cmd, "expect": {"exit": 0}}],
                "triggers": [],
                "sensors": [],
                "description": "Emit deterministic fixture JSON.",
            }
        ],
    }
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def test_runner_receipt_roundtrip_discriminates_compliant_and_noncompliant(tmp_path):
    compliant_payload = {
        "valid": True,
        "repositories": [{"repository": "example/compliant", "findings": []}],
    }
    noncompliant_payload = {
        "valid": False,
        "repositories": [
            {
                "repository": "example/noncompliant",
                "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
            }
        ],
    }
    ok_plan = _write_probe_plan(tmp_path, "compliant", compliant_payload)
    bad_plan = _write_probe_plan(tmp_path, "noncompliant", noncompliant_payload)
    ok_receipt_path = tmp_path / "ok-receipt.json"
    bad_receipt_path = tmp_path / "bad-receipt.json"

    _, ok_run = runner.run_tutorial(
        str(ok_plan),
        executor="shell",
        allow_shell_probes=True,
        use_llm=False,
        receipt_out=str(ok_receipt_path),
    )
    _, bad_run = runner.run_tutorial(
        str(bad_plan),
        executor="shell",
        allow_shell_probes=True,
        use_llm=False,
        receipt_out=str(bad_receipt_path),
    )
    ok_receipt = json.loads(ok_receipt_path.read_text(encoding="utf-8"))
    bad_receipt = json.loads(bad_receipt_path.read_text(encoding="utf-8"))

    assert ok_run.overall_status == "completed"
    assert bad_run.overall_status == "completed"

    report = evaluate_fixture_discrimination(
        classify_wellman_probe_outcome(
            returncode=0, payload=compliant_payload, receipt=ok_receipt
        ),
        classify_wellman_probe_outcome(
            returncode=1, payload=noncompliant_payload, receipt=bad_receipt
        ),
        wellman_version="0.29.1",
        cotutorial_revision="c8a0e20",
    )
    assert report["discriminated"] is True
    assert report["compliant"]["receiptVerified"] is True
    assert report["noncompliant"]["receiptVerified"] is True
