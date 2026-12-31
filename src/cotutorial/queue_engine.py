"""Durable, fault-isolated, continuous multi-queue engine for Co-Tutorial.

Supports an unbounded number of dynamically created named queues (Planfile
ticket queues, live/ad-hoc operational tasks, and drop-in inbox streams) with:

- SQLite WAL persistence and concurrent reader/writer safety;
- Fair round-robin scheduling across arbitrary queues (no head-of-line blocking);
- Crash-safe lease tracking and automatic expired-lease reclamation;
- Error classification & isolation: schema/data errors -> quarantine,
  transient communication/timeout errors -> exponential backoff retry,
  human boundaries -> non-blocking ``awaiting_human`` parking;
- Constant O(1) in-memory footprint for continuous multi-hour/unbounded runs;
- Simple Co-Tutorial control schema projection (`build_queue_control_tutorial`).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sqlite3
import stat
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from cotutorial.models import Tutorial, TutorialStep
from cotutorial.uribus_runtime import _append_jsonl, _clean_seg, build_uribus_record

SCHEMA_VERSION = "cotutorial.multi-queue/v1"

TASK_STATUSES = frozenset({
    "pending",
    "running",
    "done",
    "awaiting_human",
    "quarantined",
    "cancelled",
})

NON_RUNNABLE_EXECUTORS = frozenset({
    "human",
    "bot",
    "operator",
    "manual",
})

NON_RUNNABLE_LABELS = frozenset({
    "needs-human",
    "human-only",
    "manual-only",
    "operator-only",
    "owner-decision",
    "deferred",
})

NON_RUNNABLE_QUEUES = frozenset({
    "coding-agent",
    "operator",
    "deferred",
})

DEFAULT_PLANFILE_DEDUPE_COOLDOWN_SECONDS = 3600.0

NON_RUNNABLE_ITEM_STATUSES = frozenset({
    "blocked",
    "awaiting_human",
    "paused",
    "cancelled",
    "done",
    "closed",
})

TRANSIENT_ERROR_MARKERS = (
    "timeout",
    "timed out",
    "connection refused",
    "connection reset",
    "temporarily unavailable",
    "429",
    "502",
    "503",
    "504",
    "rate limit",
    "network is unreachable",
    "broken pipe",
    "eof occurred",
    "lock",
    "busy",
)

SCHEMA_ERROR_MARKERS = (
    "schema",
    "jsondecodeerror",
    "invalid json",
    "missing required",
    "validationerror",
    "keyerror",
    "typeerror",
    "valueerror",
    "unknown task kind",
    "tutorialnotfounderror",
)


class SchemaTaskError(ValueError):
    """Non-retryable task data/schema error -> quarantined immediately."""


class TransientTaskError(RuntimeError):
    """Retryable communication/network/capacity error -> exponential backoff."""


@dataclass
class QueueTask:
    task_id: str
    queue_name: str
    title: str
    kind: str
    payload: Dict[str, Any]
    status: str = "pending"
    priority: int = 50
    attempts: int = 0
    max_attempts: int = 3
    next_run_at: float = 0.0
    lease_owner: Optional[str] = None
    lease_expires_at: Optional[float] = None
    dedupe_key: Optional[str] = None
    created_at: float = 0.0
    updated_at: float = 0.0
    completed_at: Optional[float] = None
    last_error: Optional[str] = None
    error_class: Optional[str] = None
    receipt: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "queue_name": self.queue_name,
            "title": self.title,
            "kind": self.kind,
            "payload": self.payload,
            "status": self.status,
            "priority": self.priority,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "next_run_at": self.next_run_at,
            "lease_owner": self.lease_owner,
            "lease_expires_at": self.lease_expires_at,
            "dedupe_key": self.dedupe_key,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
            "last_error": self.last_error,
            "error_class": self.error_class,
            "receipt": self.receipt,
        }


@dataclass
class TaskExecutionResult:
    status: str  # "done" | "awaiting_human" | "cancelled" | "retry" | "quarantined"
    summary: str = ""
    error: Optional[str] = None
    error_class: Optional[str] = None
    receipt: Dict[str, Any] = field(default_factory=dict)


def error_tail(text: str, limit: int = 500) -> str:
    """Shorten command output from the front: the cause of a failure is in its last lines."""
    return text.strip()[-limit:]


def classify_error(exc: BaseException | str) -> str:
    """Classify an exception or error text into schema_error, transient_comm_error, or execution_error."""
    if isinstance(exc, SchemaTaskError):
        return "schema_error"
    if isinstance(exc, (TransientTaskError, TimeoutError, ConnectionError)):
        return "transient_comm_error"
    text = f"{type(exc).__name__}: {exc}" if isinstance(exc, BaseException) else str(exc)
    low = text.lower()
    if any(m in low for m in TRANSIENT_ERROR_MARKERS):
        return "transient_comm_error"
    if any(m in low for m in SCHEMA_ERROR_MARKERS):
        return "schema_error"
    return "execution_error"


def default_queue_db_path(base: Optional[Path] = None) -> Path:
    custom = os.environ.get("COTUTORIAL_QUEUE_DB", "").strip()
    if custom:
        return Path(custom).expanduser()
    cur = (base or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate / ".subactor" / "recovery" / "cotutorial" / "queues.sqlite3"
    return Path.home() / ".config" / "cotutorial" / "queues.sqlite3"


def _row_to_task(row: sqlite3.Row) -> QueueTask:
    try:
        payload = json.loads(row["payload_json"]) if row["payload_json"] else {}
        if not isinstance(payload, dict):
            payload = {"raw": payload}
    except Exception:
        payload = {"_raw_malformed": row["payload_json"]}
    try:
        receipt = json.loads(row["receipt_json"]) if row["receipt_json"] else None
    except Exception:
        receipt = None
    return QueueTask(
        task_id=str(row["task_id"]),
        queue_name=str(row["queue_name"]),
        title=str(row["title"]),
        kind=str(row["kind"]),
        payload=payload,
        status=str(row["status"]),
        priority=int(row["priority"]),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        next_run_at=float(row["next_run_at"]),
        lease_owner=row["lease_owner"],
        lease_expires_at=float(row["lease_expires_at"]) if row["lease_expires_at"] is not None else None,
        dedupe_key=row["dedupe_key"],
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        completed_at=float(row["completed_at"]) if row["completed_at"] is not None else None,
        last_error=row["last_error"],
        error_class=row["error_class"],
        receipt=receipt,
    )


class QueueStore:
    """SQLite WAL-backed store supporting an unbounded number of queues and tasks."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS queues (
                        name TEXT PRIMARY KEY,
                        priority INTEGER NOT NULL DEFAULT 50,
                        paused INTEGER NOT NULL DEFAULT 0,
                        last_scheduled_at REAL NOT NULL DEFAULT 0.0,
                        schedule_seq INTEGER NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL,
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    );

                    CREATE TABLE IF NOT EXISTS tasks (
                        task_id TEXT PRIMARY KEY,
                        queue_name TEXT NOT NULL REFERENCES queues(name),
                        dedupe_key TEXT,
                        title TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        status TEXT NOT NULL DEFAULT 'pending',
                        priority INTEGER NOT NULL DEFAULT 50,
                        attempts INTEGER NOT NULL DEFAULT 0,
                        max_attempts INTEGER NOT NULL DEFAULT 3,
                        next_run_at REAL NOT NULL DEFAULT 0.0,
                        lease_owner TEXT,
                        lease_expires_at REAL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        completed_at REAL,
                        last_error TEXT,
                        error_class TEXT,
                        receipt_json TEXT
                    );

                    CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_active_dedupe
                        ON tasks(queue_name, dedupe_key)
                        WHERE dedupe_key IS NOT NULL AND status NOT IN ('done', 'cancelled');

                    CREATE INDEX IF NOT EXISTS idx_tasks_runnable
                        ON tasks(status, queue_name, next_run_at, priority, created_at);

                    CREATE INDEX IF NOT EXISTS idx_tasks_leases
                        ON tasks(status, lease_expires_at);
                    """
                )
                q_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(queues)").fetchall()}
                if "schedule_seq" not in q_cols:
                    conn.execute("ALTER TABLE queues ADD COLUMN schedule_seq INTEGER NOT NULL DEFAULT 0")
            finally:
                conn.close()

    def ensure_queue(
        self,
        queue_name: str,
        *,
        priority: int = 50,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> None:
        qname = str(queue_name or "").strip()
        if not qname:
            raise SchemaTaskError("queue_name must be non-empty")
        now = time.time()
        meta_json = json.dumps(dict(metadata or {}), ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO queues(name, priority, paused, last_scheduled_at, created_at, metadata_json)
                    VALUES (?, ?, 0, 0.0, ?, ?)
                    """,
                    (qname, int(priority), now, meta_json),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def set_queue_paused(self, queue_name: str, paused: bool) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "UPDATE queues SET paused = ? WHERE name = ?",
                    (1 if paused else 0, queue_name),
                )
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def enqueue(
        self,
        queue_name: str,
        *,
        title: str,
        kind: str = "tutorial",
        payload: Optional[Mapping[str, Any]] = None,
        priority: int = 50,
        max_attempts: int = 3,
        dedupe_key: Optional[str] = None,
        delay_seconds: float = 0.0,
        task_id: Optional[str] = None,
        queue_priority: int = 50,
        dedupe_cooldown_seconds: float = 0.0,
    ) -> Tuple[QueueTask, bool]:
        """Enqueue a task into any named queue (auto-created). Returns (task, created)."""
        qname = str(queue_name or "").strip()
        if not qname:
            raise SchemaTaskError("queue_name must be non-empty")
        now = time.time()
        tid = str(task_id or f"tsk_{secrets.token_hex(8)}")
        dkey = str(dedupe_key).strip() if dedupe_key is not None and str(dedupe_key).strip() else None
        payload_dict = dict(payload or {})
        payload_json = json.dumps(payload_dict, ensure_ascii=False)
        eff_delay = max(0.0, float(delay_seconds))
        next_run = 0.0 if eff_delay == 0.0 else (now + eff_delay)
        eff_max = max(1, int(max_attempts))

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO queues(name, priority, paused, last_scheduled_at, created_at, metadata_json)
                    VALUES (?, ?, 0, 0.0, ?, '{}')
                    """,
                    (qname, int(queue_priority), now),
                )
                if dkey is not None:
                    existing = conn.execute(
                        """
                        SELECT * FROM tasks
                        WHERE queue_name = ? AND dedupe_key = ? AND status NOT IN ('done', 'cancelled')
                        LIMIT 1
                        """,
                        (qname, dkey),
                    ).fetchone()
                    if existing is not None:
                        conn.execute("COMMIT")
                        return _row_to_task(existing), False
                    cooldown = float(dedupe_cooldown_seconds)
                    if cooldown > 0.0:
                        recent = conn.execute(
                            """
                            SELECT * FROM tasks
                            WHERE queue_name = ? AND dedupe_key = ?
                              AND status IN ('done', 'cancelled')
                              AND COALESCE(completed_at, updated_at) >= ?
                            ORDER BY COALESCE(completed_at, updated_at) DESC
                            LIMIT 1
                            """,
                            (qname, dkey, now - cooldown),
                        ).fetchone()
                        if recent is not None:
                            conn.execute("COMMIT")
                            return _row_to_task(recent), False

                conn.execute(
                    """
                    INSERT INTO tasks(
                        task_id, queue_name, dedupe_key, title, kind, payload_json,
                        status, priority, attempts, max_attempts, next_run_at,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        qname,
                        dkey,
                        str(title or tid),
                        str(kind or "tutorial").strip().lower(),
                        payload_json,
                        int(priority),
                        eff_max,
                        next_run,
                        now,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (tid,)).fetchone()
                conn.execute("COMMIT")
                return _row_to_task(row), True
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def reclaim_expired_leases(
        self,
        *,
        now: Optional[float] = None,
        backoff_base_seconds: float = 2.0,
        backoff_max_seconds: float = 300.0,
    ) -> int:
        """Return expired running leases to pending (or quarantined if attempts exhausted)."""
        ts = float(now if now is not None else time.time())
        reclaimed = 0
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                rows = conn.execute(
                    """
                    SELECT task_id, attempts, max_attempts FROM tasks
                    WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?
                    """,
                    (ts,),
                ).fetchall()
                for row in rows:
                    attempts = int(row["attempts"])
                    max_attempts = int(row["max_attempts"])
                    if attempts >= max_attempts:
                        conn.execute(
                            """
                            UPDATE tasks
                            SET status = 'quarantined', lease_owner = NULL, lease_expires_at = NULL,
                                updated_at = ?, last_error = 'lease expired and max_attempts exhausted',
                                error_class = 'lease_expired'
                            WHERE task_id = ?
                            """,
                            (ts, row["task_id"]),
                        )
                    else:
                        delay = min(backoff_max_seconds, backoff_base_seconds * (2 ** max(0, attempts - 1)))
                        conn.execute(
                            """
                            UPDATE tasks
                            SET status = 'pending', lease_owner = NULL, lease_expires_at = NULL,
                                next_run_at = ?, updated_at = ?,
                                last_error = 'reclaimed expired worker lease',
                                error_class = 'lease_expired'
                            WHERE task_id = ?
                            """,
                            (ts + delay, ts, row["task_id"]),
                        )
                    reclaimed += 1
                conn.execute("COMMIT")
                return reclaimed
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: float = 120.0,
        queue_names: Optional[Sequence[str]] = None,
        now: Optional[float] = None,
    ) -> Optional[QueueTask]:
        """Atomically claim one runnable task using fair round-robin across all eligible queues."""
        ts = float(now if now is not None else time.time())
        lease_until = ts + max(1.0, float(lease_seconds))
        filter_queues = [str(q).strip() for q in (queue_names or ()) if str(q).strip()]

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if filter_queues:
                    placeholders = ",".join("?" for _ in filter_queues)
                    q_sql = f"""
                        SELECT q.name
                        FROM queues q
                        WHERE q.paused = 0
                          AND q.name IN ({placeholders})
                          AND EXISTS (
                              SELECT 1 FROM tasks t
                              WHERE t.queue_name = q.name
                                AND t.status = 'pending'
                                AND t.next_run_at <= ?
                          )
                        ORDER BY q.schedule_seq ASC, q.last_scheduled_at ASC, q.priority ASC, q.name ASC
                        LIMIT 1
                    """
                    q_row = conn.execute(q_sql, (*filter_queues, ts)).fetchone()
                else:
                    q_row = conn.execute(
                        """
                        SELECT q.name
                        FROM queues q
                        WHERE q.paused = 0
                          AND EXISTS (
                              SELECT 1 FROM tasks t
                              WHERE t.queue_name = q.name
                                AND t.status = 'pending'
                                AND t.next_run_at <= ?
                          )
                        ORDER BY q.schedule_seq ASC, q.last_scheduled_at ASC, q.priority ASC, q.name ASC
                        LIMIT 1
                        """,
                        (ts,),
                    ).fetchone()

                if q_row is None:
                    conn.execute("COMMIT")
                    return None

                chosen_queue = str(q_row["name"])
                t_row = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE queue_name = ? AND status = 'pending' AND next_run_at <= ?
                    ORDER BY priority ASC, created_at ASC, task_id ASC
                    LIMIT 1
                    """,
                    (chosen_queue, ts),
                ).fetchone()
                if t_row is None:
                    conn.execute("COMMIT")
                    return None

                next_seq_row = conn.execute("SELECT COALESCE(MAX(schedule_seq), 0) + 1 AS next_seq FROM queues").fetchone()
                next_seq = int(next_seq_row["next_seq"]) if next_seq_row is not None else 1
                conn.execute(
                    "UPDATE queues SET schedule_seq = ?, last_scheduled_at = ? WHERE name = ?",
                    (next_seq, ts, chosen_queue),
                )
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'running',
                        attempts = attempts + 1,
                        lease_owner = ?,
                        lease_expires_at = ?,
                        updated_at = ?
                    WHERE task_id = ?
                    """,
                    (worker_id, lease_until, ts, t_row["task_id"]),
                )
                claimed = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (t_row["task_id"],)).fetchone()
                conn.execute("COMMIT")
                return _row_to_task(claimed)
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def heartbeat(self, task_id: str, worker_id: str, *, lease_seconds: float = 120.0) -> bool:
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET lease_expires_at = ?, updated_at = ?
                    WHERE task_id = ? AND status = 'running' AND lease_owner = ?
                    """,
                    (now + max(1.0, float(lease_seconds)), now, task_id, worker_id),
                )
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def complete_task(
        self,
        task_id: str,
        *,
        status: str,
        receipt: Optional[Mapping[str, Any]] = None,
        error: Optional[str] = None,
        error_class: Optional[str] = None,
        retry_delay_seconds: Optional[float] = None,
    ) -> QueueTask:
        if status not in TASK_STATUSES:
            raise ValueError(f"Unsupported task status: {status}")
        now = time.time()
        receipt_json = json.dumps(dict(receipt or {}), ensure_ascii=False)
        completed_at = now if status in {"done", "cancelled"} else None
        next_run = now + max(0.0, float(retry_delay_seconds or 0.0))

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        next_run_at = CASE WHEN ? = 'pending' THEN ? ELSE next_run_at END,
                        updated_at = ?,
                        completed_at = COALESCE(?, completed_at),
                        last_error = ?,
                        error_class = ?,
                        receipt_json = ?
                    WHERE task_id = ?
                    """,
                    (
                        status,
                        status,
                        next_run,
                        now,
                        completed_at,
                        error,
                        error_class,
                        receipt_json,
                        task_id,
                    ),
                )
                row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
                conn.execute("COMMIT")
                if row is None:
                    raise KeyError(f"Task not found: {task_id}")
                return _row_to_task(row)
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def requeue(
        self,
        *,
        task_id: Optional[str] = None,
        queue_name: Optional[str] = None,
        from_statuses: Sequence[str] = ("quarantined", "awaiting_human"),
        reset_attempts: bool = True,
    ) -> int:
        """Return quarantined or awaiting_human tasks back to pending."""
        statuses = [s for s in from_statuses if s in TASK_STATUSES]
        if not statuses:
            return 0
        now = time.time()
        placeholders = ",".join("?" for _ in statuses)
        clauses = [f"status IN ({placeholders})"]
        params: List[Any] = list(statuses)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if queue_name:
            clauses.append("queue_name = ?")
            params.append(queue_name)
        where_sql = " AND ".join(clauses)
        attempts_sql = "attempts = 0," if reset_attempts else ""

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    f"""
                    UPDATE tasks
                    SET status = 'pending',
                        {attempts_sql}
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        next_run_at = ?,
                        updated_at = ?,
                        last_error = NULL,
                        error_class = NULL
                    WHERE {where_sql}
                    """,
                    (now, now, *params),
                )
                conn.execute("COMMIT")
                return int(cur.rowcount)
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def prune_completed(
        self,
        *,
        older_than_seconds: float = 86400.0,
        max_keep: int = 10000,
        now: Optional[float] = None,
        checkpoint_wal: bool = True,
    ) -> Dict[str, int]:
        """Prune old done/cancelled tasks and checkpoint WAL so unbounded loops stay disk-bounded."""
        ts = float(now if now is not None else time.time())
        cutoff = ts - max(0.0, float(older_than_seconds))
        deleted = 0
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur_age = conn.execute(
                    """
                    DELETE FROM tasks
                    WHERE status IN ('done', 'cancelled')
                      AND completed_at IS NOT NULL
                      AND completed_at <= ?
                    """,
                    (cutoff,),
                )
                deleted += int(cur_age.rowcount)
                if max_keep >= 0:
                    cur_cap = conn.execute(
                        """
                        DELETE FROM tasks
                        WHERE task_id IN (
                            SELECT task_id FROM tasks
                            WHERE status IN ('done', 'cancelled')
                            ORDER BY COALESCE(completed_at, updated_at) DESC
                            LIMIT -1 OFFSET ?
                        )
                        """,
                        (int(max_keep),),
                    )
                    deleted += int(cur_cap.rowcount)
                conn.execute("COMMIT")
                if checkpoint_wal:
                    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        return {"deleted": deleted}

    def get_task(self, task_id: str) -> Optional[QueueTask]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
                return _row_to_task(row) if row is not None else None
            finally:
                conn.close()

    def list_tasks(
        self,
        *,
        queue_name: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[QueueTask]:
        clauses: List[str] = []
        params: List[Any] = []
        if queue_name:
            clauses.append("queue_name = ?")
            params.append(queue_name)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    f"SELECT * FROM tasks {where} ORDER BY priority ASC, created_at ASC LIMIT ?",
                    params,
                ).fetchall()
                return [_row_to_task(r) for r in rows]
            finally:
                conn.close()

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                q_rows = conn.execute(
                    "SELECT name, priority, paused, last_scheduled_at FROM queues ORDER BY name ASC"
                ).fetchall()
                c_rows = conn.execute(
                    "SELECT queue_name, status, COUNT(*) AS cnt FROM tasks GROUP BY queue_name, status"
                ).fetchall()
            finally:
                conn.close()

        totals: Dict[str, int] = {s: 0 for s in sorted(TASK_STATUSES)}
        per_queue: Dict[str, Dict[str, Any]] = {}
        for qr in q_rows:
            qname = str(qr["name"])
            per_queue[qname] = {
                "queue_name": qname,
                "priority": int(qr["priority"]),
                "paused": bool(qr["paused"]),
                "counts": {s: 0 for s in sorted(TASK_STATUSES)},
                "total": 0,
            }
        for cr in c_rows:
            qname = str(cr["queue_name"])
            st = str(cr["status"])
            cnt = int(cr["cnt"])
            if qname not in per_queue:
                per_queue[qname] = {
                    "queue_name": qname,
                    "priority": 50,
                    "paused": False,
                    "counts": {s: 0 for s in sorted(TASK_STATUSES)},
                    "total": 0,
                }
            per_queue[qname]["counts"][st] = per_queue[qname]["counts"].get(st, 0) + cnt
            per_queue[qname]["total"] += cnt
            totals[st] = totals.get(st, 0) + cnt

        return {
            "schema": SCHEMA_VERSION,
            "db_path": str(self.db_path),
            "queues_count": len(per_queue),
            "total_tasks": sum(totals.values()),
            "totals": totals,
            "queues": list(per_queue.values()),
        }


