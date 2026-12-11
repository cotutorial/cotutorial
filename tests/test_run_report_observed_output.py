"""The run report shows what a step observed, not only how many bytes it produced (ticket-091)."""

from __future__ import annotations

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep

HEADER = "Observed output (known token patterns redacted"


def _tutorial() -> Tutorial:
    return Tutorial(
        id="observed-output",
        title="Observed output",
        summary="A read probe, an apply step and a silent human gate",
        steps=[
            TutorialStep(
                id="step-1-probe", title="probe", actor="machine", kind="read",
                description="Observes the plan.",
                probe={"type": "shell", "command": "python3 -c \"print('PLAN: settled=[]')\"", "expect": {"exit": 0}},
            ),
            TutorialStep(
                id="step-2-apply", title="apply", actor="machine", kind="write",
                description="Applies the plan.", depends_on=["step-1-probe"],
                actions=[{"cmd": "python3 -c \"print('APPLIED: 2 released')\""}],
            ),
            TutorialStep(
                id="step-3-confirm", title="confirm", actor="human", kind="manual",
                description="Owner confirms.", depends_on=["step-2-apply"],
            ),
        ],
    )


def _run(monkeypatch, tmp_path, tutorial: Tutorial, **kwargs):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    return runner.run_tutorial("observed-output", **kwargs)


def test_report_shows_what_each_machine_step_observed(monkeypatch, tmp_path) -> None:
    apply_cmd = "python3 -c \"print('APPLIED: 2 released')\""
    tut, run = _run(monkeypatch, tmp_path, _tutorial(), yes=True, executor="shell",
                    allow_shell_probes=True, allowed_commands=(apply_cmd,))
    report = runner.format_run_report(tut, run)

    assert HEADER in report
    # The read probe's plan is readable in the report, under its own step id.
    assert "step-1-probe (" in report
    assert "PLAN: settled=[]" in report
    # A mutating step's command output is shown together with the command it came from.
    assert f"step-2-apply, command 1: {apply_cmd}" in report
    assert "APPLIED: 2 released" in report
    # A step that observed nothing adds no entry.
    assert "step-3-confirm (" not in report


def test_report_is_bounded_and_redacts_known_token_patterns(monkeypatch, tmp_path) -> None:
    token = "ghp_" + "a" * 36
    loud = Tutorial(
        id="observed-output", title="Observed output", summary="One loud probe",
        steps=[TutorialStep(
            id="step-1-probe", title="probe", actor="machine", kind="read", description="Loud and secret.",
            probe={"type": "shell", "command": f"python3 -c \"print('{token}'); print('x' * 3000)\"",
                   "expect": {"exit": 0}},
        )],
    )
    tut, run = _run(monkeypatch, tmp_path, loud, allow_shell_probes=True)
    report = runner.format_run_report(tut, run)

    kept = run.step_results["step-1-probe"]["stdout"]
    assert len(kept) == 2000  # the run state keeps at most 2000 characters of a probe's stdout
    assert token in kept  # unredacted there: the report is the part meant to be shared
    assert token not in report
    assert "[REDACTED:GITHUB_TOKEN]" in report
    assert f"step-1-probe (2000 chars kept by the run, {runner.OBSERVED_EXCERPT_CHARS} shown):" in report
    assert "x" * (runner.OBSERVED_EXCERPT_CHARS + 1) not in report


def test_report_has_no_observed_section_when_nothing_was_observed(monkeypatch, tmp_path) -> None:
    quiet = Tutorial(
        id="observed-output", title="Quiet runbook", summary="Only a gate",
        steps=[TutorialStep(id="step-1-gate", title="gate", actor="human", kind="manual", description="Owner decides.")],
    )
    tut, run = _run(monkeypatch, tmp_path, quiet)

    assert run.overall_status == "awaiting_human"
    # The section header, not the bare words: a tutorial may well be titled "Observed output".
    assert HEADER + ";" not in runner.format_run_report(tut, run)