"""A ticket that waits for a person is never recorded as done, however long its text is (#329)."""

import subprocess

import pytest

from cotutorial.queue_autonomous import make_normalized_autonomous_executor
from cotutorial.queue_engine import QueueTask


def run(monkeypatch: pytest.MonkeyPatch, tmp_path, stdout: str):
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr=""))
    task = QueueTask(task_id="t", queue_name="planfile:x", title="PLF-1: long", kind="planfile_ticket",
                     payload={"ticket_id": "PLF-1", "repo_path": str(tmp_path)})
    return make_normalized_autonomous_executor(mode="koru", koru_bin="/usr/bin/koru")(task)


@pytest.mark.parametrize("text", ["x" * 5000, "x" * 3000 + "\nkoru queue: status=completed ticket=PLF-9\n"])
def test_long_ticket_that_waits_for_a_person_is_not_done(monkeypatch, tmp_path, text) -> None:
    result = run(monkeypatch, tmp_path, "koru queue: status=waiting_input ticket=PLF-1 executor=human\n" + text)
    assert result.status == "awaiting_human"
    assert result.receipt["koru_status"] == "waiting_input"
    assert len(result.receipt["stdout"]) == 2000


def test_completed_ticket_stays_done(monkeypatch, tmp_path) -> None:
    result = run(monkeypatch, tmp_path, "koru queue: status=completed ticket=PLF-1\n" + "x" * 5000)
    assert (result.status, result.receipt["koru_status"]) == ("done", "completed")
