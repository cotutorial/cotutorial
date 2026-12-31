# SPDX-License-Identifier: Apache-2.0
"""Regression tests for propagating command_timeout to shell read probes."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from cotutorial import uribus_runtime
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.runner import _probe_shell, execute_read_probe, run_tutorial


def _capture_timeouts(monkeypatch) -> list[Any]:
    seen: list[Any] = []

    def _fake_run(argv, **kwargs):
        seen.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr("cotutorial.runner.subprocess.run", _fake_run)
    return seen


def test_probe_shell_defaults_to_20_seconds(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    res = _probe_shell({"type": "shell", "command": "echo ok"}, allow_shell=True)
    assert res["status"] == "passed"
    assert seen == [20]


def test_probe_shell_honors_command_timeout(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    res = _probe_shell(
        {"type": "shell", "command": "echo ok"},
        allow_shell=True,
        command_timeout=120,
    )
    assert res["status"] == "passed"
    assert seen == [120]


def test_probe_shell_explicit_probe_timeout_takes_precedence(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    res = _probe_shell(
        {"type": "shell", "command": "echo ok", "timeout": 15},
        allow_shell=True,
        command_timeout=120,
    )
    assert res["status"] == "passed"
    assert seen == [15]


def test_probe_shell_invalid_command_timeout_falls_back_to_20(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    for bad in (0, -5, True, "bad"):
        res = _probe_shell(
            {"type": "shell", "command": "echo ok"},
            allow_shell=True,
            command_timeout=bad,  # type: ignore[arg-type]
        )
        assert res["status"] == "passed"
    assert seen == [20, 20, 20, 20]


def test_execute_read_probe_forwards_command_timeout(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    res = execute_read_probe(
        {"type": "shell", "command": "echo ok"},
        allow_shell=True,
        command_timeout=90,
    )
    assert res["status"] == "passed"
    assert seen == [90]


def test_run_tutorial_forwards_command_timeout_to_read_probe(monkeypatch) -> None:
    seen = _capture_timeouts(monkeypatch)
    tut = Tutorial(
        id="probe-timeout-test",
        title="Probe timeout test",
        summary="Verify command_timeout reaches shell read probes.",
        steps=[
            TutorialStep(
                id="read-step",
                title="Read probe step",
                kind="read",
                actor="machine",
                description="Verify read probe receives CLI command_timeout.",
                probe={"type": "shell", "command": "echo ok"},
            )
        ],
    )
    monkeypatch.setattr(tut, "validate", lambda: [{"id": "read-step", "wave": 1}])
    monkeypatch.setattr(tut, "compute_plan_hash", lambda: "0" * 64)
    monkeypatch.setattr(
        "cotutorial.runner.reduce_run_state",
        lambda _tut_dict, results: {
            "overall_status": "completed" if results.get("read-step", {}).get("status") == "passed" else "failed",
            "failed_steps": [],
            "step_results": results,
        },
    )
    monkeypatch.setattr("cotutorial.runner._resolve_tutorial", lambda *a, **k: tut)
    monkeypatch.setattr("cotutorial.runner.save_run", lambda *a, **k: None)
    _tut, run = run_tutorial(
        "probe-timeout-test",
        allow_shell_probes=True,
        command_timeout=120,
        use_llm=False,
    )
    assert run.overall_status == "completed"
    assert seen == [120]


def test_run_tutorial_default_timeout_keeps_narrow_probe_signature(monkeypatch) -> None:
    calls: list[bool] = []

    def _narrow_observe(probe, *, allow_shell):
        calls.append(allow_shell)
        return {"status": "passed", "probe": probe["type"], "message": "ok"}

    tut = Tutorial(
        id="probe-timeout-narrow",
        title="Narrow probe signature",
        summary="Default command_timeout omits extra kwarg for backward compatibility.",
        steps=[
            TutorialStep(
                id="read-step",
                title="Read probe step",
                kind="read",
                actor="machine",
                description="Verify default call omits command_timeout kwarg.",
                probe={"type": "shell", "command": "echo ok"},
            )
        ],
    )
    monkeypatch.setattr(tut, "validate", lambda: [{"id": "read-step", "wave": 1}])
    monkeypatch.setattr(tut, "compute_plan_hash", lambda: "0" * 64)
    monkeypatch.setattr(
        "cotutorial.runner.reduce_run_state",
        lambda _tut_dict, results: {
            "overall_status": "completed",
            "failed_steps": [],
            "step_results": results,
        },
    )
    monkeypatch.setattr("cotutorial.runner._resolve_tutorial", lambda *a, **k: tut)
    monkeypatch.setattr("cotutorial.runner.save_run", lambda *a, **k: None)
    monkeypatch.setattr("cotutorial.runner.execute_read_probe", _narrow_observe)
    _tut, run = run_tutorial(
        "probe-timeout-narrow",
        allow_shell_probes=True,
        use_llm=False,
    )
    assert run.overall_status == "completed"
    assert calls == [True]


@pytest.mark.parametrize("dry_run", (True, False))
@pytest.mark.parametrize(("options", "expected"), (({}, {}), ({"command_timeout": 120}, {"command_timeout": 120})))
def test_uribus_default_timeout_keeps_narrow_probe_signature(
    monkeypatch, tmp_path, options, expected, dry_run
) -> None:
    calls: list[dict[str, Any]] = []

    def _observe(probe, *, allow_shell, **extra):
        calls.append(extra)
        return {"status": "passed", "probe": probe["type"], "message": "ok"}

    tut = Tutorial(
        id="probe-timeout-uribus",
        title="Narrow probe signature on UriBus",
        summary="The default command_timeout is not passed to the probe.",
        steps=[
            TutorialStep(
                id="read-step",
                title="Read probe step",
                kind="read",
                actor="machine",
                description="Observe the probe arguments.",
                probe={"type": "shell", "command": "echo ok"},
            )
        ],
    )
    monkeypatch.setattr(
        uribus_runtime, "evaluate_urirun_acceptance", lambda _tut: {"accepted": True, "violations": []}
    )
    monkeypatch.setattr(uribus_runtime, "save_run", lambda *a, **k: None)
    monkeypatch.setattr(uribus_runtime, "execute_read_probe", _observe)
    uribus_runtime.execute_tutorial_uribus(
        tut,
        uribus_path=tmp_path / "events.jsonl",
        urtlog_state_dir=tmp_path / "urtlog",
        allow_shell_probes=True,
        dry_run=dry_run,
        **options,
    )
    assert calls == [expected]
