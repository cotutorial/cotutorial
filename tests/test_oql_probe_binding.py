"""OQL task steps carry their own verification (ticket-050)."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from cotutorial.oql_bridge import oql_to_tutorial
from cotutorial.runner import execute_read_probe

PROBE_OQL = """\
VERSION: 6
SCENARIO 'probe-binding'

TASK canonical checkout state:
  NAME 'canonical checkout state'
  PROBE shell 'git status --porcelain=v1 -b'
  EXPECT exit 0
  EXPECT stdout_matches '^## '

TASK operator decision:
  NAME 'operator decision'
  PROMPT 'Confirm the rollback.'
"""

KINDS_OQL = """\
VERSION: 6
SCENARIO 'probe-kinds'

TASK ref state:
  NAME 'ref state'
  PROBE git_ref '/repo' 'origin/main' '4fd1e5e'

TASK readme state:
  NAME 'readme state'
  PROBE file_contains 'README.md' 'cotutorial'
"""


def test_oql_task_declares_its_probe_and_expectations() -> None:
    tut = oql_to_tutorial(PROBE_OQL, scenario_id="probe-binding", lang="en", include_twinerd_probe=False)

    probe_step, human_step = tut.steps[0], tut.steps[1]
    assert probe_step.actor == "machine"
    assert probe_step.kind == "read"
    assert probe_step.probe == {
        "type": "shell",
        "command": "git status --porcelain=v1 -b",
        "expect": {"exit": 0, "stdout_matches": "^## "},
    }
    assert human_step.actor == "human"
    assert human_step.probe is None


def test_git_ref_and_file_contains_probes_parse_their_arguments() -> None:
    tut = oql_to_tutorial(KINDS_OQL, scenario_id="probe-kinds", lang="en", include_twinerd_probe=False)

    assert tut.steps[0].probe == {
        "type": "git_ref",
        "repo": "/repo",
        "ref": "origin/main",
        "expected": "4fd1e5e",
    }
    assert tut.steps[1].probe == {"type": "file_contains", "path": "README.md", "text": "cotutorial"}


def test_shell_probe_fails_closed_without_the_flag() -> None:
    result = execute_read_probe({"type": "shell", "command": "echo hi", "expect": {"exit": 0}})

    assert result["status"] == "failed"
    assert "--allow-shell-probes" in result["message"]


def test_shell_probe_runs_when_allowed_and_records_exit_and_digest() -> None:
    result = execute_read_probe(
        {"type": "shell", "command": "echo hello", "expect": {"exit": 0, "stdout_contains": "hello"}},
        allow_shell=True,
    )

    assert result["status"] == "passed"
    assert result["exit"] == 0
    assert result["stdoutSha256"] == hashlib.sha256(b"hello\n").hexdigest()


def test_shell_probe_reports_the_failed_expectation() -> None:
    result = execute_read_probe(
        {"type": "shell", "command": "echo hello", "expect": {"exit": 3}}, allow_shell=True
    )

    assert result["status"] == "failed"
    assert "EXPECT exit 3" in result["message"]


def test_shell_probe_does_not_interpret_shell_metacharacters(tmp_path: Path) -> None:
    marker = tmp_path / "injected"
    result = execute_read_probe(
        {"type": "shell", "command": f"echo hi; touch {marker}", "expect": {"stdout_contains": "hi;"}},
        allow_shell=True,
    )

    assert result["status"] == "passed"
    assert not marker.exists()


def test_git_ref_probe_reads_the_real_head(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "-c", "user.email=t@example.com", "-c", "user.name=t",
         "commit", "-q", "--allow-empty", "-m", "seed"],
        check=True,
    )
    head = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    resolved = execute_read_probe({"type": "git_ref", "repo": str(tmp_path), "ref": "HEAD"})
    assert resolved["status"] == "passed"
    assert resolved["sha"] == head

    mismatched = execute_read_probe(
        {"type": "git_ref", "repo": str(tmp_path), "ref": "HEAD", "expected": "deadbeef"}
    )
    assert mismatched["status"] == "failed"
    assert "deadbeef" in mismatched["message"]


def test_file_contains_probe_checks_content(tmp_path: Path) -> None:
    doc = tmp_path / "README.md"
    doc.write_text("# cotutorial\n", encoding="utf-8")

    assert execute_read_probe({"type": "file_contains", "path": str(doc), "text": "cotutorial"})["status"] == "passed"
    assert execute_read_probe({"type": "file_contains", "path": str(doc), "text": "absent"})["status"] == "failed"
    assert execute_read_probe(
        {"type": "file_contains", "path": str(tmp_path / "missing"), "text": "x"}
    )["status"] == "failed"
