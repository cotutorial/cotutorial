"""Tests for Koru queue outcome normalization and re-enqueue deduplication."""

from __future__ import annotations

from pathlib import Path

from cotutorial.queue_autonomous import (
    make_normalized_autonomous_executor,
    normalize_koru_result,
    parse_koru_queue_status,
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
