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
