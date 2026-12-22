"""Tests for Koru queue outcome normalization and re-enqueue deduplication."""

from __future__ import annotations

from pathlib import Path

from cotutorial.queue_autonomous import (
    make_normalized_autonomous_executor,
    normalize_koru_result,
    parse_koru_queue_status,
    read_planfile_ticket_status,
)
from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    QueueTask,
    TaskExecutionResult,
    ingest_planfile_payload,
)


def test_parse_koru_queue_status_handles_real_stdout() -> None:
    stdout = (
        "  DSL: [07:53:24] koru ▸ QUEUE: start PLF-028\n"
        "koru queue: status=waiting_input ticket=PLF-028 executor=llm\n"
    )
    assert parse_koru_queue_status(stdout) == "waiting_input"
    assert parse_koru_queue_status("koru queue: status=target_not_runnable ticket=PLF-027") == "target_not_runnable"
    assert parse_koru_queue_status("plain output without status") is None


def test_normalize_waiting_input_prevents_planfile_reenqueue_churn(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "dedupe.sqlite3")
    pf_payload = {
        "schema": "planfile.executable-queue/v1",
        "repository": "heyasa/heyasa",
        "candidates": [
            {"id": "PLF-028", "name": "Needs contract", "priority": "high", "repository": "heyasa/heyasa"},
            {"id": "PLF-027", "name": "Not runnable", "priority": "critical", "repository": "heyasa/heyasa"},
        ],
    }
    first_ingest = ingest_planfile_payload(store, pf_payload)
    assert first_ingest["enqueued"] == 2

    def fake_inner(task: QueueTask) -> TaskExecutionResult:
        tid = task.payload["ticket_id"]
        if tid == "PLF-028":
            return TaskExecutionResult(
                status="done",
                summary="koru exited 0",
                receipt={
                    "dispatcher": "koru",
                    "returncode": 0,
                    "stdout": "koru queue: status=waiting_input ticket=PLF-028 executor=llm\n",
                },
            )
        return TaskExecutionResult(
            status="retry",
            summary="koru exited 1",
            error="not runnable",
            receipt={
                "dispatcher": "koru",
                "returncode": 1,
                "stdout": "koru queue: status=target_not_runnable ticket=PLF-027 executor=-\n",
            },
        )

    runner = ContinuousQueueRunner(
        store,
        executor=make_normalized_autonomous_executor(inner_executor=fake_inner),
    )
    res = runner.drain()
    assert res["counters"]["awaiting_human"] == 1
    assert res["counters"]["quarantined"] == 1
    assert res["counters"]["done"] == 0

    tasks = {t.payload["ticket_id"]: t for t in store.list_tasks(queue_name="planfile:heyasa/heyasa")}
    assert tasks["PLF-028"].status == "awaiting_human"
    assert tasks["PLF-028"].attempts == 1
    assert tasks["PLF-027"].status == "quarantined"
    assert tasks["PLF-027"].attempts == 1
    assert tasks["PLF-027"].error_class == "target_not_runnable"

    # Re-ingesting the same Planfile payload must deduplicate BOTH (zero re-enqueue churn!)
    second_ingest = ingest_planfile_payload(store, pf_payload)
    assert second_ingest["enqueued"] == 0
    assert second_ingest["deduplicated"] == 2


def test_normalize_ignores_non_koru_results() -> None:
    res = TaskExecutionResult(status="done", summary="ok", receipt={"dispatcher": "willman", "stdout": "koru queue: status=waiting_input"})
    out = normalize_koru_result(res)
    assert out.status == "done"


def test_parse_and_normalize_infrastructure_error_bounded_retry_and_escalation() -> None:
    assert parse_koru_queue_status("koru queue: status=infrastructure_error ticket=PLF-030") == "infrastructure_error"

    base_res = TaskExecutionResult(
        status="retry",
        summary="koru exited 1",
        error="ModuleNotFoundError: foo",
        error_class="execution_error",
        receipt={
            "dispatcher": "koru",
            "returncode": 1,
            "stdout": "koru queue: status=infrastructure_error ticket=PLF-030\n",
        },
    )
    first = normalize_koru_result(base_res, attempt=1, max_infra_retries=2)
    assert first.status == "retry"
    assert first.error_class == "infrastructure_error"
    assert first.receipt["koru_status"] == "infrastructure_error"
    assert first.receipt["infrastructure_escalation"] is False

    second = normalize_koru_result(base_res, attempt=2, max_infra_retries=2)
    assert second.status == "quarantined"
    assert second.error_class == "infrastructure_error"
    assert second.receipt["infrastructure_escalation"] is True