def _is_non_runnable_planfile_item(item: Mapping[str, Any], title: str) -> bool:
    """Return True when a Planfile item targets a human/external executor, queue, or closed/blocked state."""
    executor = str(item.get("executor") or "").strip().lower()
    if executor in NON_RUNNABLE_EXECUTORS:
        return True
    queue_label = str(item.get("queue") or "").strip().lower()
    if queue_label in NON_RUNNABLE_QUEUES:
        return True
    status = str(item.get("status") or "").strip().lower()
    if status in NON_RUNNABLE_ITEM_STATUSES:
        return True
    if title.lstrip().upper().startswith("[OPERATOR]"):
        return True
    labels_raw = item.get("labels")
    if isinstance(labels_raw, (list, tuple, set, frozenset)):
        labels = {str(lbl).strip().lower() for lbl in labels_raw if str(lbl).strip()}
    elif isinstance(labels_raw, str) and labels_raw.strip():
        labels = {part.strip().lower() for part in labels_raw.split(",") if part.strip()}
    else:
        labels = set()
    return bool(labels & NON_RUNNABLE_LABELS)


def ingest_planfile_payload(
    store: QueueStore,
    data: Any,
    *,
    default_queue: str = "planfile:default",
    max_attempts: int = 3,
    exclude_sprints: Sequence[str] = (),
    allowed_sprints: Sequence[str] = (),
    include_non_runnable: bool = False,
    dedupe_cooldown_seconds: float = DEFAULT_PLANFILE_DEDUPE_COOLDOWN_SECONDS,
) -> Dict[str, Any]:
    """Ingest Planfile executable-queue JSON (single project or fleet) into per-project queues."""
    enqueued = 0
    deduplicated = 0
    quarantined_inputs = 0
    skipped_non_runnable = 0
    excluded = {str(s).strip().lower() for s in exclude_sprints if str(s).strip()}
    allowed = {str(s).strip().lower() for s in allowed_sprints if str(s).strip()}
    queues_touched: set[str] = set()

    candidates: List[Dict[str, Any]] = []
    if isinstance(data, list):
        candidates = [c for c in data if isinstance(c, dict)]
    elif isinstance(data, dict):
        for key in ("candidates", "items", "tickets", "queue", "tasks"):
            val = data.get(key)
            if isinstance(val, list):
                candidates.extend(c for c in val if isinstance(c, dict))
        if isinstance(data.get("projects"), list):
            for proj in data["projects"]:
                if not isinstance(proj, dict):
                    continue
                proj_name = str(proj.get("project") or proj.get("repo") or proj.get("name") or "")
                for key in ("candidates", "items", "tickets", "tasks"):
                    pval = proj.get(key)
                    if isinstance(pval, list):
                        for item in pval:
                            if isinstance(item, dict):
                                copy = dict(item)
                                if proj_name and not copy.get("project"):
                                    copy["project"] = proj_name
                                candidates.append(copy)

    top_repo = str(data.get("repository") or data.get("project") or "").strip() if isinstance(data, dict) else ""
    for idx, item in enumerate(candidates):
        sprint_val = str(item.get("sprint") or "").strip().lower()
        if excluded and sprint_val in excluded:
            skipped_non_runnable += 1
            continue
        if allowed and sprint_val and sprint_val not in allowed:
            skipped_non_runnable += 1
            continue
        ticket_id = str(item.get("ticket_id") or item.get("id") or item.get("ticket") or "").strip()
        title = str(item.get("title") or item.get("name") or ticket_id or f"planfile-item-{idx + 1}").strip()
        if not include_non_runnable and _is_non_runnable_planfile_item(item, title):
            skipped_non_runnable += 1
            continue
        project = str(
            item.get("repository")
            or item.get("project")
            or item.get("repo")
            or item.get("target_repo")
            or top_repo
            or item.get("queue")
            or ""
        ).strip()
        qname = f"planfile:{project}" if project else default_queue
        if not ticket_id:
            # Even incomplete Planfile entries are preserved safely as quarantined diagnostics
            tsk, created = store.enqueue(
                qname,
                title=title,
                kind="planfile_ticket",
                payload={"raw_item": item, "malformed_reason": "missing ticket_id"},
                max_attempts=1,
            )
            if created:
                store.complete_task(
                    tsk.task_id,
                    status="quarantined",
                    error="Planfile item missing ticket_id",
                    error_class="schema_error",
                    receipt={"source": "planfile", "raw_item": item},
                )
                quarantined_inputs += 1
            continue

        prio_raw = item.get("priority", 50)
        if isinstance(prio_raw, str):
            prio_map = {
                "p0": 10, "critical": 10,
                "p1": 25, "high": 25,
                "p2": 50, "medium": 50, "normal": 50,
                "p3": 75, "low": 75,
            }
            prio = prio_map.get(prio_raw.strip().lower(), 50)
        else:
            try:
                prio = int(prio_raw)
            except Exception:
                prio = 50

        _, created = store.enqueue(
            qname,
            title=f"{ticket_id}: {title}",
            kind=str(item.get("cotutorial_kind") or "planfile_ticket"),
            payload={
                "ticket_id": ticket_id,
                "project": project,
                "tutorial": item.get("tutorial") or item.get("template_id"),
                "command": item.get("command"),
                "ticket": item,
            },
            priority=prio,
            max_attempts=max_attempts,
            dedupe_key=f"planfile:{ticket_id}",
            dedupe_cooldown_seconds=dedupe_cooldown_seconds,
        )
        queues_touched.add(qname)
        if created:
            enqueued += 1
        else:
            deduplicated += 1

    return {
        "schema": "cotutorial.planfile-ingest/v1",
        "seen": len(candidates),
        "enqueued": enqueued,
        "deduplicated": deduplicated,
        "quarantined_inputs": quarantined_inputs,
        "skipped_non_runnable": skipped_non_runnable,
        "queues_touched": sorted(queues_touched),
    }


