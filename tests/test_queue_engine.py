"""Unit, fault-isolation, crash-recovery, and continuous multi-queue stress tests."""

from __future__ import annotations

import json
import os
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
    default_task_executor,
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


@pytest.mark.parametrize("suffix", [".json", ".jsonl"])
def test_inbox_waits_for_the_first_write(tmp_path: Path, suffix: str) -> None:
    store = QueueStore(tmp_path / "test.sqlite3")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    path = inbox / ("batch" + suffix)
    tasks = [{"title": f"row {i}", "queue": f"inbox:{i}", "kind": "noop"} for i in range(2)]
    data = json.dumps(tasks) if suffix == ".json" else "\n".join(map(json.dumps, tasks))

    # Pause the producer after create and before write, without timing the reader.
    with path.open("w", encoding="utf-8") as writer:
        before = ingest_inbox_dir(store, inbox)
        assert before == {"files_processed": 0, "enqueued": 0, "deduplicated": 0, "malformed": 0}
        assert path.is_file()
        assert not list((inbox / "processed").iterdir())
        assert not list((inbox / "quarantine").iterdir())
        writer.write(data)

    after = ingest_inbox_dir(store, inbox)
    assert after == {"files_processed": 1, "enqueued": 2, "deduplicated": 0, "malformed": 0}
    assert not path.exists()
    (archived,) = (inbox / "processed").iterdir()
    assert archived.read_text(encoding="utf-8") == data
    assert ingest_inbox_dir(store, inbox)["enqueued"] == 0
    assert store.summary()["totals"]["pending"] == 2


@pytest.mark.parametrize("change", ["append", "rewrite", "replace", "remove"])
def test_inbox_defers_a_changed_read_and_keeps_other_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    store = QueueStore(tmp_path / "test.sqlite3")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    changing = inbox / "a.jsonl"
    first = json.dumps({"title": "first", "kind": "noop"})
    second = json.dumps({"title": "other", "kind": "noop"})
    changing.write_text(first, encoding="utf-8")
    (inbox / "b.jsonl").write_text(second + "\n{broken\n", encoding="utf-8")
    original = Path.read_text

    def race(path: Path, *args, **kwargs):
        body = original(path, *args, **kwargs)
        if path == changing:
            if change == "append":
                with path.open("a", encoding="utf-8") as writer:
                    writer.write("\n" + second)
            elif change == "rewrite":
                # Set a distinct mtime even on filesystems with coarse timestamps.
                prior = path.stat()
                path.write_text(second, encoding="utf-8")
                os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns + 2_000_000_000))
            elif change == "replace":
                tmp = inbox / "new.part"
                tmp.write_text(second, encoding="utf-8")
                tmp.replace(path)
            else:
                path.unlink()
        return body

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", race)
        result = ingest_inbox_dir(store, inbox)
    assert result == {"files_processed": 1, "enqueued": 1, "deduplicated": 0, "malformed": 1}
    assert len(list((inbox / "quarantine").iterdir())) == 1
    assert not list((inbox / "processed").glob("a.*"))
    expected = {"append": 2, "rewrite": 1, "replace": 1, "remove": 0}[change]
    assert ingest_inbox_dir(store, inbox)["enqueued"] == expected
    assert ingest_inbox_dir(store, inbox)["enqueued"] == 0
    assert store.summary()["totals"]["pending"] == expected + 1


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


def test_real_planfile_v1_schema_mapping_and_clock_immune_round_robin(tmp_path: Path) -> None:
    """Verify exact planfile.executable-queue/v1 fields (name, repository, normal) and clock-jump-proof fairness."""
    store = QueueStore(tmp_path / "real_pf.sqlite3")
    real_payload = {
        "schema": "planfile.executable-queue/v1",
        "repository": "cotutorial/cotutorial",
        "candidates": [
            {
                "id": "PLF-36521",
                "name": "Run live staging E2E verification",
                "priority": "high",
                "queue": "default",
                "repository": "cotutorial/cotutorial",
            },
            {
                "id": "GITHUB-273",
                "name": "Isolate Twinerd noVNC test",
                "priority": "normal",
                "queue": "default",
                "repository": "cotutorial/cotutorial",
            },
        ],
    }
    res = ingest_planfile_payload(store, real_payload)
    assert res["enqueued"] == 2
    assert res["queues_touched"] == ["planfile:cotutorial/cotutorial"]
    tasks = store.list_tasks(queue_name="planfile:cotutorial/cotutorial")
    assert tasks[0].title == "PLF-36521: Run live staging E2E verification"
    assert tasks[0].priority == 25
    assert tasks[1].title == "GITHUB-273: Isolate Twinerd noVNC test"
    assert tasks[1].priority == 50

    # Clock-jump-proof fair round-robin: even with identical `now=500.0`, schedule_seq rotates queues cleanly
    store.enqueue("q:alpha", title="a1", kind="noop")
    store.enqueue("q:alpha", title="a2", kind="noop")
    store.enqueue("q:beta", title="b1", kind="noop")
    c1 = store.claim_next(worker_id="w", queue_names=["q:alpha", "q:beta"], now=500.0)
    c2 = store.claim_next(worker_id="w", queue_names=["q:alpha", "q:beta"], now=500.0)
    assert c1 is not None and c2 is not None
    assert {c1.queue_name, c2.queue_name} == {"q:alpha", "q:beta"}


