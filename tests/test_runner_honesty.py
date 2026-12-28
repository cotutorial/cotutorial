"""A run never claims work that did not happen (#98, #97, #74)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from cotutorial import cli, runner
from cotutorial.models import Tutorial, TutorialStep


@pytest.fixture(autouse=True)
def _isolated_runs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))


def _tutorial(marker: Path) -> Tutorial:
    return Tutorial(
        id="lease",
        title="Issue a lease",
        summary="A mutation and the read that depends on it",
        steps=[
            TutorialStep(id="issue", title="issue", actor="machine", kind="mutating",
                         description="Issue", actions=[{"cmd": f"touch {marker}"}]),
            TutorialStep(id="check", title="check", actor="machine", kind="read", description="Check",
                         probe={"type": "shell", "command": f"test -e {marker}"}, depends_on=["issue"]),
        ],
    )


def _run(monkeypatch, tutorial: Tutorial, **kwargs):
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    return runner.run_tutorial("lease", allow_shell_probes=True, **kwargs)


def test_a_planned_mutation_stops_the_run_before_its_dependants(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "lease"
    tut, run = _run(monkeypatch, _tutorial(marker), yes=True)

    assert run.step_results["issue"]["status"] == "awaiting_human"
    assert run.step_results["issue"]["executed"] is False
    assert run.step_results.get("check", {}).get("status") not in ("passed", "failed")
    assert run.overall_status == "awaiting_human"
    assert not marker.exists()
    report = runner.format_run_report(tut, run)
    assert "Not executed: issue." in report and "--executor shell" in report
    assert "--human-done" not in report


def test_resuming_with_the_shell_executor_finishes_the_same_run(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "lease"
    tutorial = _tutorial(marker)
    _, first = _run(monkeypatch, tutorial, yes=True)
    _, second = _run(monkeypatch, tutorial, yes=True, resume_run_id=first.run_id, executor="shell",
                     allowed_commands=(f"issue=touch {marker}",))

    assert second.run_id == first.run_id and second.overall_status == "completed"
    assert marker.exists()


def test_operator_acknowledgement_does_not_complete_a_machine_step(monkeypatch, tmp_path: Path) -> None:
    tutorial = _tutorial(tmp_path / "lease")
    _, first = _run(monkeypatch, tutorial, yes=True)
    _, second = _run(monkeypatch, tutorial, yes=True, resume_run_id=first.run_id, mark_human_done=True)

    assert second.step_results["issue"]["status"] == "awaiting_human"


def test_a_timeout_is_reported_with_its_budget_command_and_output() -> None:
    script = "import time;print('started',flush=True);time.sleep(30)"
    result = runner.execute_read_probe(
        {"type": "shell", "command": f'{sys.executable} -c "{script}"', "timeout": 1}, allow_shell=True
    )

    assert result["status"] == "failed" and result["timed_out"] is True
    assert result["message"].startswith("shell probe timed out after 1s: ")
    assert "time.sleep" in result["message"]
    assert result["stdout"] == "started\n"


def test_timeout_message_preserves_command_tail_for_long_executable_paths() -> None:
    import subprocess

    long_python = (
        "/home/tom/github/cotutorial/cotutorial/.worktrees/"
        "ticket-269--preserve-command-tail-in-shell-probe-timeout-messages-for-long-worktree-paths-"
        "extra-padding-for-wellmanifest-worktrees-v5-slug/.venv/bin/python"
    )
    secret = "sk-live-secret1234567890"
    command = (
        f'{long_python} -c "import os,time;'
        f"os.environ['API_KEY']='{secret}';print('started',flush=True);time.sleep(30)\""
    )
    exc = subprocess.TimeoutExpired(cmd=command, timeout=1, output=b"started\n")
    result = runner._timed_out_probe(command, 1, exc)

    prefix = "shell probe timed out after 1s: "
    assert result["timed_out"] is True
    assert result["message"].startswith(prefix)
    preview = result["message"][len(prefix) :]
    assert len(preview) <= 200
    assert "..." in preview
    assert "time.sleep" in result["message"]
    assert secret not in result["message"]


def test_a_missing_command_still_did_not_run() -> None:
    result = runner.execute_read_probe({"type": "shell", "command": "/nonexistent/probe"}, allow_shell=True)

    assert result["status"] == "failed" and "timed_out" not in result
    assert result["message"] == "shell probe did not run: FileNotFoundError"


@pytest.mark.parametrize(("flags", "status"), [([], "failed"), (["--allow-shell-probes"], "passed")])
def test_verify_accepts_the_flag_its_message_names(flags, status, monkeypatch, tmp_path: Path, capsys) -> None:
    marker = tmp_path / "written"
    tutorial = Tutorial(
        id="probe", title="Probe", summary="One probe and one mutation",
        steps=[
            TutorialStep(id="look", title="look", actor="machine", kind="read", description="Look",
                         probe={"type": "shell", "command": "echo ok"}),
            TutorialStep(id="write", title="write", actor="machine", kind="mutating", description="Write",
                         actions=[{"cmd": f"touch {marker}"}]),
        ],
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    cli.main(["verify", "probe", "--json", *flags])

    results = json.loads(capsys.readouterr().out)["run"]["step_results"]
    assert results["look"]["status"] == status
    assert results["write"]["status"] == "awaiting_human"
    assert not marker.exists()