def ingest_planfile_cli(
    store: QueueStore,
    *,
    project_dir: Optional[str] = None,
    fleet: bool = False,
    sprint: str = "active",
    timeout: float = 30.0,
    include_non_runnable: bool = False,
    dedupe_cooldown_seconds: float = DEFAULT_PLANFILE_DEDUPE_COOLDOWN_SECONDS,
) -> Dict[str, Any]:
    """Invoke `planfile executable-queue --format json` and ingest results into QueueStore."""
    exe = shutil.which("planfile")
    if not exe:
        return {"ok": False, "error": "planfile CLI not found in PATH", "enqueued": 0}
    cmd = [exe, "executable-queue", "--sprint", sprint, "--format", "json"]
    if fleet:
        cmd.append("--fleet")
    elif project_dir:
        cmd.extend(["--project", str(project_dir)])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "enqueued": 0}
    if proc.returncode != 0:
        return {
            "ok": False,
            "error": error_tail(proc.stderr or proc.stdout or f"exit {proc.returncode}"),
            "enqueued": 0,
        }
    try:
        data = json.loads(proc.stdout or "{}")
    except Exception as exc:
        return {"ok": False, "error": f"Invalid planfile JSON: {exc}", "enqueued": 0}
    default_q = f"planfile:{Path(project_dir).name}" if project_dir else "planfile:default"
    sprint_norm = str(sprint or "").strip().lower()
    exclude_sprints = ("backlog",) if sprint_norm in {"active", "current"} else ()
    allowed_sprints = ("current", "active") if sprint_norm in {"active", "current"} else ()
    res = ingest_planfile_payload(
        store,
        data,
        default_queue=default_q,
        exclude_sprints=exclude_sprints,
        allowed_sprints=allowed_sprints,
        include_non_runnable=include_non_runnable,
        dedupe_cooldown_seconds=dedupe_cooldown_seconds,
    )
    res["ok"] = True
    return res