def test_long_running_task_auto_heartbeat_and_prune_completed(tmp_path: Path) -> None:
    """Verify automatic lease heartbeat keeps long tasks alive and prune_completed bounds disk growth."""
    store = QueueStore(tmp_path / "hb.sqlite3")
    t_long, _ = store.enqueue("q:long", title="slow job", kind="custom")

    observed_expiries: List[float] = []

    def slow_executor(task: QueueTask) -> TaskExecutionResult:
        first = store.get_task(task.task_id)
        assert first is not None and first.lease_expires_at is not None
        observed_expiries.append(first.lease_expires_at)
        time.sleep(0.65)
        second = store.get_task(task.task_id)
        assert second is not None and second.lease_expires_at is not None
        observed_expiries.append(second.lease_expires_at)
        return TaskExecutionResult(status="done", summary="finished slow job")

    runner = ContinuousQueueRunner(store, executor=slow_executor, lease_seconds=1.0)
    res = runner.drain()
    assert res["counters"]["done"] == 1
    assert observed_expiries[1] > observed_expiries[0]

    # Add 10 completed tasks and prune down to max_keep=3
    for i in range(10):
        t, _ = store.enqueue("q:hist", title=f"hist-{i}", kind="noop")
        store.complete_task(t.task_id, status="done")
    pruned = store.prune_completed(older_than_seconds=999999.0, max_keep=3)
    assert pruned["deleted"] == 8  # 11 total done -> 3 kept
    assert store.summary()["totals"]["done"] == 3


