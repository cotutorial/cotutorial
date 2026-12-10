"""Steps can declare their expected exit code, and the hint names the real invocation (060)."""

from __future__ import annotations

from types import SimpleNamespace

from cotutorial import runner
from cotutorial.cli import _registry_invocation_hint
from cotutorial.models import Tutorial


def _tutorial(*, expect_exit: int | None = None) -> Tutorial:
    step = {"id": "step-1", "title": "Step 1", "command": "true"}
    if expect_exit is not None:
        step["expect_exit"] = expect_exit
    return Tutorial.from_dict({"id": "expect-exit", "title": "t", "steps": [step]})


def test_registry_expect_exit_lands_on_the_action() -> None:
    tutorial = _tutorial(expect_exit=2)
    assert tutorial.steps[0].actions == [{"cmd": "true", "expect": {"exit": 2}}]


def test_expected_exit_two_is_accepted(tmp_path, monkeypatch) -> None:
    script = tmp_path / "pause.sh"
    script.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
    script.chmod(0o755)
    command = str(script)
    tutorial = Tutorial.from_dict(
        {"id": "paused", "title": "t", "steps": [{"id": "step-1", "title": "S1", "command": command, "expect_exit": 2}]}
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    _, run = runner.run_tutorial("paused", yes=True, executor="shell", allowed_commands=(command,))
    assert run.step_results["step-1"]["status"] == "passed"
    assert run.step_results["step-1"]["commands"][0]["exit"] == 2


def test_default_expected_exit_is_still_zero() -> None:
    tutorial = _tutorial()
    assert tutorial.steps[0].actions == [{"cmd": "true"}]


def test_hint_names_executor_yes_cmd_and_human_done() -> None:
    tutorial = Tutorial.from_dict(
        {
            "id": "hint",
            "title": "t",
            "steps": [
                {"id": "step-1", "title": "S1", "command": "echo a"},
                {"id": "step-2", "title": "S2", "actor": "human", "kind": "manual", "description": "gate"},
            ],
        }
    )
    hint = _registry_invocation_hint("ops-x", tutorial, SimpleNamespace(allow_shell_probes=False))
    assert hint.startswith("!cotutorial registry run ops-x --executor shell --yes")
    assert "--cmd 'echo a'" in hint
    assert "--human-done" in hint


def test_hint_round_trips_commands_with_quotes_through_a_shell() -> None:
    import shlex

    nested = 'python3 -c "print(' + "'a b'" + '); print(\\"$HOME\\")"'
    tutorial = Tutorial.from_dict(
        {"id": "q", "title": "t", "steps": [{"id": "step-1", "title": "S1", "command": nested}]}
    )
    hint = _registry_invocation_hint("ops-q", tutorial, SimpleNamespace(allow_shell_probes=False))
    argv = shlex.split(hint.lstrip("!"))
    assert argv[:7] == ["cotutorial", "registry", "run", "ops-q", "--executor", "shell", "--yes"]
    assert argv[7:] == ["--cmd", nested]