def test_continuous_runner_retries_then_escalates_infrastructure_error(tmp_path: Path) -> None:
    store = QueueStore(tmp_path / "infra.sqlite3")
    pf_payload = {
        "schema": "planfile.executable-queue/v1",
        "repository": "heyasa/heyasa",
        "candidates": [
            {"id": "PLF-030", "name": "Broken env", "priority": "high", "repository": "heyasa/heyasa"},
        ],
    }
    first_ingest = ingest_planfile_payload(store, pf_payload)
    assert first_ingest["enqueued"] == 1

    def fake_inner(task: QueueTask) -> TaskExecutionResult:
        return TaskExecutionResult(
            status="retry",
            summary="koru exited 1",
            error="missing module",
            error_class="execution_error",
            receipt={
                "dispatcher": "koru",
                "returncode": 1,
                "stdout": "koru queue: status=infrastructure_error ticket=PLF-030\n",
            },
        )

    runner = ContinuousQueueRunner(
        store,
        executor=make_normalized_autonomous_executor(max_infra_retries=2, inner_executor=fake_inner),
        backoff_base_seconds=0.0,
        backoff_max_seconds=0.0,
    )
    first_run = runner.drain(max_tasks=1)
    assert first_run["counters"]["retried"] == 1
    assert first_run["counters"]["quarantined"] == 0
    task_after_1 = store.list_tasks(queue_name="planfile:heyasa/heyasa")[0]
    assert task_after_1.status == "pending"
    assert task_after_1.attempts == 1
    assert task_after_1.error_class == "infrastructure_error"

    import time
    time.sleep(0.02)

    second_run = runner.drain(max_tasks=1)
    assert second_run["counters"]["quarantined"] == 1
    task_after_2 = store.list_tasks(queue_name="planfile:heyasa/heyasa")[0]
    assert task_after_2.status == "quarantined"
    assert task_after_2.attempts == 2
    assert task_after_2.error_class == "infrastructure_error"

    reingest = ingest_planfile_payload(store, pf_payload)
    assert reingest["enqueued"] == 0
    assert reingest["deduplicated"] == 1


def test_normalize_unsupported_executor_quarantines_on_attempt_1() -> None:
    res = normalize_koru_result(
        TaskExecutionResult(
            status="retry",
            summary="koru exited 1",
            error="unsupported executor",
            error_class="execution_error",
            receipt={
                "dispatcher": "koru",
                "returncode": 1,
                "stdout": "koru queue: status=unsupported_executor ticket=PLF-28414 executor=-\n",
            },
        ),
        attempt=1,
    )
    assert res.status == "quarantined"
    assert res.error_class == "target_not_runnable"


