"""Tests for autonomous Koru and Willman Planfile ticket dispatchers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from cotutorial.queue_dispatchers import (
    _resolve_willman_cmd,
    dispatch_to_koru,
    dispatch_to_willman,
    make_autonomous_executor,
)
from cotutorial.queue_dispatchers import (
    main as dispatch_cli_main,
)
from cotutorial.queue_engine import ContinuousQueueRunner, QueueStore, QueueTask


def test_willman_prefers_explicit_command_then_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cotutorial.queue_dispatchers.shutil.which", lambda name: "/opt/bin/willman")
    assert _resolve_willman_cmd("/custom path/willman") == ["/custom path/willman"]
    assert _resolve_willman_cmd() == ["/opt/bin/willman"]


def test_willman_fallback_uses_only_current_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "operator with spaces"
    monkeypatch.setattr("cotutorial.queue_dispatchers.shutil.which", lambda name: None)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    interpreter = home / "github/heyasa/willman/.venv/bin/python"
    assert _resolve_willman_cmd() is None
    interpreter.parent.mkdir(parents=True)
    interpreter.touch(mode=0o600)
    assert _resolve_willman_cmd() is None
    interpreter.chmod(0o700)
    assert _resolve_willman_cmd() == [str(interpreter), "-m", "willman.cli"]


def test_willman_unresolved_home_returns_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(cls: type[Path]) -> Path:
        raise RuntimeError("no home directory")

    monkeypatch.setattr("cotutorial.queue_dispatchers.shutil.which", lambda name: None)
    monkeypatch.setattr(Path, "home", classmethod(missing))
    assert _resolve_willman_cmd() is None


def test_willman_ignores_relative_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("cotutorial.queue_dispatchers.shutil.which", lambda name: None)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("relative")))
    interpreter = tmp_path / "relative/github/heyasa/willman/.venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.touch(mode=0o700)
    assert _resolve_willman_cmd() is None


def test_koru_dispatcher_executes_ticket_and_records_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "demo-repo"
    repo_dir.mkdir()
    captured: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    task = QueueTask(
        task_id="tsk_1",
        queue_name="planfile:demo",
        title="PLF-99: Fix lint",
        kind="planfile_ticket",
        payload={"ticket_id": "PLF-99", "ticket": {"repo_path": str(repo_dir)}},
    )
    res = dispatch_to_koru(task, koru_bin="/usr/bin/koru", dry_run=True)
    assert res.status == "done"
    assert res.receipt["dispatcher"] == "koru"
    assert res.receipt["ticket_id"] == "PLF-99"
    assert "--project" in captured[0] and str(repo_dir.resolve()) in captured[0]
    assert "--ticket" in captured[0] and "PLF-99" in captured[0]
    assert "--dry-run" in captured[0]


def test_koru_dispatcher_parks_safely_when_repo_path_missing() -> None:
    task = QueueTask(
        task_id="tsk_2",
        queue_name="planfile:missing",
        title="PLF-100: Unknown repo",
        kind="planfile_ticket",
        payload={"ticket_id": "PLF-100"},
    )
    res = dispatch_to_koru(task, koru_bin="/usr/bin/koru")
    assert res.status == "awaiting_human"
    assert res.receipt["reason"] == "missing_repo_path"


def test_willman_dispatcher_submits_and_retries_on_hub_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls["n"] += 1
        if calls["n"] == 1:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="connection refused")
        return subprocess.CompletedProcess(cmd, 0, stdout="submitted job-123", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    task = QueueTask(
        task_id="tsk_3",
        queue_name="planfile:oqlos",
        title="PLF-200: Check mesh",
        kind="planfile_ticket",
        payload={"ticket_id": "PLF-200", "project": "oqlos/user"},
    )
    r1 = dispatch_to_willman(task, willman_bin="/usr/bin/willman")
    assert r1.status == "retry"
    assert r1.error_class == "transient_comm_error"

    r2 = dispatch_to_willman(task, willman_bin="/usr/bin/willman")
    assert r2.status == "done"
    assert r2.receipt["dispatcher"] == "willman"


def test_auto_executor_routing_and_cli_drain_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "auto.sqlite3"
    store = QueueStore(db_file)
    # 1. Non-planfile shell task passes through to default_task_executor
    store.enqueue("live:ops", title="Echo", kind="noop")
    # 2. Unbound planfile ticket without local repo_path falls back to willman in auto mode
    store.enqueue(
        "planfile:remote",
        title="PLF-300: Remote task",
        kind="planfile_ticket",
        payload={"ticket_id": "PLF-300", "project": "remote/repo"},
    )

    # Verify CLI drain --dispatcher auto --dry-run --json completes both cleanly
    rc = dispatch_cli_main(["--db", str(db_file), "drain", "--dispatcher", "auto", "--dry-run", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["processed"] == 2
    assert out["counters"]["done"] == 2
    assert out["counters"]["awaiting_human"] == 0

    # Verify park mode still preserves awaiting_human behavior
    store.enqueue(
        "planfile:parked",
        title="PLF-301: Park me",
        kind="planfile_ticket",
        payload={"ticket_id": "PLF-301"},
    )
    runner = ContinuousQueueRunner(store, executor=make_autonomous_executor(mode="park"))
    res = runner.drain()
    assert res["counters"]["awaiting_human"] == 1


@pytest.mark.parametrize("dispatch", [dispatch_to_koru, dispatch_to_willman])
def test_failed_dispatch_records_the_end_of_the_output(dispatch: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(
        cmd, 1, stdout="", stderr="frame\n" * 500 + "RuntimeError: the cause"))
    task = QueueTask(task_id="tsk_9", queue_name="planfile:demo", title="PLF-9: x", kind="planfile_ticket",
                     payload={"ticket_id": "PLF-9", "repo_path": str(tmp_path)})
    option = {"koru_bin": "/usr/bin/koru"} if dispatch is dispatch_to_koru else {"willman_bin": "/usr/bin/willman"}
    result = dispatch(task, **option)
    assert result.error is not None and result.error.endswith("RuntimeError: the cause")
    assert len(result.error) <= 500
