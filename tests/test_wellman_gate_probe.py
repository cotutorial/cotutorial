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
    load_strict_probe_json,
    main,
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


def test_load_strict_probe_json_rejects_symlink_duplicates_nan_and_non_object(tmp_path):
    valid = tmp_path / "valid.json"
    valid.write_text(json.dumps({"ok": True}), encoding="utf-8")
    assert load_strict_probe_json(valid) == {"ok": True}

    link = tmp_path / "link.json"
    link.symlink_to(valid)
    with pytest.raises(ValueError, match="probe_json_must_be_regular_file"):
        load_strict_probe_json(link)

    dup = tmp_path / "dup.json"
    dup.write_text('{"a": 1, "a": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate_json_key:a"):
        load_strict_probe_json(dup)

    nonfinite = tmp_path / "nan.json"
    nonfinite.write_text('{"x": NaN}', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_json_constant:NaN"):
        load_strict_probe_json(nonfinite)

    arr = tmp_path / "arr.json"
    arr.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(TypeError, match="probe_json_must_be_object"):
        load_strict_probe_json(arr)


def test_module_cli_plan_valid_and_admission_refusals(tmp_path, monkeypatch, capsys):
    simulated_tmp, valid_repo, non_git = _setup_fixture_roots(tmp_path, monkeypatch)

    rc = main(["plan", "--root", str(valid_repo), "--json"])
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["schema"] == TUTORIAL_SCHEMA
    assert len(plan["steps"]) == 2
    assert all(step["kind"] == "read" for step in plan["steps"])

    rc_non_git = main(["plan", "--root", str(non_git), "--json"])
    assert rc_non_git == 2
    err_non_git = json.loads(capsys.readouterr().out)
    assert err_non_git["error"] == "wellman_gate_probe_failed"
    assert "GOV-WORKTREE-ADMISSION-005" in err_non_git["detail"]

    inside_tmp = simulated_tmp / "inside-tmp"
    (inside_tmp / ".git").mkdir(parents=True)
    rc_tmp = main(["plan", "--root", str(inside_tmp), "--json"])
    assert rc_tmp == 2
    err_tmp = json.loads(capsys.readouterr().out)
    assert err_tmp["error"] == "wellman_gate_probe_failed"
    assert "GOV-WORKTREE-ADMISSION-001" in err_tmp["detail"]


def test_module_cli_evaluate_pass_precondition_timeout_and_strict_json_errors(tmp_path, capsys):
    ok_payload = tmp_path / "ok.json"
    ok_payload.write_text(
        json.dumps({"valid": True, "repositories": [{"repository": "example/ok", "findings": []}]}),
        encoding="utf-8",
    )
    bad_payload = tmp_path / "bad.json"
    bad_payload.write_text(
        json.dumps(
            {
                "valid": False,
                "repositories": [
                    {
                        "repository": "example/bad",
                        "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    ok_receipt = tmp_path / "ok-receipt.json"
    ok_receipt.write_text(
        json.dumps(
            {
                "schema": "cotutorial.run-receipt/v1",
                "runId": "run_ok_301",
                "planSha256": "a" * 64,
                "overallStatus": "completed",
            }
        ),
        encoding="utf-8",
    )
    bad_receipt = tmp_path / "bad-receipt.json"
    bad_receipt.write_text(
        json.dumps(
            {
                "schema": "cotutorial.run-receipt/v1",
                "runId": "run_bad_301",
                "planSha256": "b" * 64,
                "overallStatus": "blocked",
            }
        ),
        encoding="utf-8",
    )

    rc = main(
        [
            "evaluate",
            "--compliant-payload",
            str(ok_payload),
            "--noncompliant-payload",
            str(bad_payload),
            "--compliant-rc",
            "0",
            "--noncompliant-rc",
            "1",
            "--compliant-receipt",
            str(ok_receipt),
            "--noncompliant-receipt",
            str(bad_receipt),
            "--wellman-version",
            "0.29.1",
            "--cotutorial-revision",
            "810ead6",
            "--json",
        ]
    )
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["discriminated"] is True
    assert report["execution_authority"] is False
    assert report["acceptance_granted"] is False
    assert report["production_gate"] == "HOLD"
    assert report["compliant"]["receiptVerified"] is True
    assert report["noncompliant"]["receiptVerified"] is True

    precond_payload = tmp_path / "precond.json"
    precond_payload.write_text(
        json.dumps({"findings": [{"code": "GOV-WORKTREE-ADMISSION-005", "severity": "ERROR"}]}),
        encoding="utf-8",
    )
    rc_precond = main(
        [
            "evaluate",
            "--compliant-payload",
            str(precond_payload),
            "--noncompliant-payload",
            str(precond_payload),
            "--json",
        ]
    )
    assert rc_precond == 1
    precond_report = json.loads(capsys.readouterr().out)
    assert precond_report["discriminated"] is False
    assert precond_report["preconditionFailures"] == ["GOV-WORKTREE-ADMISSION-005"]

    rc_timeout = main(
        [
            "evaluate",
            "--compliant-timed-out",
            "--noncompliant-payload",
            str(bad_payload),
            "--json",
        ]
    )
    assert rc_timeout == 1
    timeout_report = json.loads(capsys.readouterr().out)
    assert timeout_report["discriminated"] is False
    assert timeout_report["compliant"]["classification"] == "INCONCLUSIVE"

    link = tmp_path / "ok-link.json"
    link.symlink_to(ok_payload)
    rc_link = main(
        [
            "evaluate",
            "--compliant-payload",
            str(link),
            "--noncompliant-payload",
            str(bad_payload),
            "--json",
        ]
    )
    assert rc_link == 2
    assert json.loads(capsys.readouterr().out)["error"] == "wellman_gate_probe_failed"


def test_cotutorial_main_cli_wellman_gate_probe_plan_and_evaluate(tmp_path, monkeypatch, capsys):
    from cotutorial.cli import main as cli_main

    _, valid_repo, non_git = _setup_fixture_roots(tmp_path, monkeypatch)

    assert cli_main(["wellman-gate-probe", "plan", "--root", str(valid_repo), "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["schema"] == TUTORIAL_SCHEMA
    assert len(plan["steps"]) == 2
    assert all(step["kind"] == "read" for step in plan["steps"])

    assert cli_main(["wellman-gate-probe", "plan", "--root", str(non_git), "--json"]) == 2
    err = json.loads(capsys.readouterr().out)
    assert err["error"] == "wellman_gate_probe_failed"
    assert "GOV-WORKTREE-ADMISSION-005" in err["detail"]

    ok_payload = tmp_path / "cli-ok.json"
    ok_payload.write_text(
        json.dumps({"valid": True, "repositories": [{"repository": "example/ok", "findings": []}]}),
        encoding="utf-8",
    )
    bad_payload = tmp_path / "cli-bad.json"
    bad_payload.write_text(
        json.dumps(
            {
                "valid": False,
                "repositories": [
                    {
                        "repository": "example/bad",
                        "findings": [{"code": "GOV-MANIFEST-MISSING", "severity": "ERROR"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    assert (
        cli_main(
            [
                "wellman-gate-probe",
                "evaluate",
                "--compliant-payload",
                str(ok_payload),
                "--noncompliant-payload",
                str(bad_payload),
                "--compliant-rc",
                "0",
                "--noncompliant-rc",
                "1",
                "--wellman-version",
                "0.29.1",
                "--cotutorial-revision",
                "bf17b70",
                "--json",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["discriminated"] is True
    assert report["execution_authority"] is False
    assert report["acceptance_granted"] is False
    assert report["production_gate"] == "HOLD"


def test_render_wellman_probe_markdown_plan_evaluate_escaping_and_guards(tmp_path, monkeypatch):
    from cotutorial.wellman_gate_probe import (
        build_isolated_fleet_check_plan,
        classify_wellman_probe_outcome,
        evaluate_fixture_discrimination,
        render_wellman_probe_markdown,
    )

    _, fixture_root, _ = _setup_fixture_roots(tmp_path, monkeypatch)

    plan = build_isolated_fleet_check_plan(fixture_root)
    plan["title"] = "Plan|pipe\nline"
    md_plan_1 = render_wellman_probe_markdown(plan)
    md_plan_2 = render_wellman_probe_markdown(plan)
    assert md_plan_1 == md_plan_2
    assert md_plan_1.endswith("\n") and not md_plan_1.endswith("\n\n")
    assert "# Wellman Gate Probe Plan: wellman-isolated-fixture-fleet-check" in md_plan_1
    assert r"Plan\|pipe line" in md_plan_1
    assert "## Read Steps" in md_plan_1
    assert "`production_gate`: `HOLD`" in md_plan_1

    compliant = classify_wellman_probe_outcome(
        returncode=0,
        payload={"valid": True, "repositories": [{"name": "r", "findings": []}]},
    )
    noncompliant = classify_wellman_probe_outcome(
        returncode=1,
        payload={
            "valid": False,
            "repositories": [
                {"name": "r", "findings": [{"severity": "ERROR", "code": "STD-ERR-1"}]}
            ],
        },
    )
    report = evaluate_fixture_discrimination(
        compliant,
        noncompliant,
        wellman_version="0.29.1",
        cotutorial_revision="9ed33963c5c0",
    )
    md_eval = render_wellman_probe_markdown(report)
    assert md_eval == render_wellman_probe_markdown(report)
    assert "# Wellman Gate Probe Evaluation" in md_eval
    assert "`discriminated`: `true`" in md_eval
    assert "`COMPLIANT`" in md_eval
    assert "`NONCOMPLIANT`" in md_eval
    assert "STD-ERR-1" in md_eval
    assert "`execution_authority`: `false`" in md_eval
    assert "`acceptance_granted`: `false`" in md_eval
    assert "`production_gate`: `HOLD`" in md_eval

    with pytest.raises(ValueError, match="invalid_wellman_probe_schema"):
        render_wellman_probe_markdown({"schema": "unknown/v0"})

    secret_token = "gh" + "p_" + "B" * 24
    tampered = dict(report)
    tampered["wellmanVersion"] = secret_token
    with pytest.raises(ValueError, match="secret_material_forbidden"):
        render_wellman_probe_markdown(tampered)


def test_cli_wellman_gate_probe_markdown_and_flag_conflicts(tmp_path, monkeypatch, capsys):
    from cotutorial.wellman_gate_probe import main

    _, fixture_root, _ = _setup_fixture_roots(tmp_path, monkeypatch)

    assert main(["plan", "--root", str(fixture_root), "--markdown"]) == 0
    plan_md = capsys.readouterr().out
    assert "# Wellman Gate Probe Plan:" in plan_md
    assert "## Read Steps" in plan_md

    comp_path = tmp_path / "compliant.json"
    noncomp_path = tmp_path / "noncompliant.json"
    comp_path.write_text(
        json.dumps({"valid": True, "repositories": [{"name": "r", "findings": []}]}),
        encoding="utf-8",
    )
    noncomp_path.write_text(
        json.dumps(
            {
                "valid": False,
                "repositories": [
                    {"name": "r", "findings": [{"severity": "ERROR", "code": "STD-ERR-1"}]}
                ],
            }
        ),
        encoding="utf-8",
    )

    assert (
        main(
            [
                "evaluate",
                "--compliant-payload",
                str(comp_path),
                "--noncompliant-payload",
                str(noncomp_path),
                "--markdown",
            ]
        )
        == 0
    )
    eval_md = capsys.readouterr().out
    assert "# Wellman Gate Probe Evaluation" in eval_md
    assert "`discriminated`: `true`" in eval_md

    assert (
        main(
            [
                "evaluate",
                "--compliant-payload",
                str(comp_path),
                "--noncompliant-payload",
                str(comp_path),
                "--noncompliant-rc",
                "0",
                "--markdown",
            ]
        )
        == 1
    )
    eval_nd = capsys.readouterr().out
    assert "`discriminated`: `false`" in eval_nd

    assert main(["plan", "--root", str(fixture_root), "--json", "--markdown"]) == 2
    assert json.loads(capsys.readouterr().out)["detail"] == "conflicting_output_format_flags"
