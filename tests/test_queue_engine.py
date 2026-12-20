"""Unit, fault-isolation, crash-recovery, and continuous multi-queue stress tests."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Dict, List

import pytest

from cotutorial.models import Tutorial
from cotutorial.queue_cli import main as queue_cli_main
from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    QueueTask,
    SchemaTaskError,
    TaskExecutionResult,
    TransientTaskError,
    build_queue_control_tutorial,
    ingest_inbox_dir,
    ingest_planfile_payload,
)
from cotutorial.runner import plan_tutorial
from cotutorial.watcher import run_watch_loop


def test_fair_round_robin_across_unbounded_queues_prevents_starvation(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queues.sqlite3")
    # Heavy queue with 200 tasks
    for i in range(200):
        store.enqueue("queue:heavy", title=f"heavy-{i}", kind="noop")
    # 50 dynamically created smaller queues
    for q in range(50):
        store.enqueue(f"queue:live-{q:02d}", title=f"live-{q}", kind="noop")

    claimed_queues: List[str] = []
    for step in range(51):
        task = store.claim_next(worker_id="w1", now=1000.0 + step)
        assert task is not None
        claimed_queues.append(task.queue_name)
        store.complete_task(task.task_id, status="done")

    # Every single one of the 51 queues must be served in the first 51 claims (no HOL blocking)
    assert len(set(claimed_queues)) == 51
    assert "queue:heavy" in claimed_queues
    assert "queue:live-49" in claimed_queues


def test_planfile_ingest_idempotent_and_isolates_malformed_items(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queues.sqlite3")
    payload = {
        "projects": [
            {
                "project": "oqlos/user",
                "candidates": [
                    {"ticket_id": "PLF-101", "title": "Fix OAuth", "priority": "P1"},
                    {"ticket_id": "PLF-102", "title": "Update docs", "priority": "P2"},
                    {"title": "Broken item without ticket_id"},
                ],
            },
            {
                "project": "semcod/koru",
                "candidates": [
                    {"ticket_id": "PLF-201", "title": "Harden loop", "priority": "P0"},
                ],
            },
        ]
    }

    first = ingest_planfile_payload(store, payload)
    assert first["enqueued"] == 3
    assert first["deduplicated"] == 0
    assert first["quarantined_inputs"] == 1
    assert set(first["queues_touched"]) == {"planfile:oqlos/user", "planfile:semcod/koru"}

    # Re-ingesting the same payload must deduplicate all active tickets
    second = ingest_planfile_payload(store, payload)
    assert second["enqueued"] == 0
    assert second["deduplicated"] == 3


def test_fault_isolation_schema_transient_human_and_exhausted(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queues.sqlite3")
    t_ok, _ = store.enqueue("q:ok", title="ok task", kind="custom")
    t_schema, _ = store.enqueue("q:bad-schema", title="schema err", kind="custom", max_attempts=5)
    t_flaky, _ = store.enqueue("q:comm", title="transient err", kind="custom", max_attempts=3)
    t_perm, _ = store.enqueue("q:perm", title="perm err", kind="custom", max_attempts=2)
    t_human, _ = store.enqueue("q:human", title="needs approval", kind="custom")

    seen_flaky = {"count": 0}

    def flaky_executor(task: QueueTask) -> TaskExecutionResult:
        if task.task_id == t_ok.task_id:
            return TaskExecutionResult(status="done", summary="ok")
        if task.task_id == t_schema.task_id:
            raise SchemaTaskError("Invalid schema field 'foo'")
        if task.task_id == t_flaky.task_id:
            seen_flaky["count"] += 1
            if seen_flaky["count"] == 1:
                raise TransientTaskError("HTTP 429 rate limit")
            return TaskExecutionResult(status="done", summary="recovered after retry")
        if task.task_id == t_perm.task_id:
            raise TimeoutError("upstream timed out")
        if task.task_id == t_human.task_id:
            return TaskExecutionResult(status="awaiting_human", summary="owner approval required")
        return TaskExecutionResult(status="done")

    runner = ContinuousQueueRunner(
        store,
        executor=flaky_executor,
        backoff_base_seconds=0.01,
        backoff_max_seconds=0.02,
    )
    # First pass processes all 5 tasks
    runner.drain()
    # Allow tiny backoff to elapse and drain retries
    time.sleep(0.05)
    runner.drain()
    time.sleep(0.05)
    runner.drain()

    assert store.get_task(t_ok.task_id).status == "done"
    # Schema error quarantined immediately on attempt 1 (not retried 5 times)
    schema_task = store.get_task(t_schema.task_id)
    assert schema_task.status == "quarantined"
    assert schema_task.attempts == 1
    assert schema_task.error_class == "schema_error"
    # Transient error succeeded on retry
    flaky_task = store.get_task(t_flaky.task_id)
    assert flaky_task.status == "done"
    assert flaky_task.attempts == 2
    # Permanent timeout quarantined after max_attempts=2
    perm_task = store.get_task(t_perm.task_id)
    assert perm_task.status == "quarantined"
    assert perm_task.attempts == 2
    # Human boundary parked cleanly without blocking other queues
    human_task = store.get_task(t_human.task_id)
    assert human_task.status == "awaiting_human"

    # Requeue works cleanly
    assert store.requeue(task_id=t_human.task_id) == 1
    assert store.get_task(t_human.task_id).status == "pending"


def test_crash_recovery_reclaims_expired_leases(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queues.sqlite3")
    t1, _ = store.enqueue("q:crash", title="in-flight task", kind="noop", max_attempts=3)
    claimed = store.claim_next(worker_id="dead-worker", lease_seconds=5.0, now=100.0)
    assert claimed is not None and claimed.task_id == t1.task_id
    assert store.get_task(t1.task_id).status == "running"

    # Simulate time advancing past lease expiration
    reclaimed = store.reclaim_expired_leases(now=110.0, backoff_base_seconds=0.0)
    assert reclaimed == 1
    recovered = store.get_task(t1.task_id)
    assert recovered.status == "pending"
    assert recovered.lease_owner is None

    # Healthy worker can now claim and complete it
    runner = ContinuousQueueRunner(store)
    runner.drain()
    assert store.get_task(t1.task_id).status == "done"


def test_continuous_multi_worker_live_intake_stress(tmp_path: Path) -> None:
    """Stress test: 3 concurrent continuous workers draining 40+ dynamic queues + live inbox with malformed lines."""
    store = QueueStore(tmp_path / "stress.sqlite3")
    inbox = tmp_path / "inbox"
    inbox.mkdir()

    executed_ids: List[str] = []
    exec_lock = threading.Lock()

    def tracking_executor(task: QueueTask) -> TaskExecutionResult:
        with exec_lock:
            executed_ids.append(task.task_id)
        if task.payload.get("fail_once") and task.attempts == 1:
            raise TransientTaskError("connection reset by peer")
        return TaskExecutionResult(status="done", summary=f"done {task.task_id}")

    stop_event = threading.Event()
    workers: List[ContinuousQueueRunner] = []
    threads: List[threading.Thread] = []
    for i in range(3):
        runner = ContinuousQueueRunner(
            store,
            executor=tracking_executor,
            worker_id=f"stress-worker-{i}",
            inbox_dir=inbox if i == 0 else None,
            intake_interval_seconds=0.05,
            backoff_base_seconds=0.01,
            backoff_max_seconds=0.02,
            recent_limit=20,
        )
        workers.append(runner)
        th = threading.Thread(
            target=runner.run_continuous,
            kwargs={"poll_interval_seconds": 0.02, "max_cycles": 0, "stop_event": stop_event},
            daemon=True,
        )
        th.start()
        threads.append(th)

    # Dynamically create 40 queues x 5 tasks = 200 live tasks while workers are running
    expected_valid = 0
    for q in range(40):
        for j in range(5):
            store.enqueue(
                f"dynamic:q-{q:02d}",
                title=f"dyn-{q}-{j}",
                kind="noop",
                payload={"fail_once": (j == 0 and q % 5 == 0)},
            )
            expected_valid += 1

    # Also drop a mixed valid + malformed JSONL file into live inbox
    jsonl_lines = [
        json.dumps({"queue": "inbox:live-a", "title": "inbox-1", "kind": "noop", "dedupe_key": "inb-1"}),
        "{this is broken json",
        json.dumps({"queue": "inbox:live-b", "title": "inbox-2", "kind": "noop", "dedupe_key": "inb-2"}),
        "42",
    ]
    (inbox / "batch1.jsonl").write_text("\n".join(jsonl_lines) + "\n", encoding="utf-8")
    expected_valid += 2

    # Wait until all expected valid tasks reach 'done' (bounded timeout)
    deadline = time.time() + 15.0
    while time.time() < deadline:
        summary = store.summary()
        if summary["totals"]["done"] >= expected_valid:
            break
        time.sleep(0.05)

    stop_event.set()
    for th in threads:
        th.join(timeout=5.0)

    summary = store.summary()
    assert summary["queues_count"] == 42
    assert summary["totals"]["done"] == expected_valid
    assert summary["totals"]["pending"] == 0
    assert summary["totals"]["running"] == 0
    # Malformed inbox lines were quarantined without blocking valid tasks
    quarantine_files = list((inbox / "quarantine").glob("*.errors.jsonl"))
    assert len(quarantine_files) == 1
    # Bounded in-memory retention verified (O(1) memory even after 200+ tasks)
    for w in workers:
        assert len(w._recent_outcomes) <= 20


def test_watcher_unbounded_continuous_loop_bounds_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    import cotutorial.watcher as watcher_mod

    tick_counter = {"n": 0}
    stop_event = threading.Event()

    def fake_tick(**_kwargs: object) -> Dict[str, object]:
        tick_counter["n"] += 1
        if tick_counter["n"] >= 12:
            stop_event.set()
        return {"schema": "cotutorial.watch-tick/v1", "overall_status": "healthy", "n": tick_counter["n"]}

    monkeypatch.setattr(watcher_mod, "run_watch_tick", fake_tick)
    res = run_watch_loop(
        once=False,
        max_ticks=0,
        interval_seconds=0.01,
        retain_ticks=4,
        stop_event=stop_event,
    )
    assert res["schema"] == "cotutorial.watch-loop/v1"
    assert res["ticks_count"] == 12
    assert res["retained_ticks"] == 4
    assert len(res["ticks"]) == 4


def test_queue_control_tutorial_schema_and_cli_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db_file = tmp_path / "cli.sqlite3"
    tut = build_queue_control_tutorial(db_path=db_file, inbox_dir=tmp_path / "inbox")
    parsed = Tutorial.from_dict(tut.to_dict())
    assert parsed.id == "cotutorial-unbounded-multi-queue-control"
    assert any(s.actor == "human" for s in parsed.steps)
    assert any(s.actor == "machine" for s in parsed.steps)

    # Plan via cotutorial's own planner
    schema_path = tmp_path / "queue-control.json"
    schema_path.write_text(json.dumps(tut.to_dict(), indent=2), encoding="utf-8")
    planned_tut, waves = plan_tutorial(str(schema_path))
    assert planned_tut.id == parsed.id
    assert len(waves) == 4

    # CLI roundtrip: enqueue -> status -> drain -> schema
    assert queue_cli_main(["--db", str(db_file), "--json", "enqueue", "--queue", "live:ops", "--title", "Ping", "--kind", "noop"]) == 0
    out_enq = json.loads(capsys.readouterr().out)
    assert out_enq["created"] is True

    assert queue_cli_main(["--db", str(db_file), "--json", "drain"]) == 0
    out_drain = json.loads(capsys.readouterr().out)
    assert out_drain["processed"] == 1
    assert out_drain["counters"]["done"] == 1

    assert queue_cli_main(["--db", str(db_file), "--json", "schema"]) == 0
    out_schema = json.loads(capsys.readouterr().out)
    assert out_schema["id"] == "cotutorial-unbounded-multi-queue-control"
