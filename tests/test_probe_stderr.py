"""A failing shell probe reports what the command said on stderr (ticket-072)."""

from __future__ import annotations

from pathlib import Path

from cotutorial import runner


def _script(tmp_path: Path) -> str:
    script = tmp_path / "fails.sh"
    script.write_text("#!/bin/sh\necho 'SWEEP_SECRET is not set' >&2\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    return str(script)


def test_failed_expectation_includes_stderr(tmp_path: Path) -> None:
    result = runner.execute_read_probe(
        {"type": "shell", "command": _script(tmp_path), "expect": {"exit": 0}}, allow_shell=True
    )

    assert result["status"] == "failed"
    assert "EXPECT exit 0" in result["message"]
    assert "SWEEP_SECRET is not set" in result["message"]
    assert result["stderrSha256"]


def test_silent_failure_keeps_a_short_message(tmp_path: Path) -> None:
    script = tmp_path / "quiet.sh"
    script.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    script.chmod(0o755)

    result = runner.execute_read_probe(
        {"type": "shell", "command": str(script), "expect": {"exit": 0}}, allow_shell=True
    )

    assert result["status"] == "failed"
    assert "stderr:" not in result["message"]
