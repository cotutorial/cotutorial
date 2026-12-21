"""Normalized autonomous multi-queue runner with Koru outcome classification.

Wraps `cotutorial.queue_dispatchers` so that:
- `koru queue: status=waiting_input` (and `human_required` / `blocked`) is
  parked as `awaiting_human` instead of `done`, preserving active deduplication
  across periodic Planfile refreshes;
- `koru queue: status=target_not_runnable` (and `no_runnable_tickets`) is
  quarantined immediately on attempt 1 instead of wasting retries.
"""

from __future__ import annotations

import json
import re
import signal
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial.queue_dispatchers import (
    DEFAULT_WILLMAN_HUB,
    build_parser as _base_build_parser,
    make_autonomous_executor,
)
from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    QueueTask,
    TaskExecutionResult,
    default_queue_db_path,
)

_KORU_STATUS_RE = re.compile(r"koru\s+queue:\s+status=([a-zA-Z0-9_-]+)", re.IGNORECASE)

DEFAULT_MAX_INFRA_RETRIES = 2
HUMAN_WAIT_STATUSES = frozenset({"waiting_input", "human_required", "awaiting_human", "needs_input"})
NON_RUNNABLE_STATUSES = frozenset({"target_not_runnable", "no_runnable_tickets", "not_runnable"})
INFRASTRUCTURE_ERROR_STATUSES = frozenset({
    "infrastructure_error",
    "environment_error",
    "import_error",
    "dependency_error",
})


def parse_koru_queue_status(stdout: str = "", stderr: str = "") -> Optional[str]:
    """Extract the `status=<value>` reported by `koru --queue` output, if present."""
    for text in (stdout, stderr):
        if not text:
            continue
        matches = _KORU_STATUS_RE.findall(text)
        if matches:
            return str(matches[-1]).strip().lower()
    return None


def normalize_koru_result(
    result: TaskExecutionResult,
    *,
    attempt: Optional[int] = None,
    max_infra_retries: int = DEFAULT_MAX_INFRA_RETRIES,
) -> TaskExecutionResult:
    """Reclassify Koru waiting_input, target_not_runnable, and infrastructure_error outcomes."""
    receipt = dict(result.receipt or {})
    if receipt.get("dispatcher") != "koru":
        return result

    koru_status = parse_koru_queue_status(
        str(receipt.get("stdout") or ""),
        str(receipt.get("stderr") or ""),
    )
    if not koru_status:
        return result

    receipt["koru_status"] = koru_status
    if koru_status in HUMAN_WAIT_STATUSES:
        return TaskExecutionResult(
            status="awaiting_human",
            summary=f"koru status={koru_status}: parked for human input",
            error=None,
            error_class="human_boundary",
            receipt=receipt,
        )
    if koru_status in NON_RUNNABLE_STATUSES:
        return TaskExecutionResult(
            status="quarantined",
            summary=f"koru status={koru_status}: quarantined without retry",
            error=result.error or f"koru status={koru_status}",
            error_class="target_not_runnable",
            receipt=receipt,
        )
    if koru_status in INFRASTRUCTURE_ERROR_STATUSES:
        retry_cap = max(1, int(max_infra_retries))
        if attempt is not None and attempt >= retry_cap:
            receipt["infrastructure_escalation"] = True
            return TaskExecutionResult(
                status="quarantined",
                summary=f"koru status={koru_status}: escalated after {attempt} attempt(s)",
                error=result.error or f"koru status={koru_status}",
                error_class="infrastructure_error",
                receipt=receipt,
            )
        receipt["infrastructure_escalation"] = False
        return TaskExecutionResult(
            status="retry",
            summary=f"koru status={koru_status}: bounded infrastructure retry",
            error=result.error or f"koru status={koru_status}",
            error_class="infrastructure_error",
            receipt=receipt,
        )
    return TaskExecutionResult(
        status=result.status,
        summary=result.summary,
        error=result.error,
        error_class=result.error_class,
        receipt=receipt,
    )


