"""Autonomous Planfile ticket dispatchers bridging Co-Tutorial queues to Koru and Willman.

Allows `ContinuousQueueRunner` to execute unbound `planfile_ticket` tasks
autonomously across multiple repositories without human stalling, while
preserving fault isolation, backoff retries, and non-blocking `awaiting_human`
fallback when no automated backend can accept a task.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    QueueTask,
    SchemaTaskError,
    TaskExecutionResult,
    classify_error,
    default_queue_db_path,
    default_task_executor,
    error_tail,
)

KORU_STATUS_RE = re.compile(r"koru\s+queue:\s+status=([a-zA-Z0-9_-]+)", re.IGNORECASE)
DISPATCHER_MODES = frozenset({"park", "koru", "willman", "auto"})
DEFAULT_WILLMAN_HUB = os.environ.get("WILLMAN_HUB_URL", "http://127.0.0.1:8780")


def _resolve_repo_path(payload: dict[str, Any]) -> str:
    ticket = payload.get("ticket") if isinstance(payload.get("ticket"), dict) else {}
    for candidate in (
        payload.get("repo_path"),
        payload.get("cwd"),
        ticket.get("repo_path"),
        ticket.get("project_dir"),
    ):
        val = str(candidate or "").strip()
        if val and Path(val).expanduser().is_dir():
            return str(Path(val).expanduser().resolve())
    return ""


def _resolve_koru_cmd(koru_bin: str | None = None) -> list[str] | None:
    exe = koru_bin or shutil.which("koru")
    return [exe] if exe else None


def _resolve_willman_cmd(willman_bin: str | None = None) -> list[str] | None:
    if willman_bin:
        return [willman_bin]
    exe = shutil.which("willman")
    if exe:
        return [exe]
    try:
        home = Path.home()
    except RuntimeError:
        return None
    if not home.is_absolute():
        return None
    venv_py = home / "github/heyasa/willman/.venv/bin/python"
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return [str(venv_py), "-m", "willman.cli"]
    return None


def dispatch_to_koru(
    task: QueueTask,
    *,
    koru_bin: str | None = None,
    actor: str = "cotutorial-loop",
    timeout: float = 300.0,
    dry_run: bool = False,
) -> TaskExecutionResult:
    """Dispatch a Planfile ticket to `koru --queue --project <repo_path> --ticket <ticket_id>`."""
    payload = task.payload if isinstance(task.payload, dict) else {}
    ticket_id = str(payload.get("ticket_id") or "").strip()
    if not ticket_id:
        raise SchemaTaskError("planfile_ticket requires payload.ticket_id for koru dispatch")

    repo_path = _resolve_repo_path(payload)
    if not repo_path:
        return TaskExecutionResult(
            status="awaiting_human",
            summary=f"Koru dispatch skipped for {ticket_id}: local repo_path not found",
            error_class="human_boundary",
            receipt={"dispatcher": "koru", "ticket_id": ticket_id, "reason": "missing_repo_path"},
        )

    base_cmd = _resolve_koru_cmd(koru_bin)
    if not base_cmd:
        return TaskExecutionResult(
            status="retry",
            summary=f"koru binary not available for {ticket_id}",
            error="koru CLI not found in PATH",
            error_class="transient_comm_error",
            receipt={"dispatcher": "koru", "ticket_id": ticket_id, "repo_path": repo_path},
        )

    cmd = [
        *base_cmd,
        "--queue",
        "--project",
        repo_path,
        "--ticket",
        ticket_id,
        "--actor",
        actor,
        "--format",
        "json",
    ]
    if dry_run:
        cmd.append("--dry-run")

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(5.0, float(timeout)), check=False)
    receipt = {
        "dispatcher": "koru",
        "ticket_id": ticket_id,
        "repo_path": repo_path,
        "dry_run": bool(dry_run),
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "")[-2000:],
        "stderr": (proc.stderr or "")[-2000:],
    }
    # Koru prints its status before the text of the ticket, so read the first one in the whole
    # output: the shortened output can lose it, and the text of a ticket can quote another one.
    status_line = KORU_STATUS_RE.search(proc.stdout or "") or KORU_STATUS_RE.search(proc.stderr or "")
    if status_line:
        receipt["koru_status"] = status_line.group(1).lower()
    if proc.returncode == 0:
        return TaskExecutionResult(
            status="done",
            summary=f"koru dispatched {ticket_id} in {repo_path}",
            receipt=receipt,
        )
    err = error_tail(proc.stderr or proc.stdout or f"koru exited {proc.returncode}")
    err_cls = classify_error(err)
    return TaskExecutionResult(
        status="quarantined" if err_cls == "schema_error" else "retry",
        summary=f"koru failed for {ticket_id} (rc={proc.returncode})",
        error=err,
        error_class=err_cls,
        receipt=receipt,
    )


def dispatch_to_willman(
    task: QueueTask,
    *,
    willman_hub: str = DEFAULT_WILLMAN_HUB,
    willman_bin: str | None = None,
    timeout: float = 60.0,
    enqueue_only: bool = True,
    dry_run: bool = False,
) -> TaskExecutionResult:
    """Submit a Planfile ticket instruction to `willman-hub` mesh workers."""
    payload = task.payload if isinstance(task.payload, dict) else {}
    ticket_id = str(payload.get("ticket_id") or task.task_id).strip()
    project = str(payload.get("project") or task.queue_name).strip()
    instruction = f"Execute Planfile ticket {ticket_id} in {project}: {task.title}"

    if dry_run:
        return TaskExecutionResult(
            status="done",
            summary=f"[dry-run] would submit {ticket_id} to willman hub {willman_hub}",
            receipt={
                "dispatcher": "willman",
                "dry_run": True,
                "hub": willman_hub,
                "ticket_id": ticket_id,
                "instruction": instruction,
            },
        )

    base_cmd = _resolve_willman_cmd(willman_bin)
    if not base_cmd:
        return TaskExecutionResult(
            status="retry",
            summary=f"willman CLI unavailable for {ticket_id}",
            error="willman CLI not found",
            error_class="transient_comm_error",
            receipt={"dispatcher": "willman", "hub": willman_hub, "ticket_id": ticket_id},
        )

    cmd = [*base_cmd, "--hub", willman_hub, "submit", "--timeout", str(int(max(5.0, float(timeout))))]
    if enqueue_only:
        cmd.append("--enqueue-only")
    cmd.append(instruction)

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(5.0, float(timeout)), check=False)
    receipt = {
        "dispatcher": "willman",
        "hub": willman_hub,
        "ticket_id": ticket_id,
        "enqueue_only": bool(enqueue_only),
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "")[-2000:],
        "stderr": (proc.stderr or "")[-2000:],
    }
    if proc.returncode == 0:
        return TaskExecutionResult(
            status="done",
            summary=f"willman submitted {ticket_id} to {willman_hub}",
            receipt=receipt,
        )
    err = error_tail(proc.stderr or proc.stdout or f"willman exited {proc.returncode}")
    return TaskExecutionResult(
        status="retry",
        summary=f"willman submit failed for {ticket_id} (rc={proc.returncode})",
        error=err,
        error_class="transient_comm_error",
        receipt=receipt,
    )


def make_autonomous_executor(
    *,
    mode: str = "auto",
    willman_hub: str = DEFAULT_WILLMAN_HUB,
    koru_bin: str | None = None,
    willman_bin: str | None = None,
    koru_timeout: float = 300.0,
    willman_timeout: float = 60.0,
    enqueue_only: bool = True,
    dry_run: bool = False,
    base_executor: Callable[[QueueTask], TaskExecutionResult] = default_task_executor,
) -> Callable[[QueueTask], TaskExecutionResult]:
    """Build a task executor that routes unbound `planfile_ticket` tasks to Koru/Willman."""
    norm_mode = str(mode or "park").strip().lower()
    if norm_mode not in DISPATCHER_MODES:
        raise ValueError(f"Unsupported dispatcher mode: {mode} (expected one of {sorted(DISPATCHER_MODES)})")

    def _execute(task: QueueTask) -> TaskExecutionResult:
        if task.kind.strip().lower() != "planfile_ticket":
            return base_executor(task)
        payload = task.payload if isinstance(task.payload, dict) else {}
        # If the ticket explicitly binds a tutorial or command, run it directly via Co-Tutorial
        if payload.get("tutorial") or payload.get("command") or norm_mode == "park":
            return base_executor(task)
        if norm_mode == "koru":
            return dispatch_to_koru(task, koru_bin=koru_bin, timeout=koru_timeout, dry_run=dry_run)
        if norm_mode == "willman":
            return dispatch_to_willman(
                task,
                willman_hub=willman_hub,
                willman_bin=willman_bin,
                timeout=willman_timeout,
                enqueue_only=enqueue_only,
                dry_run=dry_run,
            )
        # mode == "auto": prefer koru when local repo_path + koru exist, else willman, else safe park
        if _resolve_repo_path(payload) and _resolve_koru_cmd(koru_bin):
            return dispatch_to_koru(task, koru_bin=koru_bin, timeout=koru_timeout, dry_run=dry_run)
        if _resolve_willman_cmd(willman_bin) or dry_run:
            return dispatch_to_willman(
                task,
                willman_hub=willman_hub,
                willman_bin=willman_bin,
                timeout=willman_timeout,
                enqueue_only=enqueue_only,
                dry_run=dry_run,
            )
        return base_executor(task)

    return _execute


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m cotutorial.queue_dispatchers",
        description="Co-Tutorial autonomous multi-queue runner with Koru & Willman Planfile dispatchers",
    )
    parser.add_argument("--db", default="", help="Path to SQLite WAL queue database")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Emit JSON output")
    sub_common.add_argument(
        "--dispatcher",
        choices=sorted(DISPATCHER_MODES),
        default="auto",
        help="Dispatcher for unbound planfile_ticket tasks (default: auto)",
    )
    sub_common.add_argument("--willman-hub", default=DEFAULT_WILLMAN_HUB, help="Willman hub REST URL")
    sub_common.add_argument("--dry-run", action="store_true", help="Dry-run external koru/willman dispatches")
    sub = parser.add_subparsers(dest="command", required=True)

    p_drain = sub.add_parser("drain", parents=[sub_common], help="Drain due tasks using autonomous dispatchers")
    p_drain.add_argument("--max-tasks", type=int, default=0)
    p_drain.add_argument("--inbox-dir", default="")
    p_drain.add_argument("--uribus-log", default="")

    p_run = sub.add_parser("run", parents=[sub_common], help="Run continuous autonomous multi-queue worker loop")
    p_run.add_argument("--interval", type=float, default=1.0)
    p_run.add_argument("--max-cycles", type=int, default=0)
    p_run.add_argument("--workers", type=int, default=3)
    p_run.add_argument("--lease-seconds", type=float, default=180.0)
    p_run.add_argument("--inbox-dir", default="")
    p_run.add_argument("--planfile-project", action="append", default=[])
    p_run.add_argument("--planfile-fleet", action="store_true")
    p_run.add_argument("--intake-interval", type=float, default=30.0)
    p_run.add_argument("--planfile-refresh-seconds", type=float, default=600.0)
    p_run.add_argument("--prune-interval", type=float, default=3600.0)
    p_run.add_argument("--uribus-log", default="")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db_path = Path(args.db).expanduser() if args.db else default_queue_db_path()
    store = QueueStore(db_path)
    executor = make_autonomous_executor(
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
        results: list[dict[str, Any]] = []
        threads: list[threading.Thread] = []

        def _worker(idx: int) -> None:
            runner = ContinuousQueueRunner(
                store,
                executor=executor,
                worker_id=f"auto-worker-{idx + 1}",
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
