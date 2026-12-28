"""Standalone CLI for Co-Tutorial's continuous unbounded multi-queue engine (`python -m cotutorial.queue_cli`)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cotutorial.queue_engine import (
    ContinuousQueueRunner,
    QueueStore,
    build_queue_control_tutorial,
    default_queue_db_path,
    ingest_inbox_dir,
    ingest_planfile_cli,
)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def resolve_queue_db_path(raw_db: str = "", base: Optional[Path] = None) -> Path:
    """Resolve the queue SQLite path, preferring an existing queues-live.sqlite3 over an absent default."""
    if raw_db:
        return Path(raw_db).expanduser()
    custom = os.environ.get("COTUTORIAL_QUEUE_DB", "").strip()
    if custom:
        return Path(custom).expanduser()
    default_db = default_queue_db_path(base=base)
    live_db = default_db.with_name("queues-live.sqlite3")
    if live_db.exists() and not default_db.exists():
        return live_db
    return default_db


def configure_queue_parser(
    parser: argparse.ArgumentParser,
    *,
    command_dest: str = "command",
) -> argparse.ArgumentParser:
    """Attach queue CLI flags and subcommands onto an argparse parser."""
    parser.add_argument(
        "--db",
        default="",
        help="Path to SQLite WAL queue database (default: repo queues-live.sqlite3 if present, else queues.sqlite3)",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument("--db", default=argparse.SUPPRESS, help="Path to SQLite WAL queue database")
    sub_common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Emit machine-readable JSON output")
    sub = parser.add_subparsers(dest=command_dest, required=True)

    p_enq = sub.add_parser("enqueue", parents=[sub_common], help="Enqueue a live/ad-hoc task into any named queue (auto-created)")
    p_enq.add_argument("--queue", required=True, help="Queue name (e.g. live:ops, planfile:oqlos)")
    p_enq.add_argument("--title", required=True, help="Human-readable task title")
    p_enq.add_argument("--kind", default="tutorial", help="Task kind: tutorial|shell|planfile_ticket|noop|probe (a probe is not checked: it waits for a person)")
    p_enq.add_argument("--payload", default="{}", help="JSON object payload")
    p_enq.add_argument("--priority", type=int, default=50, help="Task priority (lower runs first)")
    p_enq.add_argument("--max-attempts", type=int, default=3, help="Max retry attempts before quarantine")
    p_enq.add_argument("--dedupe-key", default="", help="Optional idempotency key within queue")

    p_ing = sub.add_parser("ingest-planfile", parents=[sub_common], help="Ingest pending tickets from `planfile executable-queue`")
    p_ing.add_argument("--project", default="", help="Single project directory")
    p_ing.add_argument("--fleet", action="store_true", help="Ingest across all fleet repositories")
    p_ing.add_argument("--sprint", default="active", help="Planfile sprint scope (default: active)")

    p_inbox = sub.add_parser("ingest-inbox", parents=[sub_common], help="Ingest live .json/.jsonl task files from an inbox directory")
    p_inbox.add_argument("inbox_dir", help="Directory containing live task files")

    sub.add_parser("status", parents=[sub_common], help="Show summary counts across all queues")

    p_list = sub.add_parser("list", parents=[sub_common], help="List tasks across queues")
    p_list.add_argument("--queue", default="", help="Filter by queue name")
    p_list.add_argument("--status", default="", help="Filter by status")
    p_list.add_argument("--limit", type=int, default=50, help="Maximum tasks to return")

    p_drain = sub.add_parser("drain", parents=[sub_common], help="Process runnable tasks across all queues until idle")
    p_drain.add_argument("--max-tasks", type=int, default=0, help="Max tasks to execute (0 = all due)")
    p_drain.add_argument("--inbox-dir", default="", help="Optional inbox dir to ingest before draining")
    p_drain.add_argument("--uribus-log", default="", help="Optional UriBus JSONL log path")

    p_run = sub.add_parser("run", parents=[sub_common], help="Run continuous unbounded multi-queue worker loop")
    p_run.add_argument("--interval", type=float, default=1.0, help="Idle poll interval in seconds")
    p_run.add_argument("--max-cycles", type=int, default=0, help="Max cycles (0 = unbounded continuous)")
    p_run.add_argument("--workers", type=int, default=1, help="Number of concurrent worker threads")
    p_run.add_argument("--lease-seconds", type=float, default=120.0, help="Task lease duration in seconds")
    p_run.add_argument("--inbox-dir", default="", help="Live inbox directory to poll for newly created tasks")
    p_run.add_argument("--planfile-project", action="append", default=[], help="Planfile project dir to poll (repeatable)")
    p_run.add_argument("--planfile-fleet", action="store_true", help="Poll `planfile executable-queue --fleet`")
    p_run.add_argument("--intake-interval", type=float, default=15.0, help="Seconds between intake polls")
    p_run.add_argument("--planfile-refresh-seconds", type=float, default=600.0, help="Force Planfile refresh interval even when .planfile mtime is unchanged")
    p_run.add_argument("--prune-interval", type=float, default=3600.0, help="Periodic completed-task prune & WAL checkpoint interval in seconds (0 disables)")
    p_run.add_argument("--uribus-log", default="", help="Append UriBus JSONL records")

    p_req = sub.add_parser("requeue", parents=[sub_common], help="Return quarantined or awaiting_human tasks to pending")
    p_req.add_argument("--task-id", default="", help="Specific task ID")
    p_req.add_argument("--queue", default="", help="Specific queue name")

    sub.add_parser("recover", parents=[sub_common], help="Reclaim expired worker leases")

    p_prune = sub.add_parser("prune", parents=[sub_common], help="Prune old completed/cancelled tasks and checkpoint SQLite WAL")
    p_prune.add_argument("--older-than-seconds", type=float, default=86400.0, help="Delete done/cancelled tasks older than N seconds")
    p_prune.add_argument("--max-keep", type=int, default=10000, help="Maximum recent done/cancelled tasks to retain")

    p_schema = sub.add_parser("schema", parents=[sub_common], help="Export Co-Tutorial control schema for continuous multi-queue management")
    p_schema.add_argument("--inbox-dir", default="", help="Optional inbox directory to embed in schema")
    p_schema.add_argument("--no-fleet", action="store_true", help="Single-project schema instead of fleet")

    return parser


def build_parser() -> argparse.ArgumentParser:
    """Build standalone parser for ``python -m cotutorial.queue_cli``."""
    parser = argparse.ArgumentParser(
        prog="python -m cotutorial.queue_cli",
        description="Co-Tutorial continuous unbounded multi-queue ticket & live-task engine",
    )
    return configure_queue_parser(parser, command_dest="command")


def dispatch_queue(args: argparse.Namespace, *, command_attr: str = "command") -> int:
    """Dispatch parsed ``queue`` arguments using ``resolve_queue_db_path``."""
    cmd = getattr(args, command_attr)
    db_path = resolve_queue_db_path(getattr(args, "db", ""))
    store = QueueStore(db_path)

    if cmd == "enqueue":
        try:
            payload = json.loads(args.payload)
            if not isinstance(payload, dict):
                raise ValueError("payload must be a JSON object")
        except Exception as exc:
            print(f"Invalid --payload JSON: {exc}", file=sys.stderr)
            return 2
        task, created = store.enqueue(
            args.queue,
            title=args.title,
            kind=args.kind,
            payload=payload,
            priority=args.priority,
            max_attempts=args.max_attempts,
            dedupe_key=args.dedupe_key or None,
        )
        out = {"created": created, "task": task.to_dict()}
        _print_json(out) if args.json else print(f"{'enqueued' if created else 'deduplicated'} {task.task_id} in {task.queue_name}")
        return 0

    if cmd == "ingest-planfile":
        res = ingest_planfile_cli(
            store,
            project_dir=args.project or None,
            fleet=bool(args.fleet),
            sprint=args.sprint,
        )
        _print_json(res) if args.json else print(f"planfile ingest: ok={res.get('ok')} enqueued={res.get('enqueued')} dedup={res.get('deduplicated', 0)}")
        return 0 if res.get("ok") else 1

    if cmd == "ingest-inbox":
        res = ingest_inbox_dir(store, args.inbox_dir)
        _print_json(res) if args.json else print(f"inbox ingest: files={res['files_processed']} enqueued={res['enqueued']} malformed={res['malformed']}")
        return 0

    if cmd == "status":
        summary = store.summary()
        if args.json:
            _print_json(summary)
        else:
            t = summary["totals"]
            print(
                f"queues={summary['queues_count']} total={summary['total_tasks']} "
                f"pending={t.get('pending', 0)} running={t.get('running', 0)} done={t.get('done', 0)} "
                f"awaiting_human={t.get('awaiting_human', 0)} quarantined={t.get('quarantined', 0)}"
            )
            for q in summary["queues"]:
                c = q["counts"]
                print(f"  - {q['queue_name']}: pending={c.get('pending', 0)} running={c.get('running', 0)} done={c.get('done', 0)} human={c.get('awaiting_human', 0)} quarantined={c.get('quarantined', 0)}")
        return 0

    if cmd == "list":
        tasks = store.list_tasks(
            queue_name=args.queue or None,
            status=args.status or None,
            limit=args.limit,
        )
        if args.json:
            _print_json([t.to_dict() for t in tasks])
        else:
            for t in tasks:
                print(f"{t.task_id} [{t.queue_name}] {t.status} ({t.attempts}/{t.max_attempts}) {t.title}")
        return 0

    if cmd == "drain":
        runner = ContinuousQueueRunner(
            store,
            inbox_dir=args.inbox_dir or None,
            uribus_log=args.uribus_log or None,
        )
        res = runner.drain(max_tasks=args.max_tasks)
        _print_json(res) if args.json else print(f"drained={res['processed']} done={res['counters']['done']} quarantined={res['counters']['quarantined']} awaiting_human={res['counters']['awaiting_human']}")
        return 0

    if cmd == "run":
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
                worker_id=f"cli-worker-{idx + 1}",
                lease_seconds=args.lease_seconds,
                inbox_dir=args.inbox_dir or None if idx == 0 else None,
                planfile_projects=args.planfile_project if idx == 0 else (),
                planfile_fleet=bool(args.planfile_fleet) if idx == 0 else False,
                intake_interval_seconds=args.intake_interval,
                planfile_force_refresh_seconds=args.planfile_refresh_seconds,
                prune_interval_seconds=args.prune_interval if idx == 0 else 0.0,
                uribus_log=args.uribus_log or None,
            )
            res = runner.run_continuous(
                poll_interval_seconds=args.interval,
                max_cycles=args.max_cycles,
                stop_event=stop_event,
            )
            results.append(res)

        if worker_count == 1:
            _worker(0)
        else:
            for i in range(worker_count):
                th = threading.Thread(target=_worker, args=(i,), daemon=False)
                th.start()
                threads.append(th)
            for th in threads:
                th.join()

        payload = results[0] if len(results) == 1 else {"workers": results, "summary": store.summary()}
        _print_json(payload) if args.json else print(f"stopped workers={worker_count} summary={store.summary()['totals']}")
        return 0

    if cmd == "requeue":
        count = store.requeue(
            task_id=args.task_id or None,
            queue_name=args.queue or None,
        )
        _print_json({"requeued": count}) if args.json else print(f"requeued={count}")
        return 0

    if cmd == "recover":
        count = store.reclaim_expired_leases()
        _print_json({"reclaimed": count}) if args.json else print(f"reclaimed={count}")
        return 0

    if cmd == "prune":
        res = store.prune_completed(older_than_seconds=args.older_than_seconds, max_keep=args.max_keep)
        _print_json(res) if args.json else print(f"pruned={res['deleted']}")
        return 0

    if cmd == "schema":
        tut = build_queue_control_tutorial(
            db_path=db_path,
            inbox_dir=args.inbox_dir or None,
            planfile_fleet=not bool(args.no_fleet),
        )
        _print_json(tut.to_dict())
        return 0

    return 2


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse arguments and execute standalone ``cotutorial.queue_cli`` command."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return dispatch_queue(args, command_attr="command")


if __name__ == "__main__":
    raise SystemExit(main())
