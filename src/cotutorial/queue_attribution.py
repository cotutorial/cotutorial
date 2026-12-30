"""Compare CoTutorial queue logs with a queue list snapshot, entirely offline.

Run with python -m cotutorial.queue_attribution --tasks tasks.json --log run.jsonl.
A match only describes this local snapshot. It never authenticates a producer
or changes a URI Bus record, a queue item or the state of a Planfile ticket.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from cotutorial.uribus_compat import (
    LEGACY_RECORD_SCHEMA,
    clean_segment,
    parse_uri_parts,
)

# Limit the report to generated queue identities and canonical issue numbers.
# Free text and command payloads must stay out of any diagnostic output.
_EVENT = re.compile(r"evt-[a-f0-9]{16}")
_TASK = re.compile(r"tsk_[a-f0-9]{16}")
_WORKER = re.compile(r"worker-[1-9][0-9]{0,9}-[a-f0-9]{8}")
_TICKET = re.compile(r"ticket-[0-9]{3,}|(?!(?:PR|RUN)-)[A-Z]{2,10}-[0-9]{2,}")
_OUTCOMES = {
    "done": "succeeded",
    "awaiting_human": "awaiting_human",
    "cancelled": "cancelled",
    "quarantined": "quarantined",
}


def _id(value: Any, pattern: re.Pattern[str]) -> str | None:
    if isinstance(value, str) and len(value) <= 64 and pattern.fullmatch(value):
        return value
    return None


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _attempt_key(event: Any) -> tuple[str, int] | None:
    meta = _object(_object(event).get("metadata"))
    tid = _id(meta.get("task_id"), _TASK)
    number = meta.get("attempts")
    if tid and type(number) is int and number > 0:
        return tid, number
    return None


def _compare(event: dict, task: dict) -> tuple[str, str | None]:
    meta = event["metadata"]
    worker = _id(event.get("run_id"), _WORKER)
    if (
        not worker
        or event.get("stage") != "completed"
        or event.get("log_type") != "lifecycle"
    ):
        return "invalid", None
    if event.get("call_path") != f"/{worker}/completed":
        return "conflict", None
    queue = meta.get("queue_name")
    if not isinstance(queue, str) or not queue.strip() or len(queue) > 256:
        return "invalid", None
    if queue != task.get("queue_name"):
        return "conflict", None
    expected = f"proc://cotutorial/queue/{clean_segment(queue)}/{task['task_id']}"
    if event.get("uri") != parse_uri_parts(expected):
        return "conflict", None
    attempt = meta.get("attempts")
    if type(attempt) is not int or attempt < 1 or type(task.get("attempts")) is not int:
        return "invalid", None
    if task["attempts"] != attempt:
        return "different_attempt", None

    state = task.get("status")
    if not isinstance(state, str) or state not in _OUTCOMES:
        return "unresolved", None
    if (
        meta.get("status") != state
        or meta.get("outcome") != state
        or event.get("status") != _OUTCOMES[state]
    ):
        return "conflict", None

    payload = _object(task.get("payload"))
    ticket = _id(payload.get("ticket_id"), _TICKET)
    if task.get("kind") != "planfile_ticket" or not ticket:
        return "unresolved", None
    # An explicit contradictory observation vetoes a match. Missing fields
    # never supply an alternative ID, even when the summary contains one.
    for obj in (
        event,
        meta,
        _object(event.get("canonical")),
        task,
        payload,
        _object(task.get("receipt")),
    ):
        for flag in (
            "execution_allowed",
            "grants_execution_authority",
            "acceptance_granted",
            "execution_authority",
        ):
            if flag in obj and obj[flag] is not False:
                return "conflict", None
        for key in ("ticket_id", "ticket", "ticket_ref", "assigned_ticket_id"):
            if key in obj and obj[key] != ticket:
                return "conflict", None
    return "matched", ticket


def compare_queue_logs(tasks: list, events: list) -> dict[str, Any]:
    """Report one observation per log row without guessing or minting receipts."""
    if not isinstance(tasks, list) or not isinstance(events, list):
        raise TypeError("Expected a queue list and log records")

    index: dict[str, dict] = {}
    duplicates = set()
    invalid_tasks = 0
    for raw in tasks:
        task = _object(raw)
        key = _id(task.get("task_id"), _TASK)
        if not key:
            invalid_tasks += 1
        elif key in index:
            duplicates.add(key)
        else:
            index[key] = task

    event_ids = Counter(_id(_object(item).get("event_id"), _EVENT) for item in events)
    # A queue attempt emits one terminal result. Even different event IDs
    # cannot decide which of two claims on the same attempt is original.
    attempts = Counter(_attempt_key(item) for item in events)
    results = []
    matched_tasks = set()
    for raw in events:
        event = _object(raw)
        meta = _object(event.get("metadata"))
        eid = _id(event.get("event_id"), _EVENT)
        tid = _id(meta.get("task_id"), _TASK)
        ticket = None
        attempt = _attempt_key(event)
        if (
            not eid
            or not tid
            or not attempt
            or event.get("schema") != LEGACY_RECORD_SCHEMA
            or event.get("source") != "cotutorial"
            or event.get("kind") != "log"
        ):
            result = "invalid"
        elif event_ids[eid] != 1 or tid in duplicates or attempts[attempt] != 1:
            result = "ambiguous"
        elif tid not in index:
            result = "unresolved"
        else:
            result, ticket = _compare(event, index[tid])
            if ticket:
                matched_tasks.add(tid)
        results.append(
            {
                "event_id": eid,
                "task_id": tid,
                "result": result,
                "observed_ticket": ticket,
            }
        )

    counts = Counter(row["result"] for row in results)
    complete = bool(events) and counts["matched"] == len(events) == len(
        matched_tasks
    ) == len(tasks)
    return {
        "schema": "cotutorial.queue-attribution/v1",
        "advisory_only": True,
        "execution_allowed": False,
        "grants_execution_authority": False,
        "acceptance_granted": False,
        "auto_import": False,
        "complete_local_coverage": complete,
        "task_count": len(tasks),
        "invalid_tasks": invalid_tasks,
        "duplicate_task_ids": len(duplicates),
        "unmatched_tasks": len(tasks) - len(matched_tasks),
        "event_count": len(events),
        "counts": dict(counts),
        "observations": results,
    }


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate JSON key")
    return obj


def _invalid_constant(_: str) -> None:
    raise ValueError("Invalid JSON number")


def _parse(text: str) -> Any:
    return json.loads(
        text, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks", type=Path, required=True, help="Queue list JSON array"
    )
    parser.add_argument(
        "--log",
        type=Path,
        action="append",
        required=True,
        help="Queue log JSONL, repeatable",
    )
    args = parser.parse_args(argv)
    try:
        tasks = _parse(args.tasks.read_text(encoding="utf-8"))
        events = []
        for path in args.log:
            with path.open(encoding="utf-8") as stream:
                events.extend(_parse(line) for line in stream if line.strip())
        report = compare_queue_logs(tasks, events)
    except (OSError, ValueError, TypeError, RecursionError):
        parser.exit(
            2, "Cannot read queue evidence. Check the JSON array and JSONL files.\n"
        )
    print(json.dumps(report, sort_keys=True))
    return 0 if report["complete_local_coverage"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
