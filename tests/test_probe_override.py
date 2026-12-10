"""The operator can supply a read-step probe at run time (ticket-066)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cotutorial import runner
from cotutorial.models import Tutorial


def _tutorial(tmp_path: Path | None = None) -> Tutorial:
    evidence = "" if tmp_path is None else str(tmp_path / "evidence.txt")
    return Tutorial.from_dict(
        {"id": "probe-override", "title": "t", "summary": "s",
         "steps": [{"id": "step-4-verify", "title": "verify", "actor": "machine", "kind": "read", "description": evidence}]}
    )


def test_override_makes_an_unprobed_step_verifiable(monkeypatch, tmp_path: Path) -> None:
    doc = tmp_path / "evidence.txt"
    doc.write_text("delivered\n", encoding="utf-8")
    tut = _tutorial(tmp_path)
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    spec = '{"type": "file_contains", "path": "%s", "text": "delivered"}' % doc

    _, run = runner.run_tutorial("probe-override", probe_overrides=(f"step-4-verify={spec}",))

    result = run.step_results["step-4-verify"]
    assert result["status"] == "passed"
    assert result["probe_source"] == "override"


def test_unknown_step_in_override_is_refused(monkeypatch) -> None:
    tut = _tutorial()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    with pytest.raises(ValueError, match="unknown step"):
        runner.run_tutorial("probe-override", probe_overrides=('step-9={"type": "oqllm_ready"}',))


def test_invalid_json_is_refused() -> None:
    with pytest.raises(ValueError, match="not valid JSON"):
        runner._parse_probe_overrides(("step-1={not json",))


def test_probe_without_type_is_refused() -> None:
    with pytest.raises(ValueError, match="probe type"):
        runner._parse_probe_overrides(("step-1={}",))


def test_shell_override_still_needs_allow_shell(monkeypatch) -> None:
    tut = _tutorial()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    spec = '{"type": "shell", "command": "echo hi", "expect": {"exit": 0}}'

    _, run = runner.run_tutorial("probe-override", probe_overrides=(f"step-4-verify={spec}",))

    result = run.step_results["step-4-verify"]
    assert result["status"] == "failed"
    assert "--allow-shell-probes" in result["message"]