def make_normalized_autonomous_executor(
    *,
    mode: str = "auto",
    willman_hub: str = DEFAULT_WILLMAN_HUB,
    koru_bin: Optional[str] = None,
    willman_bin: Optional[str] = None,
    koru_timeout: float = 300.0,
    willman_timeout: float = 60.0,
    enqueue_only: bool = True,
    dry_run: bool = False,
    max_infra_retries: int = DEFAULT_MAX_INFRA_RETRIES,
    inner_executor: Optional[Callable[[QueueTask], TaskExecutionResult]] = None,
) -> Callable[[QueueTask], TaskExecutionResult]:
    """Build an autonomous executor that normalizes Koru queue outcomes."""
    delegate = inner_executor or make_autonomous_executor(
        mode=mode,
        willman_hub=willman_hub,
        koru_bin=koru_bin,
        willman_bin=willman_bin,
        koru_timeout=koru_timeout,
        willman_timeout=willman_timeout,
        enqueue_only=enqueue_only,
        dry_run=dry_run,
    )

    def _execute(task: QueueTask) -> TaskExecutionResult:
        return normalize_koru_result(
            delegate(task),
            attempt=task.attempts,
            max_infra_retries=max_infra_retries,
        )

    return _execute


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _base_build_parser()
    parser.prog = "python -m cotutorial.queue_autonomous"
    args = parser.parse_args(argv)
    db_path = Path(args.db).expanduser() if args.db else default_queue_db_path()
    store = QueueStore(db_path)
    executor = make_normalized_autonomous_executor(
        mode=args.dispatcher,
        willman_hub=args.willman_hub,
        dry_run=bool(args.dry_run),
    )

    if args.command == "drain":
        runner = ContinuousQueueRunner(
            store,
            executor=executor,
            inbox_dir=args.inbox_dir or None,
            uribus_log=args.uribus_log or None,
        )
        res = runner.drain(max_tasks=args.max_tasks)
        print(json.dumps(res, indent=2, ensure_ascii=False)) if args.json else print(
            f"drained={res['processed']} done={res['counters']['done']} awaiting_human={res['counters']['awaiting_human']} quarantined={res['counters']['quarantined']}"
        )
        return 0

    if args.command == "run":
        stop_event = threading.Event()

        def _handle_sig(_signum: int, _frame: Any) -> None:
            stop_event.set()

        try:
            signal.signal(signal.SIGINT, _handle_sig)
            signal.signal(signal.SIGTERM, _handle_sig)
        except ValueError:
            pass

        worker_count = max(1, int(args.workers))
        results: List[Dict[str, Any]] = []
        threads: List[threading.Thread] = []

        def _worker(idx: int) -> None:
            runner = ContinuousQueueRunner(
                store,
                executor=executor,
                worker_id=f"norm-worker-{idx + 1}",
                lease_seconds=args.lease_seconds,
                inbox_dir=args.inbox_dir or None if idx == 0 else None,
                planfile_projects=args.planfile_project if idx == 0 else (),
                planfile_fleet=bool(args.planfile_fleet) if idx == 0 else False,
                intake_interval_seconds=args.intake_interval,
                planfile_force_refresh_seconds=args.planfile_refresh_seconds,
                prune_interval_seconds=args.prune_interval if idx == 0 else 0.0,
                uribus_log=args.uribus_log or None,
            )
            results.append(
                runner.run_continuous(
                    poll_interval_seconds=args.interval,
                    max_cycles=args.max_cycles,
                    stop_event=stop_event,
                )
            )

        if worker_count == 1:
            _worker(0)
        else:
            for i in range(worker_count):
                th = threading.Thread(target=_worker, args=(i,), daemon=False)
                th.start()
                threads.append(th)
            for th in threads:
                th.join()

        out = results[0] if len(results) == 1 else {"workers": results, "summary": store.summary()}
        print(json.dumps(out, indent=2, ensure_ascii=False)) if args.json else print(f"stopped workers={worker_count}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