def test_mtime_gated_planfile_intake_auto_prune_and_post_subcommand_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify idle CPU savings via mtime gating, periodic auto-pruning, and post-subcommand --json."""
    import cotutorial.queue_engine as qe

    proj = tmp_path / "demo-repo"
    pf_sprints = proj / ".planfile" / "sprints"
    pf_sprints.mkdir(parents=True)
    sprint_file = pf_sprints / "current.yaml"
    sprint_file.write_text("tickets: []\n", encoding="utf-8")

    cli_calls = {"count": 0}

    def fake_ingest(_store: QueueStore, *, project_dir: str = "", **_kwargs: object) -> Dict[str, object]:
        cli_calls["count"] += 1
        return {"ok": True, "enqueued": 0, "project": project_dir}

    monkeypatch.setattr(qe, "ingest_planfile_cli", fake_ingest)

    store = QueueStore(tmp_path / "opt.sqlite3")
    runner = ContinuousQueueRunner(
        store,
        planfile_projects=[str(proj)],
        intake_interval_seconds=0.1,
        planfile_force_refresh_seconds=600.0,
        prune_interval_seconds=0.1,
        prune_older_than_seconds=999999.0,
        prune_max_keep=2,
    )
    # First intake calls CLI once
    runner.run_intake(force=True)
    assert cli_calls["count"] == 1
    # Second intake with unchanged .planfile mtime skips CLI subprocess
    runner._last_intake_at = 0.0
    runner.run_intake(force=False)
    assert cli_calls["count"] == 1
    assert runner.counters["intake_skipped_unchanged"] == 1
    # Mutating .planfile triggers fresh CLI ingest
    time.sleep(0.02)
    sprint_file.write_text("tickets: [PLF-1]\n", encoding="utf-8")
    runner._last_intake_at = 0.0
    runner.run_intake(force=False)
    assert cli_calls["count"] == 2

    # Periodic auto-pruning via step_once
    for i in range(5):
        t, _ = store.enqueue("q:auto", title=f"done-{i}", kind="noop")
        store.complete_task(t.task_id, status="done")
    runner.step_once()
    assert runner.counters["pruned"] == 3
    assert store.summary()["totals"]["done"] == 2

    # Post-subcommand --json works identically to pre-subcommand --json
    db_file = tmp_path / "opt.sqlite3"
    assert queue_cli_main(["--db", str(db_file), "status", "--json"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["totals"]["done"] == 2


def test_planfile_ingest_defaults_to_active_sprint_and_excludes_backlog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import cotutorial.queue_engine as qe
    from cotutorial.queue_engine import ingest_planfile_cli

    payload = {
        "projects": [
            {
                "project": "heyasa/willman",
                "candidates": [
                    {"ticket_id": "PLF-001", "title": "Backlog item", "sprint": "backlog"},
                    {"ticket_id": "PLF-002", "title": "Active item", "sprint": "current"},
                ],
            }
        ]
    }
    store = QueueStore(tmp_path / "sprint.sqlite3")
    filtered = ingest_planfile_payload(store, payload, exclude_sprints=("backlog",))
    assert filtered["enqueued"] == 1
    assert filtered["skipped_non_runnable"] == 1
    assert [t.payload["ticket_id"] for t in store.list_tasks()] == ["PLF-002"]

    seen_cmds: List[List[str]] = []

    def fake_run(cmd, **_kwargs):
        seen_cmds.append(list(cmd))

        class _Proc:
            returncode = 0
            stdout = json.dumps(payload)
            stderr = ""

        return _Proc()

    monkeypatch.setattr(qe.shutil, "which", lambda _name: "/usr/bin/planfile")
    monkeypatch.setattr(qe.subprocess, "run", fake_run)

    cli_store = QueueStore(tmp_path / "cli-sprint.sqlite3")
    res_active = ingest_planfile_cli(cli_store, project_dir="/tmp/demo")
    assert "--sprint" in seen_cmds[0] and seen_cmds[0][seen_cmds[0].index("--sprint") + 1] == "active"
    assert res_active["enqueued"] == 1
    assert res_active["skipped_non_runnable"] == 1

    res_all = ingest_planfile_cli(cli_store, project_dir="/tmp/demo", sprint="all")
    assert "--sprint" in seen_cmds[1] and seen_cmds[1][seen_cmds[1].index("--sprint") + 1] == "all"
    assert res_all["enqueued"] == 1
    assert {t.payload["ticket_id"] for t in cli_store.list_tasks()} == {"PLF-001", "PLF-002"}


def test_planfile_ingest_filters_non_runnable_executors_and_labels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import cotutorial.queue_engine as qe
    from cotutorial.queue_engine import ingest_planfile_cli

    payload = {
        "projects": [
            {
                "project": "heyasa/heyasa",
                "candidates": [
                    {"ticket_id": "PLF-28414", "title": "Storage remediation", "executor": "bot"},
                    {"ticket_id": "STARTER-001", "title": "Human review", "executor": "human"},
                    {"ticket_id": "STARTER-002", "title": "Op setup", "executor": "operator"},
                    {"ticket_id": "STARTER-008", "title": "Manual check", "executor": "manual"},
                    {"ticket_id": "STARTER-003", "title": "[OPERATOR] MCP koru in IDE"},
                    {"ticket_id": "PLF-301", "title": "Waiting label", "labels": ["needs-human"]},
                    {"ticket_id": "PLF-302", "title": "Human only", "labels": ["human-only"]},
                    {"ticket_id": "PLF-303", "title": "Blocked task", "status": "blocked"},
                    {"ticket_id": "PLF-304", "title": "Waiting human", "status": "awaiting_human"},
                    {"ticket_id": "PLF-401", "title": "LLM runnable", "executor": "llm", "status": "open"},
                    {"ticket_id": "PLF-402", "title": "Auto runnable", "executor": "auto"},
                    {"ticket_id": "PLF-403", "title": "Default runnable"},
                ],
            }
        ]
    }
    store = QueueStore(tmp_path / "executors.sqlite3")
    res = ingest_planfile_payload(store, payload)
    assert res["enqueued"] == 3
    assert res["skipped_non_runnable"] == 9
    assert {t.payload["ticket_id"] for t in store.list_tasks()} == {"PLF-401", "PLF-402", "PLF-403"}

    opt_in = ingest_planfile_payload(store, payload, include_non_runnable=True)
    assert opt_in["enqueued"] == 9
    assert opt_in["deduplicated"] == 3
    assert opt_in["skipped_non_runnable"] == 0

    class _Proc:
        returncode = 0
        stdout = json.dumps(payload)
        stderr = ""

    monkeypatch.setattr(qe.shutil, "which", lambda _name: "/usr/bin/planfile")
    monkeypatch.setattr(qe.subprocess, "run", lambda *_a, **_kw: _Proc())

    cli_store = QueueStore(tmp_path / "executors-cli.sqlite3")
    cli_default = ingest_planfile_cli(cli_store, project_dir="/tmp/demo")
    assert cli_default["enqueued"] == 3
    assert cli_default["skipped_non_runnable"] == 9

    cli_opt_in = ingest_planfile_cli(cli_store, project_dir="/tmp/demo", include_non_runnable=True)
    assert cli_opt_in["enqueued"] == 9
    assert cli_opt_in["deduplicated"] == 3


def test_planfile_ingest_dedupe_cooldown_prevents_done_and_cancelled_reenqueue_storm(
    tmp_path: Path,
) -> None:
    store = QueueStore(tmp_path / "cooldown.sqlite3")
    payload = {
        "projects": [
            {
                "project": "subactor/supervisor",
                "candidates": [
                    {"ticket_id": "STARTER-009", "title": "Completed task"},
                    {"ticket_id": "STARTER-010", "title": "Cancelled task"},
                ],
            }
        ]
    }
    first = ingest_planfile_payload(store, payload)
    assert first["enqueued"] == 2
    by_ticket = {t.payload["ticket_id"]: t for t in store.list_tasks()}
    store.complete_task(by_ticket["STARTER-009"].task_id, status="done")
    store.complete_task(by_ticket["STARTER-010"].task_id, status="cancelled")

    second = ingest_planfile_payload(store, payload)
    assert second["enqueued"] == 0
    assert second["deduplicated"] == 2

    disabled = ingest_planfile_payload(store, payload, dedupe_cooldown_seconds=0.0)
    assert disabled["enqueued"] == 2
    assert disabled["deduplicated"] == 0


def test_planfile_ingest_filters_coding_agent_queue_and_owner_decision_label(
    tmp_path: Path,
) -> None:
    store = QueueStore(tmp_path / "queue-filter.sqlite3")
    payload = {
        "projects": [
            {
                "project": "heyasa/heyasa",
                "candidates": [
                    {"ticket_id": "PLF-28414", "title": "Storage fix", "queue": "coding-agent"},
                    {"ticket_id": "PLF-29318", "title": "Review PRs", "labels": ["owner-decision"]},
                    {"ticket_id": "PLF-410", "title": "Normal runnable", "queue": "default"},
                ],
            }
        ]
    }
    res = ingest_planfile_payload(store, payload)
    assert res["enqueued"] == 1
    assert res["skipped_non_runnable"] == 2
    assert [t.payload["ticket_id"] for t in store.list_tasks()] == ["PLF-410"]

    opt_in = ingest_planfile_payload(store, payload, include_non_runnable=True)
    assert opt_in["enqueued"] == 2
    assert opt_in["deduplicated"] == 1
    assert opt_in["skipped_non_runnable"] == 0


def test_planfile_ingest_skips_secondary_sprints_during_active_intake(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import cotutorial.queue_engine as qe
    from cotutorial.queue_engine import ingest_planfile_cli

    payload = {
        "projects": [
            {
                "project": "semcod/planfile",
                "candidates": [
                    {"ticket_id": "PLF-29317", "title": "Followup sprint item", "sprint": "followups-2026-11-21"},
                    {"ticket_id": "PLF-001", "title": "Backlog item", "sprint": "backlog"},
                    {"ticket_id": "PLF-002", "title": "Current sprint item", "sprint": "current"},
                    {"ticket_id": "PLF-003", "title": "Active sprint alias", "sprint": "active"},
                    {"ticket_id": "PLF-004", "title": "Unlabelled sprint item"},
                ],
            }
        ]
    }
    store = QueueStore(tmp_path / "allowed-sprint.sqlite3")
    res = ingest_planfile_payload(
        store,
        payload,
        exclude_sprints=("backlog",),
        allowed_sprints=("current", "active"),
    )
    assert res["enqueued"] == 3
    assert res["skipped_non_runnable"] == 2
    assert [t.payload["ticket_id"] for t in store.list_tasks()] == ["PLF-002", "PLF-003", "PLF-004"]

    class _Proc:
        returncode = 0
        stdout = json.dumps(payload)
        stderr = ""

    monkeypatch.setattr(qe.shutil, "which", lambda _name: "/usr/bin/planfile")
    monkeypatch.setattr(qe.subprocess, "run", lambda _cmd, **_kwargs: _Proc())

    cli_store = QueueStore(tmp_path / "cli-allowed-sprint.sqlite3")
    res_active = ingest_planfile_cli(cli_store, project_dir="demo")
    assert res_active["enqueued"] == 3
    assert res_active["skipped_non_runnable"] == 2
    assert {t.payload["ticket_id"] for t in cli_store.list_tasks()} == {"PLF-002", "PLF-003", "PLF-004"}

    res_all = ingest_planfile_cli(cli_store, project_dir="demo", sprint="all")
    assert res_all["enqueued"] == 2
    assert {t.payload["ticket_id"] for t in cli_store.list_tasks()} == {
        "PLF-29317",
        "PLF-001",
        "PLF-002",
        "PLF-003",
        "PLF-004",
    }


def test_runner_persists_cancelled_result_without_quarantine_and_respects_dedupe_cooldown(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "cancelled.sqlite3")
    payload = {
        "projects": [
            {
                "project": "oqlos/oqlos-com",
                "candidates": [
                    {"ticket_id": "PLF-065", "title": "Already settled externally", "sprint": "current"},
                ],
            }
        ]
    }
    assert ingest_planfile_payload(store, payload)["enqueued"] == 1

    def cancel_executor(_task: QueueTask) -> TaskExecutionResult:
        return TaskExecutionResult(
            status="cancelled",
            summary="settled externally",
            error="already done",
            error_class="externally_settled",
            receipt={"reason": "done"},
        )

    runner = ContinuousQueueRunner(store, executor=cancel_executor)
    res = runner.drain()
    assert res["counters"]["cancelled"] == 1
    assert res["counters"]["quarantined"] == 0
    assert res["recent_outcomes"][0]["outcome"] == "cancelled"

    tasks = store.list_tasks(queue_name="planfile:oqlos/oqlos-com")
    assert len(tasks) == 1
    assert tasks[0].status == "cancelled"
    assert tasks[0].error_class == "externally_settled"
    assert tasks[0].completed_at is not None

    reingest = ingest_planfile_payload(store, payload)
    assert reingest["enqueued"] == 0
    assert reingest["deduplicated"] == 1


def test_planfile_ingest_skips_operator_and_deferred_queues_and_labels(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queue-filters.sqlite3")
    payload = {
        "projects": [
            {
                "project": "subactor/validator-agent",
                "candidates": [
                    {"ticket_id": "VA-021", "title": "Operator item", "queue": "operator", "sprint": "current"},
                    {"ticket_id": "VA-020", "title": "Deferred queue", "queue": "deferred", "sprint": "current"},
                    {"ticket_id": "VA-022", "title": "Deferred label", "queue": "default", "labels": ["deferred"], "sprint": "current"},
                    {"ticket_id": "VA-019", "title": "Runnable default", "queue": "default", "sprint": "current"},
                ],
            }
        ]
    }
    res = ingest_planfile_payload(store, payload)
    assert res["skipped_non_runnable"] == 3
    assert res["enqueued"] == 1
    assert [t.payload["ticket_id"] for t in store.list_tasks()] == ["VA-019"]


def test_failed_shell_task_records_the_cause_and_not_the_start_of_the_traceback() -> None:
    frames = "".join(f'  File "/usr/lib/python3/urllib/request.py", line {n}, in blocked\n' for n in range(40))
    cause = "RuntimeError: Plesk API POST /domains/545/exec failed with HTTP 401"
    command = "cat >&2 <<'OUT'\nTraceback (most recent call last):\n" + frames + cause + "\nOUT\nexit 1"
    result = default_task_executor(QueueTask(task_id="t", queue_name="live:x", title="check", kind="shell",
                                             payload={"command": command}))
    assert result.status == "retry"
    assert result.error is not None and result.error.endswith(cause)
    assert len(result.error) <= 500


def test_probe_without_a_check_waits_for_a_person_and_noop_is_done(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "queues.sqlite3")
    probe, _ = store.enqueue("live:autonomy", title="Profile missing", kind="probe", dedupe_key="gap-1")
    noop, _ = store.enqueue("live:autonomy", title="Ping", kind="noop")

    result = ContinuousQueueRunner(store).drain()

    assert result["counters"]["done"] == 1
    assert result["counters"]["awaiting_human"] == 1
    tasks = {task.task_id: task for task in store.list_tasks(queue_name="live:autonomy")}
    assert tasks[noop.task_id].status == "done"
    assert tasks[probe.task_id].status == "awaiting_human"
    assert tasks[probe.task_id].receipt["checked"] is False
    assert "no check" in tasks[probe.task_id].last_error
    # The same observation must not start a second task while the first one waits.
    again, created = store.enqueue("live:autonomy", title="Profile missing", kind="probe", dedupe_key="gap-1")
    assert (again.task_id, created) == (probe.task_id, False)
