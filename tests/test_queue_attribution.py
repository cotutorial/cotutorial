"""Read the producer's stored identity and keep unverified evidence separate."""

from __future__ import annotations

import copy
import json

import pytest

from cotutorial.queue_attribution import compare_queue_logs, main
from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    TaskExecutionResult,
)
from cotutorial.uribus_compat import LEGACY_RECORD_SCHEMA, parse_uri_parts


@pytest.fixture
def pair():
    tid = "tsk_0123456789abcdef"
    queue = "planfile:checks"
    task = {
        "task_id": tid,
        "queue_name": queue,
        "kind": "planfile_ticket",
        "status": "done",
        "attempts": 2,
        "payload": {"ticket_id": "PLF-109", "private": "do not echo this"},
        "receipt": {"kind": "tutorial", "tutorial_id": "unrelated"},
    }
    event = {
        "event_id": "evt-af55ca9611aa0001",
        "run_id": "worker-1111-abc123de",
        "call_path": "/worker-1111-abc123de/completed",
        "stage": "completed",
        "log_type": "lifecycle",
        "source": "cotutorial",
        "kind": "log",
        "schema": LEGACY_RECORD_SCHEMA,
        "uri": parse_uri_parts(f"proc://cotutorial/queue/planfile-checks/{tid}"),
        "summary": "PR-485, PLF-555",
        "status": "succeeded",
        "metadata": {
            "task_id": tid,
            "queue_name": queue,
            "status": "done",
            "outcome": "done",
            "attempts": 2,
        },
    }
    return task, event


def test_reads_actual_queue_and_persisted_human_pause(tmp_path, capsys):
    log = tmp_path / "run.jsonl"
    store = QueueStore(tmp_path / "queue.sqlite3")
    for ticket in ("PLF-111", "PLF-222"):
        store.enqueue(
            "planfile:checks",
            title="PLF-999",
            kind="planfile_ticket",
            payload={"ticket_id": ticket, "project": "team/project"},
        )

    def execute(task):
        if task.payload["ticket_id"] == "PLF-111":
            return TaskExecutionResult(
                status="done", summary="local read", receipt={"kind": "tutorial"}
            )
        return TaskExecutionResult(status="awaiting_human", summary="needs review")

    runner = ContinuousQueueRunner(store, executor=execute, uribus_log=log)
    assert runner.drain(max_tasks=2)["processed"] == 2
    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps([t.to_dict() for t in store.list_tasks()]), encoding="utf-8"
    )
    initial = path.read_bytes(), log.read_bytes()
    assert main(["--tasks", str(path), "--log", str(log)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["counts"] == {"matched": 2}
    assert {row["observed_ticket"] for row in report["observations"]} == {
        "PLF-111",
        "PLF-222",
    }
    assert report["execution_allowed"] is report["grants_execution_authority"] is False
    assert report["advisory_only"] is True
    assert (path.read_bytes(), log.read_bytes()) == initial
    assert sorted(t.status for t in store.list_tasks()) == ["awaiting_human", "done"]


def test_uses_explicit_payload_only_and_does_not_mutate_or_disclose(pair):
    task, event = pair
    before = copy.deepcopy(pair)
    report = compare_queue_logs([task], [event])
    assert report["observations"][0]["observed_ticket"] == "PLF-109"
    assert report["complete_local_coverage"]
    assert "do not echo" not in json.dumps(report)
    assert "PLF-555" not in json.dumps(report)
    assert pair == before


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("payload", "ticket_id", None),
        ("payload", "ticket_id", "PR-485"),
        ("payload", "ticket_id", "RUN-901"),
        ("payload", "ticket_id", "PLF-109 extra"),
        ("task", "kind", "tutorial"),
        ("task", "attempts", True),
        ("task", "assigned_ticket_id", "PLF-778"),
        ("payload", "ticket", "PLF-333"),
        ("task", "queue_name", "planfile-checks"),
        ("task", "status", "running"),
        ("metadata", "attempts", True),
        ("metadata", "attempts", 1),
        ("metadata", "attempts", []),
        ("metadata", "queue_name", "planfile-checks"),
        ("metadata", "status", "failed"),
        ("metadata", "outcome", "retried"),
        ("metadata", "ticket_ref", "PLF-999"),
        ("metadata", "task_id", []),
        ("metadata", "task_id", "tsk_0000000000000001"),
        ("receipt", "ticket_id", "PLF-999"),
        ("event", "ticket_id", "PLF-999"),
        ("event", "canonical", {"ticket_id": "PLF-999"}),
        ("event", "source", "elsewhere"),
        ("event", "schema", "unexpected"),
        ("event", "kind", "plan"),
        ("event", "call_path", "/different/run"),
        ("event", "run_id", "worker-2222-abc123de"),
        ("event", "stage", "started"),
        ("event", "log_type", "other"),
        ("event", "execution_allowed", True),
        ("payload", "execution_authority", True),
        ("metadata", "acceptance_granted", True),
        ("receipt", "grants_execution_authority", True),
        ("event", "event_id", None),
        ("event", "status", "failed"),
        ("uri", "action", "tsk_0000000000000001"),
        ("uri", "raw", "proc://another/operation"),
    ],
)
def test_mismatches_never_transfer_identity(pair, section, key, value):
    task, event = pair
    where = {
        "event": event,
        "task": task,
        "payload": task["payload"],
        "receipt": task["receipt"],
        "metadata": event["metadata"],
        "uri": event["uri"],
    }
    where[section][key] = value
    report = compare_queue_logs([task], [event])
    assert not report["complete_local_coverage"]
    assert report["observations"][0]["observed_ticket"] is None
    assert report["unmatched_tasks"] == 1


