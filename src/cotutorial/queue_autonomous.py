"""Normalized autonomous multi-queue runner with Koru outcome classification.

Wraps `cotutorial.queue_dispatchers` so that:
- `koru queue: status=waiting_input` (and `human_required` / `blocked`) is
  parked as `awaiting_human` instead of `done`, preserving active deduplication
  across periodic Planfile refreshes;
- `koru queue: status=target_not_runnable` (and `no_runnable_tickets`) is
  quarantined immediately on attempt 1 instead of wasting retries.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import re
import signal
import threading
import time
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
NON_RUNNABLE_STATUSES = frozenset({"target_not_runnable", "no_runnable_tickets", "not_runnable", "unsupported_executor"})
EXTERNALLY_SETTLED_PLANFILE_STATUSES = frozenset({"done", "completed", "closed", "cancelled", "canceled"})
EXTERNALLY_CLAIMED_PLANFILE_STATUSES = frozenset({"in_progress", "running", "claimed", "review"})
EXTERNAL_HUMAN_WAIT_PLANFILE_STATUSES = frozenset({"blocked", "awaiting_human", "paused"})
INFRASTRUCTURE_ERROR_STATUSES = frozenset({
    "infrastructure_error",
    "environment_error",
    "import_error",
    "dependency_error",
})


def read_planfile_ticket_status(repo_path: str, ticket_id: str) -> Optional[str]:
    """Read current Planfile status for ``ticket_id`` from local ``.planfile`` cache."""
    if not repo_path or not ticket_id:
        return None
    fast_path = Path(repo_path) / ".planfile" / "sprints" / "current.yaml.fast.json"
    try:
        raw = json.loads(fast_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    data = raw.get("data")
    sprint = data.get("sprint") if isinstance(data, dict) else None
    tickets = sprint.get("tickets") if isinstance(sprint, dict) else raw.get("tickets")
    if isinstance(tickets, dict):
        items: Sequence[Any] = list(tickets.values())
    elif isinstance(tickets, list):
        items = tickets
    else:
        return None
    target = ticket_id.strip()
    for item in items:
        if isinstance(item, dict) and str(item.get("id") or "").strip() == target:
            status = str(item.get("status") or "").strip().lower()
            return status or None
    return None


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
    status_resolver: Optional[Callable[[str, str], Optional[str]]] = read_planfile_ticket_status,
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
        repo_path = str(receipt.get("repo_path") or "").strip()
        ticket_id = str(receipt.get("ticket_id") or "").strip()
        live_status = (
            status_resolver(repo_path, ticket_id)
            if repo_path and ticket_id and status_resolver is not None
            else None
        )
        if live_status in EXTERNALLY_SETTLED_PLANFILE_STATUSES:
            receipt["planfile_status"] = live_status
            return TaskExecutionResult(
                status="cancelled",
                summary=f"koru status={koru_status}: ticket {ticket_id} already {live_status} in Planfile",
                error=None,
                error_class="externally_settled",
                receipt=receipt,
            )
        if live_status in EXTERNALLY_CLAIMED_PLANFILE_STATUSES:
            receipt["planfile_status"] = live_status
            return TaskExecutionResult(
                status="cancelled",
                summary=f"koru status={koru_status}: ticket {ticket_id} already {live_status} externally",
                error=None,
                error_class="externally_claimed",
                receipt=receipt,
            )
        if live_status in EXTERNAL_HUMAN_WAIT_PLANFILE_STATUSES:
            receipt["planfile_status"] = live_status
            return TaskExecutionResult(
                status="awaiting_human",
                summary=f"koru status={koru_status}: ticket {ticket_id} is {live_status} in Planfile",
                error=None,
                error_class="human_boundary",
                receipt=receipt,
            )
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


def classify_quarantined_task(task: QueueTask) -> Dict[str, Any]:
    """Classify one quarantined task into its deterministic root-cause category."""
    receipt = task.receipt if isinstance(task.receipt, dict) else {}
    payload = task.payload if isinstance(task.payload, dict) else {}
    ticket = payload.get("ticket") if isinstance(payload.get("ticket"), dict) else {}
    sprint = str(ticket.get("sprint") or "").strip() or None
    koru_status = (
        parse_koru_queue_status(str(receipt.get("stdout") or ""), str(receipt.get("stderr") or ""))
        if receipt.get("dispatcher") == "koru"
        else None
    )
    if koru_status in NON_RUNNABLE_STATUSES or task.error_class == "target_not_runnable":
        category, canonical, retirable = "koru_non_runnable", "target_not_runnable", True
    elif koru_status in INFRASTRUCTURE_ERROR_STATUSES or task.error_class == "infrastructure_error":
        category, canonical, retirable = "koru_infrastructure_error", "infrastructure_error", False
    elif task.error_class == "schema_error":
        category, canonical, retirable = "schema_error", "schema_error", False
    elif task.error_class == "transient_comm_error":
        category, canonical, retirable = "transient_comm_error", "transient_comm_error", False
    elif task.kind == "shell":
        category, canonical, retirable = "shell_execution_error", task.error_class or "execution_error", False
    else:
        category, canonical, retirable = "other_execution_error", task.error_class or "execution_error", False
    return {
        "task_id": task.task_id,
        "queue_name": task.queue_name,
        "kind": task.kind,
        "sprint": sprint,
        "current_error_class": task.error_class,
        "canonical_error_class": canonical,
        "koru_status": koru_status,
        "category": category,
        "retirable": retirable,
        "misclassified": task.error_class != canonical,
    }


def triage_quarantined_tasks(
    store: QueueStore,
    *,
    apply: bool = False,
    retire_non_runnable: bool = False,
    backup_path: Optional[Path] = None,
    queue_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Audit, reclassify, and optionally retire non-runnable quarantined tasks with JSON backup."""
    tasks = store.list_tasks(queue_name=queue_name or None, status="quarantined", limit=10000)
    by_category: Counter[str] = Counter()
    by_sprint: Counter[str] = Counter()
    plan: List[tuple[QueueTask, Dict[str, Any], bool]] = []
    misclassified = 0
    retirable_count = 0

    for task in tasks:
        info = classify_quarantined_task(task)
        by_category[info["category"]] += 1
        by_sprint[info["sprint"] or "none"] += 1
        if info["misclassified"]:
            misclassified += 1
        if info["retirable"]:
            retirable_count += 1
        retire_this = bool(retire_non_runnable and info["retirable"])
        if info["misclassified"] or retire_this:
            plan.append((task, info, retire_this))

    reclassified = 0
    retired = 0
    written_backup: Optional[str] = None
    if apply and plan:
        dest = Path(backup_path).expanduser() if backup_path else store.db_path.with_name(
            f"{store.db_path.stem}.triage-backup-{int(time.time())}.json"
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        snapshot = [
            {
                "task_id": t.task_id,
                "queue_name": t.queue_name,
                "status": t.status,
                "attempts": t.attempts,
                "last_error": t.last_error,
                "error_class": t.error_class,
                "payload": t.payload,
                "receipt": t.receipt,
                "classification": info,
            }
            for t, info, _ in plan
        ]
        dest.write_text(json.dumps({"tasks": snapshot}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written_backup = str(dest)
        for task, info, retire_this in plan:
            receipt = dict(task.receipt or {})
            receipt["triage"] = {
                "category": info["category"],
                "previous_error_class": task.error_class,
                "retired": retire_this,
            }
            store.complete_task(
                task.task_id,
                status="cancelled" if retire_this else "quarantined",
                error=task.last_error,
                error_class=info["canonical_error_class"],
                receipt=receipt,
            )
            if info["misclassified"]:
                reclassified += 1
            if retire_this:
                retired += 1

    return {
        "schema": "cotutorial.quarantine-triage/v1",
        "applied": bool(apply),
        "retire_non_runnable": bool(retire_non_runnable),
        "total_quarantined": len(tasks),
        "by_category": dict(sorted(by_category.items())),
        "by_sprint": dict(sorted(by_sprint.items())),
        "misclassified_legacy": misclassified,
        "retirable_non_runnable": retirable_count,
        "reclassified": reclassified,
        "retired": retired,
        "backup_path": written_backup,
    }


def _build_autonomous_parser() -> argparse.ArgumentParser:
    parser = _base_build_parser()
    parser.prog = "python -m cotutorial.queue_autonomous"
    sub_action = next(
        action for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    run_parser = sub_action.choices.get("run")
    if run_parser is not None:
        run_parser.add_argument("--planfile-sprint", default="active", help="Planfile sprint scope (default: active)")
    p_triage = sub_action.add_parser("triage-quarantine", help="Audit, reclassify, or retire non-runnable quarantined tasks")
    p_triage.add_argument("--queue", default="", help="Restrict triage to one queue name")
    p_triage.add_argument("--apply", action="store_true", help="Persist classification updates and optional retirements")
    p_triage.add_argument("--retire-non-runnable", action="store_true", help="Transition koru_non_runnable tasks to cancelled after JSON backup")
    p_triage.add_argument("--backup", default="", help="Path for reversible pre-triage JSON backup")
    p_triage.add_argument("--json", action="store_true", help="Emit JSON report")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_autonomous_parser()
    args = parser.parse_args(argv)
    db_path = Path(args.db).expanduser() if args.db else default_queue_db_path()
    store = QueueStore(db_path)

    if args.command == "triage-quarantine":
        out = triage_quarantined_tasks(
            store,
            apply=bool(args.apply),
            retire_non_runnable=bool(args.retire_non_runnable),
            backup_path=(Path(args.backup).expanduser() if args.backup else None),
            queue_name=args.queue or None,
        )
        print(json.dumps(out, indent=2, ensure_ascii=False)) if args.json else print(
            f"total={out['total_quarantined']} misclassified={out['misclassified_legacy']} "
            f"retirable={out['retirable_non_runnable']} reclassified={out['reclassified']} retired={out['retired']}"
        )
        return 0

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
                planfile_sprint=str(getattr(args, "planfile_sprint", "active") or "active"),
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