def test_triage_quarantined_tasks_dry_run_reclassify_and_selective_retire(tmp_path: Path, capsys) -> None:
    import json
    from cotutorial.queue_autonomous import main as auto_main, triage_quarantined_tasks

    db_path = tmp_path / "triage.sqlite3"
    store = QueueStore(db_path)

    # 1) Legacy misclassified koru:target_not_runnable in backlog
    t_nr, _ = store.enqueue("planfile:heyasa/willman", title="PLF-1: backlog", kind="planfile_ticket", payload={"ticket_id": "PLF-1", "ticket": {"sprint": "backlog"}})
    store.complete_task(t_nr.task_id, status="quarantined", error="not runnable", error_class="execution_error", receipt={"dispatcher": "koru", "stdout": "koru queue: status=target_not_runnable ticket=PLF-1"})

    # 2) Legacy misclassified koru:infrastructure_error
    t_infra, _ = store.enqueue("planfile:subactor/supervisor", title="PLF-2: infra", kind="planfile_ticket", payload={"ticket_id": "PLF-2", "ticket": {"sprint": "current"}})
    store.complete_task(t_infra.task_id, status="quarantined", error="env fail", error_class="execution_error", receipt={"dispatcher": "koru", "stdout": "koru queue: status=infrastructure_error ticket=PLF-2"})

    # 3) Real shell execution_error (must stay quarantined!)
    t_shell, _ = store.enqueue("live:oqlos", title="check plesk", kind="shell", payload={"command": "false"})
    store.complete_task(t_shell.task_id, status="quarantined", error="exit 1", error_class="execution_error", receipt={"kind": "shell", "returncode": 1})

    dry = triage_quarantined_tasks(store, apply=False)
    assert dry["applied"] is False
    assert dry["total_quarantined"] == 3
    assert dry["misclassified_legacy"] == 2
    assert dry["retirable_non_runnable"] == 1
    assert dry["by_category"] == {"koru_infrastructure_error": 1, "koru_non_runnable": 1, "shell_execution_error": 1}

    backup = tmp_path / "backup.json"
    reclass = triage_quarantined_tasks(store, apply=True, retire_non_runnable=False, backup_path=backup)
    assert reclass["reclassified"] == 2 and reclass["retired"] == 0 and backup.is_file()
    assert store.get_task(t_nr.task_id).error_class == "target_not_runnable"
    assert store.get_task(t_nr.task_id).status == "quarantined"
    assert store.get_task(t_infra.task_id).error_class == "infrastructure_error"

    retired = triage_quarantined_tasks(store, apply=True, retire_non_runnable=True, backup_path=backup)
    assert retired["retired"] == 1
    assert store.get_task(t_nr.task_id).status == "cancelled"
    assert store.get_task(t_infra.task_id).status == "quarantined"
    assert store.get_task(t_shell.task_id).status == "quarantined"

    assert auto_main(["--db", str(db_path), "triage-quarantine", "--json"]) == 0
    cli_report = json.loads(capsys.readouterr().out)
    assert cli_report["schema"] == "cotutorial.quarantine-triage/v1"
    assert cli_report["total_quarantined"] == 2