def ingest_inbox_dir(store: QueueStore, inbox_dir: Path | str) -> Dict[str, Any]:
    """Ingest live `.json` and `.jsonl` task files dropped into `inbox_dir`.

    Leave empty files and files that change during the read for the next scan.
    For multi-write batches, close a temporary file with a different suffix
    (e.g. `.part`) and atomically rename it into the inbox when complete.

    Malformed JSON files or lines are moved/copied to `<inbox_dir>/quarantine/`
    and never abort ingestion of valid entries.
    """
    root = Path(inbox_dir).expanduser()
    if not root.exists():
        return {"files_processed": 0, "enqueued": 0, "deduplicated": 0, "malformed": 0}
    processed_dir = root / "processed"
    quarantine_dir = root / "quarantine"
    processed_dir.mkdir(parents=True, exist_ok=True)
    quarantine_dir.mkdir(parents=True, exist_ok=True)

    files_processed = 0
    enqueued = 0
    deduplicated = 0
    malformed = 0

    for entry in sorted(root.iterdir()):
        if entry.suffix.lower() not in {".json", ".jsonl"}:
            continue
        try:
            before = entry.stat()
            if not stat.S_ISREG(before.st_mode) or before.st_size == 0:
                continue
            raw_text = entry.read_text(encoding="utf-8", errors="replace")
            after = entry.stat()
        except (FileNotFoundError, IsADirectoryError):
            continue
        if (
            not raw_text
            or not os.path.samestat(before, after)
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
        ):
            continue
        files_processed += 1
        bad_lines: List[str] = []

        items: List[Dict[str, Any]] = []
        if entry.suffix.lower() == ".jsonl":
            for lineno, line in enumerate(raw_text.splitlines(), start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                    if not isinstance(obj, dict):
                        raise ValueError("JSONL entry must be a JSON object")
                    items.append(obj)
                except Exception as exc:
                    malformed += 1
                    bad_lines.append(json.dumps({"line": lineno, "error": str(exc), "raw": stripped}))
        else:
            try:
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    items.append(parsed)
                elif isinstance(parsed, list):
                    for idx, elem in enumerate(parsed):
                        if isinstance(elem, dict):
                            items.append(elem)
                        else:
                            malformed += 1
                            bad_lines.append(json.dumps({"index": idx, "error": "entry is not an object", "raw": repr(elem)}))
                else:
                    raise ValueError("JSON root must be an object or array")
            except Exception as exc:
                malformed += 1
                bad_lines.append(json.dumps({"error": str(exc), "raw": raw_text[:2000]}))

        for item in items:
            qname = str(item.get("queue") or item.get("queue_name") or "live:inbox").strip() or "live:inbox"
            title = str(item.get("title") or item.get("task_id") or entry.stem).strip()
            kind = str(item.get("kind") or "tutorial").strip().lower()
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {
                k: v for k, v in item.items() if k not in {"queue", "queue_name", "title", "kind", "priority", "max_attempts", "dedupe_key", "task_id"}
            }
            try:
                _, created = store.enqueue(
                    qname,
                    title=title,
                    kind=kind,
                    payload=payload,
                    priority=int(item.get("priority", 50)),
                    max_attempts=int(item.get("max_attempts", 3)),
                    dedupe_key=item.get("dedupe_key"),
                    task_id=item.get("task_id"),
                )
                if created:
                    enqueued += 1
                else:
                    deduplicated += 1
            except Exception as exc:
                malformed += 1
                bad_lines.append(json.dumps({"error": str(exc), "item": item}))

        stamp = int(time.time() * 1000)
        if bad_lines:
            qfile = quarantine_dir / f"{entry.stem}.{stamp}.errors.jsonl"
            qfile.write_text("\n".join(bad_lines) + "\n", encoding="utf-8")
        dest = processed_dir / f"{entry.stem}.{stamp}{entry.suffix}"
        entry.replace(dest)

    return {
        "files_processed": files_processed,
        "enqueued": enqueued,
        "deduplicated": deduplicated,
        "malformed": malformed,
    }


def default_task_executor(task: QueueTask) -> TaskExecutionResult:
    """Built-in resilient executor supporting tutorial, oql, planfile_ticket, shell, noop, and probe tasks."""
    kind = task.kind.strip().lower()
    payload = task.payload if isinstance(task.payload, dict) else {}

    if kind == "noop":
        return TaskExecutionResult(
            status="done",
            summary=f"Completed {kind} task {task.task_id}",
            receipt={"kind": kind, "task_id": task.task_id, "queue": task.queue_name},
        )

    if kind == "probe":
        # A probe only describes an observation. Nothing here checks it, so it must not end as done.
        message = "probe has no check to run; use a shell or tutorial task for the check"
        return TaskExecutionResult(
            status="awaiting_human",
            summary=f"Probe {task.task_id} was not checked",
            error=message,
            error_class="human_boundary",
            receipt={"kind": kind, "task_id": task.task_id, "queue": task.queue_name, "checked": False},
        )

    if kind == "shell":
        cmd = payload.get("command") or payload.get("cmd")
        if not isinstance(cmd, str) or not cmd.strip():
            raise SchemaTaskError("shell task requires non-empty string payload.command")
        timeout = float(payload.get("timeout", 30.0))
        cwd = payload.get("cwd")
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=max(0.5, timeout),
        )
        receipt = {
            "kind": "shell",
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "")[-2000:],
            "stderr": (proc.stderr or "")[-2000:],
        }
        if proc.returncode == 0:
            return TaskExecutionResult(status="done", summary=f"shell exited 0: {task.title}", receipt=receipt)
        err_msg = error_tail(proc.stderr or proc.stdout or f"exit code {proc.returncode}")
        err_cls = classify_error(err_msg)
        return TaskExecutionResult(
            status="quarantined" if err_cls == "schema_error" else "retry",
            summary=f"shell failed ({proc.returncode})",
            error=err_msg,
            error_class=err_cls,
            receipt=receipt,
        )

    if kind == "tutorial":
        target = payload.get("target") or payload.get("tutorial") or payload.get("template_id")
        if not target:
            raise SchemaTaskError("tutorial task requires payload.target or payload.template_id")
        from cotutorial.runner import run_tutorial

        tut, run = run_tutorial(
            str(target),
            allow_shell_probes=bool(payload.get("allow_shell_probes", False)),
            dry_run=bool(payload.get("dry_run", False)),
        )
        receipt = {
            "kind": "tutorial",
            "run_id": run.run_id,
            "tutorial_id": tut.id,
            "overall_status": run.overall_status,
            "step_results": run.step_results,
        }
        if run.overall_status in {"completed", "ready"}:
            return TaskExecutionResult(status="done", summary=f"tutorial {tut.id}: {run.overall_status}", receipt=receipt)
        if run.overall_status == "awaiting_human":
            return TaskExecutionResult(status="awaiting_human", summary=f"tutorial {tut.id} awaiting human", receipt=receipt)
        return TaskExecutionResult(
            status="retry",
            summary=f"tutorial {tut.id} ended with {run.overall_status}",
            error=f"tutorial status={run.overall_status}",
            error_class="execution_error",
            receipt=receipt,
        )

    if kind == "planfile_ticket":
        ticket_id = str(payload.get("ticket_id") or "").strip()
        if not ticket_id:
            raise SchemaTaskError("planfile_ticket task requires payload.ticket_id")
        if payload.get("tutorial"):
            return default_task_executor(
                QueueTask(
                    task_id=task.task_id,
                    queue_name=task.queue_name,
                    title=task.title,
                    kind="tutorial",
                    payload={"target": payload["tutorial"], "dry_run": bool(payload.get("dry_run", False))},
                )
            )
        if payload.get("command"):
            return default_task_executor(
                QueueTask(
                    task_id=task.task_id,
                    queue_name=task.queue_name,
                    title=task.title,
                    kind="shell",
                    payload={"command": payload["command"], "cwd": payload.get("cwd")},
                )
            )
        # No bound machine tutorial or command -> park cleanly for human/operator routing without blocking other queues
        return TaskExecutionResult(
            status="awaiting_human",
            summary=f"Planfile ticket {ticket_id} requires tutorial or command binding",
            receipt={"kind": "planfile_ticket", "ticket_id": ticket_id, "project": payload.get("project")},
        )

    raise SchemaTaskError(f"Unknown task kind: {kind}")


