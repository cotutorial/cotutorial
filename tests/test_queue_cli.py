"""Tests wiring ``cotutorial queue`` into top-level CLI and live DB resolution."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial.cli import _build_parser, main as cli_main
from cotutorial.queue_autonomous import _build_autonomous_parser
from cotutorial.queue_cli import build_parser as queue_build_parser, main as queue_cli_main, resolve_queue_db_path


def test_top_level_parser_registers_all_queue_subcommands() -> None:
    parser = _build_parser()
    for subcmd in (
        ["queue", "status", "--json"],
        ["queue", "list", "--queue", "live:ops", "--status", "pending", "--limit", "5"],
        ["queue", "enqueue", "--queue", "live:ops", "--title", "Ping", "--kind", "noop"],
        ["queue", "ingest-planfile", "--fleet", "--sprint", "active"],
        ["queue", "ingest-inbox", "/tmp/inbox"],
        ["queue", "drain", "--max-tasks", "10"],
        ["queue", "run", "--max-cycles", "1", "--interval", "0.1"],
        ["queue", "requeue", "--queue", "live:ops"],
        ["queue", "recover"],
        ["queue", "prune", "--older-than-seconds", "60", "--max-keep", "5"],
        ["queue", "schema"],
    ):
        args = parser.parse_args(subcmd)
        assert args.command == "queue"
        assert args.queue_command == subcmd[1]


def test_cli_queue_end_to_end_roundtrip_and_flag_positions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db_file = tmp_path / "queues.sqlite3"
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "task.json").write_text(
        json.dumps({"queue": "live:inbox", "title": "Inbox noop", "kind": "noop"}),
        encoding="utf-8",
    )

    assert (
        cli_main(
            [
                "queue",
                "--db",
                str(db_file),
                "--json",
                "enqueue",
                "--queue",
                "live:ops",
                "--title",
                "Ping",
                "--kind",
                "noop",
            ]
        )
        == 0
    )
    enqueued = json.loads(capsys.readouterr().out)
    assert enqueued["created"] is True
    task_id = enqueued["task"]["task_id"]

    # Flags positioned AFTER the queue subcommand must work identically.
    assert cli_main(["queue", "status", "--db", str(db_file), "--json"]) == 0
    status_before = json.loads(capsys.readouterr().out)
    assert status_before["totals"]["pending"] == 1

    assert cli_main(["queue", "list", "--db", str(db_file), "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [item["task_id"] for item in listed] == [task_id]

    assert cli_main(["queue", "ingest-inbox", str(inbox), "--db", str(db_file), "--json"]) == 0
    inboxed = json.loads(capsys.readouterr().out)
    assert inboxed["enqueued"] == 1

    assert cli_main(["queue", "drain", "--db", str(db_file), "--json"]) == 0
    drained = json.loads(capsys.readouterr().out)
    assert drained["processed"] == 2
    assert drained["counters"]["done"] == 2

    assert cli_main(["queue", "requeue", "--task-id", task_id, "--db", str(db_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["requeued"] == 0

    assert cli_main(["queue", "recover", "--db", str(db_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reclaimed"] == 0

    assert (
        cli_main(
            [
                "queue",
                "prune",
                "--older-than-seconds",
                "0",
                "--max-keep",
                "0",
                "--db",
                str(db_file),
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["deleted"] >= 0

    assert cli_main(["queue", "schema", "--db", str(db_file), "--json"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["schema"] == "cotutorial.tutorial/v1"

    assert (
        cli_main(
            [
                "queue",
                "--db",
                str(db_file),
                "enqueue",
                "--queue",
                "live:ops",
                "--title",
                "Bad payload",
                "--payload",
                "[1, 2]",
            ]
        )
        == 2
    )
    assert "Invalid --payload JSON" in capsys.readouterr().err


def test_resolve_queue_db_path_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    rec = repo / ".subactor" / "recovery" / "cotutorial"
    rec.mkdir(parents=True)
    live_db = rec / "queues-live.sqlite3"
    default_db = rec / "queues.sqlite3"

    monkeypatch.delenv("COTUTORIAL_QUEUE_DB", raising=False)
    assert resolve_queue_db_path("", base=repo) == default_db

    live_db.write_bytes(b"")
    assert resolve_queue_db_path("", base=repo) == live_db

    default_db.write_bytes(b"")
    assert resolve_queue_db_path("", base=repo) == default_db

    env_db = tmp_path / "env.sqlite3"
    monkeypatch.setenv("COTUTORIAL_QUEUE_DB", str(env_db))
    assert resolve_queue_db_path("", base=repo) == env_db

    explicit_db = tmp_path / "explicit.sqlite3"
    assert resolve_queue_db_path(str(explicit_db), base=repo) == explicit_db


def test_queue_cli_and_autonomous_parser_backwards_compatibility(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_file = tmp_path / "compat.sqlite3"
    assert queue_cli_main(["--db", str(db_file), "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["total_tasks"] == 0

    standalone = queue_build_parser().parse_args(["status", "--json"])
    assert standalone.command == "status"

    auto_parser = _build_autonomous_parser()
    parsed = auto_parser.parse_args(["run", "--interval", "0.5", "--max-cycles", "1"])
    assert parsed.command == "run"
