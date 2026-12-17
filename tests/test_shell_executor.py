"""Shell executor for allowlisted step commands (ticket-051)."""

from __future__ import annotations

from pathlib import Path

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep


def _tutorial(*commands: str) -> Tutorial:
    return Tutorial(
        id="shell-exec",
        title="Shell executor",
        summary="One mutating machine step",
        steps=[
            TutorialStep(
                id="apply",
                title="apply",
                actor="machine",
                kind="write",
                description="Apply the change",
                actions=[{"cmd": command} for command in commands],
            )
        ],
    )


def _run(monkeypatch, tutorial: Tutorial, **kwargs):
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    return runner.run_tutorial("shell-exec", **kwargs)


def test_allowlisted_command_executes_and_records_exit(monkeypatch) -> None:
    _, run = _run(
        monkeypatch,
        _tutorial("echo ok"),
        yes=True,
        executor="shell",
        allowed_commands=("echo ok",),
    )

    result = run.step_results["apply"]
    assert result["status"] == "passed"
    assert result["executor"] == "shell"
    assert result["commands"][0]["exit"] == 0
    assert result["commands"][0]["stdout"].strip() == "ok"


def test_non_zero_exit_fails_the_step(monkeypatch) -> None:
    _, run = _run(
        monkeypatch,
        _tutorial("false"),
        yes=True,
        executor="shell",
        allowed_commands=("false",),
    )

    result = run.step_results["apply"]
    assert result["status"] == "failed"
    assert "Step command failed" in result["message"]
    assert run.overall_status != "completed"


def test_unlisted_command_is_refused_and_never_runs(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    _, run = _run(
        monkeypatch,
        _tutorial(f"touch {marker}"),
        yes=True,
        executor="shell",
        allowed_commands=(),
    )

    result = run.step_results["apply"]
    assert result["status"] == "awaiting_human"
    assert "not allowlisted" in result["message"]
    assert not marker.exists()


def test_per_step_binding_authorizes_one_command(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "bound"
    _, run = _run(
        monkeypatch,
        _tutorial(f"touch {marker}"),
        yes=True,
        executor="shell",
        allowed_commands=(f"apply=touch {marker}",),
    )

    assert run.step_results["apply"]["status"] == "passed"
    assert marker.exists()


def test_step_without_declared_command_is_skipped(monkeypatch) -> None:
    _, run = _run(monkeypatch, _tutorial(), yes=True, executor="shell", allowed_commands=("echo ok",))

    result = run.step_results["apply"]
    assert result["status"] == "skipped"
    assert "no executable command" in result["message"]


def test_shell_executor_never_interprets_metacharacters(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "injected"
    command = f"echo hi; touch {marker}"
    _, run = _run(
        monkeypatch,
        _tutorial(command),
        yes=True,
        executor="shell",
        allowed_commands=(command,),
    )

    result = run.step_results["apply"]
    assert result["status"] == "passed"
    assert not marker.exists()
    assert "hi;" in result["commands"][0]["stdout"]


def test_standard_executor_still_only_plans(monkeypatch, tmp_path: Path) -> None:
    marker = tmp_path / "standard"
    _, run = _run(monkeypatch, _tutorial(f"touch {marker}"), yes=True)

    result = run.step_results["apply"]
    assert result["status"] == "awaiting_human"
    assert result["executed"] is False
    assert "not executed" in result["message"]
    assert not marker.exists()


def test_action_timeout_is_forwarded_for_global_and_per_step_binding(monkeypatch) -> None:
    seen: list[int] = []

    def fake_probe(probe, *, allow_shell=False):
        seen.append(probe["timeout"])
        return {"status": "passed", "probe": "shell", "exit": 0, "stdout": "ok\n"}

    monkeypatch.setattr(runner, "_probe_shell", fake_probe)
    tut = Tutorial(
        id="shell-timeout",
        title="Shell timeout",
        summary="Action with explicit timeout",
        steps=[
            TutorialStep(
                id="apply",
                title="apply",
                actor="machine",
                kind="write",
                description="Apply",
                actions=[{"cmd": "echo ok", "timeout": 180}],
            )
        ],
    )
    _run(monkeypatch, tut, yes=True, executor="shell", allowed_commands=("echo ok",))
    _run(monkeypatch, tut, yes=True, executor="shell", allowed_commands=("apply=echo ok",))
    assert seen == [180, 180]


def test_command_timeout_overrides_default_30s(monkeypatch) -> None:
    seen: list[int] = []

    def fake_probe(probe, *, allow_shell=False):
        seen.append(probe["timeout"])
        return {"status": "passed", "probe": "shell", "exit": 0, "stdout": ""}

    monkeypatch.setattr(runner, "_probe_shell", fake_probe)
    _run(
        monkeypatch,
        _tutorial("echo ok"),
        yes=True,
        executor="shell",
        allowed_commands=("echo ok",),
        command_timeout=240,
    )
    tut_explicit = Tutorial(
        id="shell-explicit",
        title="Explicit",
        summary="Explicit",
        steps=[
            TutorialStep(
                id="apply",
                title="apply",
                actor="machine",
                kind="write",
                description="Apply",
                actions=[{"cmd": "echo ok", "timeout": 120}],
            )
        ],
    )
    _run(
        monkeypatch,
        tut_explicit,
        yes=True,
        executor="shell",
        allowed_commands=("echo ok",),
        command_timeout=240,
    )
    assert seen == [240, 120]


def test_invalid_timeout_falls_back_to_default() -> None:
    assert runner._parse_command_timeout(0) == 30
    assert runner._parse_command_timeout(-5) == 30
    assert runner._parse_command_timeout("bad") == 30
    assert runner._parse_command_timeout(True) == 30
    assert runner._parse_command_timeout("bad", default=90) == 90


def test_cli_parses_command_timeout_for_run_and_registry_run() -> None:
    from cotutorial.cli import _build_parser

    parser = _build_parser()
    args_default = parser.parse_args(["run", "t.json"])
    args_custom = parser.parse_args(["run", "t.json", "--command-timeout", "600"])
    reg_default = parser.parse_args(["registry", "run", "t-1"])
    reg_custom = parser.parse_args(["registry", "run", "t-1", "--command-timeout", "420"])
    assert args_default.command_timeout == 30
    assert args_custom.command_timeout == 600
    assert reg_default.command_timeout == 30
    assert reg_custom.command_timeout == 420
