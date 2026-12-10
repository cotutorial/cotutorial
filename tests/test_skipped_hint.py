"""A skipped step names the command the operator could authorize (ticket-068)."""

from __future__ import annotations

from cotutorial import runner
from cotutorial.models import Tutorial


def _tutorial(bang_commands: list[str]) -> Tutorial:
    return Tutorial.from_dict(
        {
            "id": "skip-hint",
            "title": "t",
            "summary": "s",
            "steps": [
                {
                    "id": "step-6-resume",
                    "title": "Resume machine work",
                    "actor": "machine",
                    "kind": "write",
                    "description": "resume",
                    "bang_commands": bang_commands,
                }
            ],
        }
    )


def test_hints_are_reported_with_the_authorization_syntax(monkeypatch) -> None:
    tut = _tutorial(["gh pr merge 65 --repo o/r --squash", "wellman adopt --root ."])
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    _, run = runner.run_tutorial("skip-hint", yes=True, executor="shell")
    result = run.step_results["step-6-resume"]

    assert result["status"] == "skipped"
    assert "gh pr merge 65 --repo o/r --squash" in result["message"]
    assert '--cmd step-6-resume="<command>"' in result["message"]
    assert result["suggested_commands"] == ["gh pr merge 65 --repo o/r --squash", "wellman adopt --root ."]


def test_step_without_hints_keeps_the_plain_message(monkeypatch) -> None:
    tut = _tutorial([])
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    _, run = runner.run_tutorial("skip-hint", yes=True, executor="shell")
    result = run.step_results["step-6-resume"]

    assert result["message"] == "Step declares no executable command; nothing was run."
    assert result["suggested_commands"] == []