def test_consistent_original_identity_and_different_attempts(pair):
    task, event = pair
    event["metadata"]["ticket_id"] = "PLF-109"
    earlier = copy.deepcopy(event)
    earlier["event_id"] = "evt-af55ca9611aa0002"
    earlier["metadata"].update(attempts=1, status="pending", outcome="retried")
    rows = compare_queue_logs([task], [earlier, event])["observations"]
    assert [row["result"] for row in rows] == ["different_attempt", "matched"]
    assert [row["observed_ticket"] for row in rows] == [None, "PLF-109"]


def test_repeated_id_or_attempt_is_ambiguous(pair):
    task, event = pair
    other = copy.deepcopy(task)
    other["payload"]["ticket_id"] = "PLF-556"
    for tasks, events in (
        ([task, other], [event]),
        ([task], [event, event]),
        ([task], [event, dict(event, event_id="evt-af55ca9611aa0002")]),
    ):
        result = compare_queue_logs(tasks, events)
        assert not result["complete_local_coverage"]
        assert result["counts"] == {"ambiguous": len(events)}
        assert all(row["observed_ticket"] is None for row in result["observations"])


def test_empty_or_incomplete_snapshot_never_means_complete(pair):
    task, event = pair
    for tasks, events in (
        ([], []),
        ([], [event]),
        ([task], []),
        ([None, task], [event]),
        ([task], [None]),
    ):
        assert not compare_queue_logs(tasks, events)["complete_local_coverage"]


def test_cli_combines_logs_and_flags_unknown_rows(pair, tmp_path, capsys):
    task, event = pair
    tasks = tmp_path / "tasks"
    first, second = tmp_path / "one", tmp_path / "two"
    tasks.write_text(json.dumps([task]))
    first.write_text(json.dumps(event))
    second.write_text("\n" + json.dumps({"summary": "PLF-109"}))
    assert main(["--log", str(first), "--log", str(second), "--tasks", str(tasks)]) == 1
    assert json.loads(capsys.readouterr().out)["counts"] == {"matched": 1, "invalid": 1}


@pytest.mark.parametrize(
    "bad", ['{"secret":"not-for-output"', '{"task_id":1,"task_id":2}', "NaN"]
)
def test_bad_files_fail_without_echoing_input(tmp_path, capsys, bad):
    tasks, log = tmp_path / "tasks", tmp_path / "events"
    tasks.write_text("[]")
    log.write_text(bad)
    with pytest.raises(SystemExit) as exc:
        main(["--tasks", str(tasks), "--log", str(log)])
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert bad not in output.err
