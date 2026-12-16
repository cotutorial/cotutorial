"""Optional per-dispatch UriBus intervals for semcod/bottlenecks."""
from __future__ import annotations

import json
import logging
import os
import stat
import time
from typing import Any, Callable

from cotutorial.uribus_compat import build_cotutorial_record, format_us, now_us

# Keep all user-supplied values, including custom URI schemes, out of the log.
_ADAPTERS = frozenset({
    "routing", "curllm", "cdp", "kvm", "shell", "probe", "mutation", "vm", "browser",
    "tui", "gui", "vui", "secret", "human", "proc", "subactor", "org",
})


def interval_record(adapter: str, start_us: int, end_us: int, status: str) -> dict[str, Any]:
    """The pinned v2 builder emits instants. Keep its DSL and interval in sync."""
    name = adapter if adapter in _ADAPTERS else "other"
    outcome = "unknown"
    if status in ("passed", "completed", "succeeded"):
        outcome = "succeeded"
    elif status == "failed":
        outcome = "failed"
    record = build_cotutorial_record(
        kind="log", uri=f"proc://cotutorial/executor/{name}", at_us=end_us,
        status=outcome,
    )
    start, end = format_us(start_us), format_us(end_us)
    record["urt"].update(kind="interval", start=start, end=end,
                         urt_uri=f"urt:v1:interval:{start}/{end}")
    record["dsl"] = record["dsl"].replace(f"at={end}", f"at={end}, range={start}/{end}", 1)
    return record


def _append(path: str, record: dict[str, Any]) -> None:
    data = (json.dumps(record, separators=(",", ":")) + "\n").encode()
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.write(fd, data) != len(data):
            raise OSError("incomplete performance record")
    finally:
        os.close(fd)


def measured(adapter: str, fn: Callable, /, *args: Any, **kwargs: Any) -> Any:
    """Observe one real call without retrying it or exposing its arguments."""
    path = os.environ.get("COTUTORIAL_PERFORMANCE_LOG")
    if not path or kwargs.get("dry_run"):
        return fn(*args, **kwargs)
    start, tick = now_us(), time.perf_counter_ns()
    status = "failed"
    try:
        result = fn(*args, **kwargs)
        if isinstance(result, dict):
            status = result.get("status", "passed" if result.get("ok") is True else "unknown")
        return result
    finally:
        if status not in ("awaiting_human", "skipped", "blocked", "dry_run", "planned"):
            try:
                end = start + (time.perf_counter_ns() - tick) // 1000
                _append(path, interval_record(adapter, start, end, status))
            except Exception:
                logging.getLogger(__name__).warning("Could not write Cotutorial performance interval")