def _planfile_fingerprint(project_dir: str) -> Optional[Tuple[int, int]]:
    """Cheap O(entries) mtime/count fingerprint of `<project>/.planfile` to avoid idle subprocess spawns."""
    pf_dir = Path(project_dir).expanduser() / ".planfile"
    if not pf_dir.is_dir():
        return None
    max_mtime_ns = 0
    count = 0
    for target in (pf_dir, pf_dir / "sprints", pf_dir / "events"):
        if not target.is_dir():
            continue
        try:
            st = target.stat()
            if st.st_mtime_ns > max_mtime_ns:
                max_mtime_ns = st.st_mtime_ns
            with os.scandir(target) as it:
                for entry in it:
                    count += 1
                    try:
                        est = entry.stat(follow_symlinks=False)
                        if est.st_mtime_ns > max_mtime_ns:
                            max_mtime_ns = est.st_mtime_ns
                    except OSError:
                        pass
        except OSError:
            continue
    return (max_mtime_ns, count)


class ContinuousQueueRunner:
    """Fault-isolated, constant-memory continuous multi-queue runner."""

    def __init__(
        self,
        store: QueueStore,
        *,
        executor: Optional[Callable[[QueueTask], TaskExecutionResult]] = None,
        worker_id: Optional[str] = None,
        lease_seconds: float = 120.0,
        backoff_base_seconds: float = 2.0,
        backoff_max_seconds: float = 300.0,
        uribus_log: Optional[Path | str] = None,
        inbox_dir: Optional[Path | str] = None,
        planfile_projects: Sequence[str] = (),
        planfile_fleet: bool = False,
        planfile_sprint: str = "active",
        intake_interval_seconds: float = 15.0,
        planfile_force_refresh_seconds: float = 600.0,
        prune_interval_seconds: float = 0.0,
        prune_older_than_seconds: float = 86400.0,
        prune_max_keep: int = 10000,
        queue_names: Optional[Sequence[str]] = None,
        recent_limit: int = 100,
    ) -> None:
        self.store = store
        self.executor = executor or default_task_executor
        self.worker_id = worker_id or f"worker-{os.getpid()}-{secrets.token_hex(4)}"
        self.lease_seconds = max(1.0, float(lease_seconds))
        self.backoff_base_seconds = max(0.01, float(backoff_base_seconds))
        self.backoff_max_seconds = max(self.backoff_base_seconds, float(backoff_max_seconds))
        self.uribus_log = Path(uribus_log).expanduser() if uribus_log else None
        self.inbox_dir = Path(inbox_dir).expanduser() if inbox_dir else None
        self.planfile_projects = [str(p) for p in planfile_projects if str(p).strip()]
        self.planfile_fleet = bool(planfile_fleet)
        self.planfile_sprint = str(planfile_sprint or "active").strip() or "active"
        self.intake_interval_seconds = max(0.1, float(intake_interval_seconds))
        self.planfile_force_refresh_seconds = max(1.0, float(planfile_force_refresh_seconds))
        self.prune_interval_seconds = max(0.0, float(prune_interval_seconds))
        self.prune_older_than_seconds = max(0.0, float(prune_older_than_seconds))
        self.prune_max_keep = int(prune_max_keep)
        self.queue_names = list(queue_names) if queue_names else None
        self._last_intake_at = 0.0
        self._last_prune_at = 0.0
        self._planfile_fingerprints: Dict[str, Tuple[Optional[Tuple[int, int]], float]] = {}
        self._recent_outcomes: deque[Dict[str, Any]] = deque(maxlen=max(1, int(recent_limit)))
        self.counters: Dict[str, int] = {
            "cycles": 0,
            "claimed": 0,
            "done": 0,
            "retried": 0,
            "awaiting_human": 0,
            "cancelled": 0,
            "quarantined": 0,
            "reclaimed": 0,
            "intake_enqueued": 0,
            "intake_skipped_unchanged": 0,
            "pruned": 0,
        }

    def _emit_uribus(self, task: QueueTask, *, status: str, summary: str, metadata: Optional[Mapping[str, Any]] = None) -> None:
        if not self.uribus_log:
            return
        try:
            rec = build_uribus_record(
                kind="log",
                uri=f"proc://cotutorial/queue/{_clean_seg(task.queue_name)}/{_clean_seg(task.task_id)}",
                status=status,
                summary=summary,
                run_id=self.worker_id,
                metadata=dict(metadata or {}),
            )
            _append_jsonl(self.uribus_log, [rec], append=True)
        except Exception:
            # Telemetry must never crash task execution
            pass

    def run_intake(self, *, force: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not force and (now - self._last_intake_at) < self.intake_interval_seconds:
            return {"skipped": True, "enqueued": 0}
        self._last_intake_at = now
        total_enqueued = 0
        details: Dict[str, Any] = {}
        if self.inbox_dir is not None:
            try:
                res = ingest_inbox_dir(self.store, self.inbox_dir)
                total_enqueued += int(res.get("enqueued", 0))
                details["inbox"] = res
            except Exception as exc:
                details["inbox_error"] = f"{type(exc).__name__}: {exc}"
        if self.planfile_fleet:
            res = ingest_planfile_cli(self.store, fleet=True, sprint=self.planfile_sprint)
            total_enqueued += int(res.get("enqueued", 0))
            details["planfile_fleet"] = res
        elif self.planfile_projects:
            proj_results = []
            for proj in self.planfile_projects:
                fp = _planfile_fingerprint(proj)
                prev = self._planfile_fingerprints.get(proj)
                if (
                    not force
                    and prev is not None
                    and fp is not None
                    and prev[0] == fp
                    and (now - prev[1]) < self.planfile_force_refresh_seconds
                ):
                    self.counters["intake_skipped_unchanged"] += 1
                    proj_results.append({"project": proj, "ok": True, "skipped": True, "enqueued": 0})
                    continue
                res = ingest_planfile_cli(self.store, project_dir=proj, sprint=self.planfile_sprint)
                if res.get("ok"):
                    self._planfile_fingerprints[proj] = (fp, now)
                total_enqueued += int(res.get("enqueued", 0))
                proj_results.append({"project": proj, **res})
            details["planfile_projects"] = proj_results
        self.counters["intake_enqueued"] += total_enqueued
        return {"skipped": False, "enqueued": total_enqueued, "details": details}

    def maybe_prune(self) -> int:
        if self.prune_interval_seconds <= 0.0:
            return 0
        now = time.monotonic()
        if (now - self._last_prune_at) < self.prune_interval_seconds:
            return 0
        self._last_prune_at = now
        res = self.store.prune_completed(
            older_than_seconds=self.prune_older_than_seconds,
            max_keep=self.prune_max_keep,
        )
        deleted = int(res.get("deleted", 0))
        self.counters["pruned"] += deleted
        return deleted

    def step_once(self) -> Optional[Dict[str, Any]]:
        """Reclaim expired leases, run due intake/pruning, claim one task fairly, and execute it safely."""
        self.counters["cycles"] += 1
        reclaimed = self.store.reclaim_expired_leases(
            backoff_base_seconds=self.backoff_base_seconds,
            backoff_max_seconds=self.backoff_max_seconds,
        )
        self.counters["reclaimed"] += reclaimed
        self.run_intake(force=False)
        self.maybe_prune()

        task = self.store.claim_next(
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
            queue_names=self.queue_names,
        )
        if task is None:
            return None

        self.counters["claimed"] += 1
        hb_stop = threading.Event()
        hb_interval = max(0.2, min(30.0, self.lease_seconds / 3.0))

        def _heartbeat_loop() -> None:
            while not hb_stop.wait(hb_interval):
                try:
                    self.store.heartbeat(task.task_id, self.worker_id, lease_seconds=self.lease_seconds)
                except Exception:
                    pass

        hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
        hb_thread.start()
        try:
            result = self.executor(task)
            if not isinstance(result, TaskExecutionResult):
                raise SchemaTaskError(f"Executor returned invalid result type: {type(result).__name__}")
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                self.store.complete_task(
                    task.task_id,
                    status="pending",
                    error="worker interrupted",
                    error_class="interrupted",
                    retry_delay_seconds=0.0,
                )
                raise
            err_cls = classify_error(exc)
            result = TaskExecutionResult(
                status="quarantined" if err_cls == "schema_error" else "retry",
                summary=f"{type(exc).__name__}: {exc}",
                error=f"{type(exc).__name__}: {exc}",
                error_class=err_cls,
                receipt={"exception": type(exc).__name__, "message": str(exc)},
            )
        finally:
            hb_stop.set()
            hb_thread.join(timeout=1.0)

        if result.status == "done":
            updated = self.store.complete_task(task.task_id, status="done", receipt=result.receipt)
            self.counters["done"] += 1
            outcome_status = "done"
        elif result.status == "awaiting_human":
            updated = self.store.complete_task(
                task.task_id,
                status="awaiting_human",
                receipt=result.receipt,
                error=result.error,
                error_class=result.error_class or "human_boundary",
            )
            self.counters["awaiting_human"] += 1
            outcome_status = "awaiting_human"
        elif result.status == "cancelled":
            updated = self.store.complete_task(
                task.task_id,
                status="cancelled",
                receipt=result.receipt,
                error=result.error,
                error_class=result.error_class or "cancelled",
            )
            self.counters["cancelled"] += 1
            outcome_status = "cancelled"
        elif result.status == "retry" and task.attempts < task.max_attempts:
            delay = min(
                self.backoff_max_seconds,
                self.backoff_base_seconds * (2 ** max(0, task.attempts - 1)),
            )
            updated = self.store.complete_task(
                task.task_id,
                status="pending",
                receipt=result.receipt,
                error=result.error or result.summary,
                error_class=result.error_class or "transient_comm_error",
                retry_delay_seconds=delay,
            )
            self.counters["retried"] += 1
            outcome_status = "retried"
        else:
            updated = self.store.complete_task(
                task.task_id,
                status="quarantined",
                receipt=result.receipt,
                error=result.error or result.summary or "max attempts exhausted",
                error_class=result.error_class or "exhausted",
            )
            self.counters["quarantined"] += 1
            outcome_status = "quarantined"

        outcome = {
            "task_id": updated.task_id,
            "queue_name": updated.queue_name,
            "outcome": outcome_status,
            "status": updated.status,
            "attempts": updated.attempts,
            "max_attempts": updated.max_attempts,
            "error_class": updated.error_class,
            "summary": result.summary,
        }
        self._recent_outcomes.append(outcome)
        self._emit_uribus(
            updated,
            status="succeeded" if outcome_status == "done" else outcome_status,
            summary=result.summary or f"{updated.queue_name}/{updated.task_id} -> {outcome_status}",
            metadata=outcome,
        )
        return outcome

    def drain(self, *, max_tasks: int = 0) -> Dict[str, Any]:
        """Process currently runnable tasks until none are immediately due (or `max_tasks` reached)."""
        self.run_intake(force=True)
        processed = 0
        while True:
            if max_tasks > 0 and processed >= max_tasks:
                break
            outcome = self.step_once()
            if outcome is None:
                break
            processed += 1
        return {
            "schema": "cotutorial.queue-drain/v1",
            "worker_id": self.worker_id,
            "processed": processed,
            "counters": dict(self.counters),
            "recent_outcomes": list(self._recent_outcomes),
            "summary": self.store.summary(),
        }

    def run_continuous(
        self,
        *,
        poll_interval_seconds: float = 1.0,
        max_cycles: int = 0,
        stop_event: Optional[threading.Event] = None,
        on_outcome: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """Run continuously until `stop_event` is set or `max_cycles` (>0) is reached.

        With `max_cycles=0` (default), runs unboundedly with O(1) memory.
        """
        cycles = 0
        poll = max(0.01, float(poll_interval_seconds))
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            if max_cycles > 0 and cycles >= max_cycles:
                break
            cycles += 1
            outcome = self.step_once()
            if outcome is not None:
                if on_outcome is not None:
                    try:
                        on_outcome(outcome)
                    except Exception:
                        pass
                # Immediately continue draining while work is available
                continue
            if stop_event is not None:
                if stop_event.wait(poll):
                    break
            else:
                time.sleep(poll)

        return {
            "schema": "cotutorial.queue-continuous/v1",
            "worker_id": self.worker_id,
            "cycles": cycles,
            "counters": dict(self.counters),
            "recent_outcomes": list(self._recent_outcomes),
            "summary": self.store.summary(),
        }


def build_queue_control_tutorial(
    *,
    db_path: Optional[Path | str] = None,
    inbox_dir: Optional[Path | str] = None,
    planfile_fleet: bool = True,
) -> Tutorial:
    """Build a simple Co-Tutorial schema governing unbounded multi-queue operations."""
    db_str = str(Path(db_path).expanduser()) if db_path else str(default_queue_db_path())
    inbox_flag = f" --inbox-dir {inbox_dir}" if inbox_dir else ""
    pf_flag = " --planfile-fleet" if planfile_fleet else ""

    return Tutorial(
        id="cotutorial-unbounded-multi-queue-control",
        title="Continuous Unbounded Multi-Queue Control (Planfile + Live Tasks)",
        summary=(
            "Fault-isolated continuous execution of unbounded named ticket and live task queues "
            "with fair round-robin scheduling, quarantine isolation, and explicit human boundaries."
        ),
        steps=[
            TutorialStep(
                id="step-1-recover-and-probe",
                title="Reclaim expired leases and inspect multi-queue health",
                actor="machine",
                kind="read",
                description="Reclaim stale worker leases and inspect per-queue pending, running, awaiting_human, and quarantined counts.",
                actions=[
                    {
                        "uri": "proc://cotutorial/queue/recover",
                        "cmd": f"python3 -m cotutorial.queue_cli --db {db_str} recover && python3 -m cotutorial.queue_cli --db {db_str} status --json",
                    }
                ],
            ),
            TutorialStep(
                id="step-2-ingest-planfile-and-inbox",
                title="Ingest Planfile tickets and live inbox tasks with conflict isolation",
                actor="machine",
                kind="write",
                description="Synchronize pending Planfile tickets and live drop-in tasks idempotently without stalling on malformed items.",
                depends_on=["step-1-recover-and-probe"],
                actions=[
                    {
                        "uri": "proc://cotutorial/queue/ingest",
                        "cmd": f"python3 -m cotutorial.queue_cli --db {db_str} ingest-planfile{' --fleet' if planfile_fleet else ''}",
                    }
                ],
            ),
            TutorialStep(
                id="step-3-run-continuous-fair-loop",
                title="Run continuous fair round-robin multi-queue worker",
                actor="machine",
                kind="write",
                description="Drain unbounded queues fairly with exponential backoff retries, schema-error quarantine, and O(1) memory.",
                depends_on=["step-2-ingest-planfile-and-inbox"],
                actions=[
                    {
                        "uri": "proc://cotutorial/queue/run",
                        "cmd": f"python3 -m cotutorial.queue_cli --db {db_str} run --interval 1.0{inbox_flag}{pf_flag}",
                    }
                ],
            ),
            TutorialStep(
                id="step-4-human-review-quarantine",
                title="Review parked human-boundary and quarantined tasks",
                actor="human",
                kind="human",
                description="Inspect awaiting_human or quarantined items without blocking autonomous machine queues; requeue once resolved.",
                depends_on=["step-3-run-continuous-fair-loop"],
                actions=[
                    {
                        "uri": "proc://cotutorial/queue/requeue",
                        "cmd": f"python3 -m cotutorial.queue_cli --db {db_str} list --status quarantined",
                    }
                ],
            ),
        ],
    )