def test_read_planfile_ticket_status_and_reconcile_external_transitions(tmp_path: Path) -> None:
    import json

    repo = tmp_path / "oqlos-com"
    fast_cache = repo / ".planfile" / "sprints" / "current.yaml.fast.json"
    fast_cache.parent.mkdir(parents=True)
    fast_cache.write_text(
        json.dumps(
            {
                "data": {
                    "sprint": {
                        "tickets": [
                            {"id": "PLF-065", "status": "DONE"},
                            {"id": "PLF-075", "status": "in_progress"},
                            {"id": "PLF-076", "status": "blocked"},
                            {"id": "PLF-077", "status": "open"},
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    assert read_planfile_ticket_status(str(repo), "PLF-065") == "done"
    assert read_planfile_ticket_status(str(repo), "PLF-075") == "in_progress"
    assert read_planfile_ticket_status(str(repo), "PLF-076") == "blocked"
    assert read_planfile_ticket_status(str(repo), "PLF-999") is None
    assert read_planfile_ticket_status(str(tmp_path / "missing"), "PLF-065") is None

    def make_nr(tid: str) -> TaskExecutionResult:
        return TaskExecutionResult(
            status="retry",
            summary="koru exited 1",
            error=f"Requested ticket {tid} is not runnable in the selected queue",
            error_class="execution_error",
            receipt={
                "dispatcher": "koru",
                "ticket_id": tid,
                "repo_path": str(repo),
                "returncode": 1,
                "stdout": f"koru queue: status=target_not_runnable ticket={tid} executor=-\n",
            },
        )

    settled = normalize_koru_result(make_nr("PLF-065"), attempt=1)
    assert settled.status == "cancelled"
    assert settled.error_class == "externally_settled"
    assert settled.receipt["planfile_status"] == "done"

    claimed = normalize_koru_result(make_nr("PLF-075"), attempt=1)
    assert claimed.status == "cancelled"
    assert claimed.error_class == "externally_claimed"
    assert claimed.receipt["planfile_status"] == "in_progress"

    blocked = normalize_koru_result(make_nr("PLF-076"), attempt=1)
    assert blocked.status == "awaiting_human"
    assert blocked.error_class == "human_boundary"
    assert blocked.receipt["planfile_status"] == "blocked"

    still_open = normalize_koru_result(make_nr("PLF-077"), attempt=1)
    assert still_open.status == "quarantined"
    assert still_open.error_class == "target_not_runnable"


def test_runner_reconciles_external_claim_and_completion_without_quarantine_or_reenqueue(tmp_path: Path) -> None:
    import json

    repo = tmp_path / "oqlos-com"
    fast_cache = repo / ".planfile" / "sprints" / "current.yaml.fast.json"
    fast_cache.parent.mkdir(parents=True)
    fast_cache.write_text(
        json.dumps(
            {
                "data": {
                    "sprint": {
                        "tickets": [
                            {"id": "PLF-065", "status": "done"},
                            {"id": "PLF-075", "status": "in_progress"},
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    store = QueueStore(tmp_path / "reconcile.sqlite3")
    pf_payload = {
        "schema": "planfile.executable-queue/v1",
        "repository": "oqlos/oqlos-com",
        "candidates": [
            {"id": "PLF-065", "name": "Done externally", "repository": "oqlos/oqlos-com"},
            {"id": "PLF-075", "name": "Claimed externally", "repository": "oqlos/oqlos-com"},
        ],
    }
    assert ingest_planfile_payload(store, pf_payload)["enqueued"] == 2

    def fake_inner(task: QueueTask) -> TaskExecutionResult:
        tid = task.payload["ticket_id"]
        return TaskExecutionResult(
            status="retry",
            summary="koru exited 1",
            error=f"Requested ticket {tid} is not runnable in the selected queue",
            receipt={
                "dispatcher": "koru",
                "ticket_id": tid,
                "repo_path": str(repo),
                "returncode": 1,
                "stdout": f"koru queue: status=target_not_runnable ticket={tid} executor=-\n",
            },
        )

    runner = ContinuousQueueRunner(
        store,
        executor=make_normalized_autonomous_executor(inner_executor=fake_inner),
    )
    res = runner.drain()
    assert res["counters"]["quarantined"] == 0
    assert res["counters"]["cancelled"] == 2

    tasks = {t.payload["ticket_id"]: t for t in store.list_tasks(queue_name="planfile:oqlos/oqlos-com")}
    assert tasks["PLF-065"].status == "cancelled"
    assert tasks["PLF-065"].error_class == "externally_settled"
    assert tasks["PLF-075"].status == "cancelled"
    assert tasks["PLF-075"].error_class == "externally_claimed"

    reingest = ingest_planfile_payload(store, pf_payload)
    assert reingest["enqueued"] == 0
    assert reingest["deduplicated"] == 2


def test_read_planfile_ticket_status_falls_back_to_archived_sprint_caches(tmp_path: Path) -> None:
    import json

    repo = tmp_path / "repo"
    sprints = repo / ".planfile" / "sprints"
    sprints.mkdir(parents=True)
    (sprints / "current.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-10", "status": "open"}]}}}),
        encoding="utf-8",
    )
    (sprints / "history-2026-12-20.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-10", "status": "done"}, {"id": "PLF-11", "status": "closed"}]}}}),
        encoding="utf-8",
    )
    (sprints / "history-2026-12-22.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-12", "status": "DONE"}, {"id": "PLF-11", "status": "cancelled"}]}}}),
        encoding="utf-8",
    )
    (sprints / "backlog.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-13", "status": "done"}]}}}),
        encoding="utf-8",
    )
    (sprints / "history-2026-12-21.yaml.fast.json").write_text("{invalid json", encoding="utf-8")

    # current takes precedence over history
    assert read_planfile_ticket_status(str(repo), "PLF-10") == "open"
    # newest history wins over older history
    assert read_planfile_ticket_status(str(repo), "PLF-11") == "cancelled"
    assert read_planfile_ticket_status(str(repo), "PLF-12") == "done"
    # backlog fallback works and corrupt JSON does not abort search
    assert read_planfile_ticket_status(str(repo), "PLF-13") == "done"
    assert read_planfile_ticket_status(str(repo), "PLF-404") is None


def test_reconcile_settled_planfile_tasks_dry_run_apply_and_cli(tmp_path: Path, capsys) -> None:
    import json
    from cotutorial.queue_autonomous import main as auto_main, reconcile_settled_planfile_tasks

    repo_a = tmp_path / "org" / "repo-a"
    sprints_a = repo_a / ".planfile" / "sprints"
    sprints_a.mkdir(parents=True)
    (sprints_a / "current.yaml.fast.json").write_text(
        json.dumps(
            {
                "data": {
                    "sprint": {
                        "tickets": [
                            {"id": "PLF-1", "status": "done"},
                            {"id": "PLF-2", "status": "open"},
                            {"id": "PLF-3", "status": "blocked"},
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (sprints_a / "history-2026-12-22.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-4", "status": "DONE"}]}}}),
        encoding="utf-8",
    )
    repo_b = tmp_path / "org" / "repo-b"
    sprints_b = repo_b / ".planfile" / "sprints"
    sprints_b.mkdir(parents=True)
    (sprints_b / "history-2026-12-22.yaml.fast.json").write_text(
        json.dumps({"data": {"sprint": {"tickets": [{"id": "PLF-5", "status": "closed"}]}}}),
        encoding="utf-8",
    )

    db_path = tmp_path / "reconcile-settled.sqlite3"
    store = QueueStore(db_path)

    def park(queue: str, title: str, payload: dict, receipt: dict) -> str:
        task, _ = store.enqueue(queue, title=title, kind="planfile_ticket", payload=payload)
        store.complete_task(task.task_id, status="awaiting_human", error=None, error_class="human_boundary", receipt=receipt)
        return task.task_id

    pf_payload = {
        "schema": "planfile.executable-queue/v1",
        "repository": "org/repo-a",
        "candidates": [{"id": "PLF-4", "name": "hist", "repository": "org/repo-a"}],
    }
    assert ingest_planfile_payload(store, pf_payload)["enqueued"] == 1
    t_done_hist = store.list_tasks(queue_name="planfile:org/repo-a")[0].task_id
    store.complete_task(
        t_done_hist,
        status="awaiting_human",
        error=None,
        error_class="human_boundary",
        receipt={"repo_path": str(repo_a)},
    )

    t_done_cur = park("planfile:org/repo-a", "PLF-1: cur", {"ticket_id": "PLF-1"}, {"repo_path": str(repo_a)})
    t_open = park("planfile:org/repo-a", "PLF-2: open", {"ticket_id": "PLF-2"}, {"repo_path": str(repo_a)})
    t_blocked = park("planfile:org/repo-a", "PLF-3: blocked", {"ticket_id": "PLF-3"}, {"repo_path": str(repo_a)})
    t_ws = park("planfile:org/repo-b", "PLF-5: ws fallback", {"project": "org/repo-b", "ticket_id": "PLF-5"}, {})
    t_non_pf = park("live:oqlos", "PLF-1: unrelated shell", {"ticket_id": "PLF-1"}, {"repo_path": str(repo_a)})

    dry = reconcile_settled_planfile_tasks(store, apply=False, workspace_root=tmp_path)
    assert dry["schema"] == "cotutorial.planfile-reconcile/v1"
    assert dry["applied"] is False
    assert dry["total_checked"] == 5
    assert dry["settled_count"] == 3
    assert dry["reconciled"] == 0
    assert dry["by_planfile_status"] == {"closed": 1, "done": 2}
    assert store.get_task(t_done_hist).status == "awaiting_human"

    assert auto_main([
        "--db", str(db_path),
        "reconcile-settled",
        "--workspace-root", str(tmp_path),
        "--apply",
        "--json",
    ]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["applied"] is True
    assert report["reconciled"] == 3

    for settled_id, expected_pf in ((t_done_cur, "done"), (t_done_hist, "done"), (t_ws, "closed")):
        task = store.get_task(settled_id)
        assert task.status == "cancelled"
        assert task.error_class == "externally_settled"
        assert task.receipt["planfile_status"] == expected_pf
        assert task.receipt["previous_status"] == "awaiting_human"
        assert task.receipt["reconciled_by"] == "cotutorial.queue_autonomous"

    assert store.get_task(t_open).status == "awaiting_human"
    assert store.get_task(t_blocked).status == "awaiting_human"
    assert store.get_task(t_non_pf).status == "awaiting_human"

    # Re-ingest settled ticket must deduplicate cleanly
    reingest = ingest_planfile_payload(store, pf_payload)
    assert reingest["enqueued"] == 0
    assert reingest["deduplicated"] == 1
