"""Offline inspection of explicit files. No default run directory or remote adapters."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from .repo_registry import load_repo_registry, registry_freshness
from .run_receipt import RECEIPT_SCHEMA, receipt_digest

ENVELOPES = {"uritime.uribus.record/v1", "uritime.urtlog.record/v2"}
OUTCOMES = {"passed", "completed", "failed", "skipped", "blocked", "awaiting_human", "pending", "planned"}
OVERALL = {"completed", "failed", "blocked", "awaiting_human", "pending", "ready", "planned"}
IDENTITY = ("runId", "tutorialId", "planSha256")
PRIORITY = ("ERROR", "DUPLICATE", "MISMATCH", "UNKNOWN", "WARNING")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _outcome(value: Any) -> str | None:
    return value if isinstance(value, str) and value in OUTCOMES else None


def _overall(value: Any) -> str | None:
    return value if isinstance(value, str) and value in OVERALL else None


def _steps(doc: dict) -> dict[str, dict]:
    rows = doc.get("steps")
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing steps")
    index = {}
    for row in rows:
        if (not isinstance(row, dict) or not _text(row.get("id")) or row["id"] in index
                or not _outcome(row.get("outcome"))):
            raise ValueError("invalid or duplicate step")
        index[row["id"]] = row
    return index


def _receipt(expected, receipt, issues):
    """Compare the final recorded outcome, independently of event coverage."""
    if not receipt:
        issues["UNKNOWN"].add("missing_receipt")
        return {}, None, "UNKNOWN"
    if not isinstance(receipt, dict) or receipt.get("schema") != RECEIPT_SCHEMA:
        issues["UNKNOWN"].add("invalid_receipt")
        return {}, None, "UNKNOWN"
    if not _text(receipt.get("digest")):
        issues["UNKNOWN"].add("missing_digest")
        return {}, None, "UNKNOWN"
    if receipt["digest"] != receipt_digest(receipt):
        issues["MISMATCH"].add("receipt_digest")
        return {}, None, "MISMATCH"
    for field in IDENTITY:
        if not _text(receipt.get(field)):
            issues["UNKNOWN"].add("incomplete_binding")
        elif receipt[field] != expected[field]:
            issues["MISMATCH"].add("wrong_" + field)
    try:
        by_id = _steps(receipt)
        if any(not _text(s.get(k)) for s in by_id.values() for k in ("actor", "kind")):
            raise ValueError("incomplete receipt step")
    except ValueError:
        issues["UNKNOWN"].add("invalid_receipt_steps")
        by_id = {}
    overall = _overall(receipt.get("overallStatus"))
    if overall is None:
        issues["UNKNOWN"].add("missing_overall")
    elif overall != expected["overallStatus"]:
        issues["MISMATCH"].add("overall_status")
    return by_id, overall, "MATCH"


def _load_json(text: str) -> Any:
    """Decode JSON numbers with exact Decimal precision for floats/exponents."""
    return json.loads(text, parse_float=Decimal)


def _comparison_value(value: Any) -> Any:
    """JSON Schema Core 4.2.2 equality on decoded results, never on signed bytes."""
    if isinstance(value, dict):
        return {key: _comparison_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_comparison_value(item) for item in value]
    if type(value) is Decimal:
        if not value.is_finite():
            raise ValueError("non-finite JSON number")
        return ("number", value)
    if type(value) is int:
        return ("number", Decimal(value))
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("non-finite JSON number")
        return ("number", Decimal(str(value)))
    # In Python bool is an int subclass and True == 1. JSON has distinct types.
    if value is None or type(value) in (str, bool):
        return (type(value), value)
    raise ValueError("invalid JSON value")


def compare_run_evidence(expected: dict, records: Iterable[dict], receipt: dict | None = None) -> dict:
    """Compare a single run. Only fixed reason codes, counters and known states leave this function."""
    if (not isinstance(expected, dict) or not all(_text(expected.get(k)) for k in IDENTITY)
            or not re.fullmatch(r"[a-fA-F0-9]{64}", expected["planSha256"])
            or not _overall(expected.get("overallStatus"))):
        raise ValueError("invalid expected run")
    wanted = _steps(expected)
    issues = defaultdict(set)
    final, overall, integrity = _receipt(expected, receipt, issues)
    if final.keys() - wanted.keys():
        issues["MISMATCH"].add("unexpected_receipt_step")
    logs, results = defaultdict(list), defaultdict(list)
    ids = set()
    counts = Counter()
    for row in records:
        if not isinstance(row, dict) or not _text(row.get("schema")) or row["schema"] not in ENVELOPES:
            issues["UNKNOWN"].add("unsupported_record")
            continue
        if row.get("run_id") != expected["runId"]:
            continue  # templates and other runs are not evidence for this run
        counts["events"] += 1
        event_id = row.get("event_id")
        duplicate = _text(event_id) and event_id in ids
        if _text(event_id):
            ids.add(event_id)
        else:
            issues["UNKNOWN"].add("missing_event_id")
        if duplicate:
            issues["DUPLICATE"].add("event_id")
        meta = row.get("metadata", {})
        if not isinstance(meta, dict):
            issues["UNKNOWN"].add("invalid_metadata")
            meta = {}
        if "plan_hash" in meta and meta["plan_hash"] != expected["planSha256"]:
            issues["MISMATCH"].add("event_plan")
        if "tutorial_id" in meta and meta["tutorial_id"] != expected["tutorialId"]:
            issues["MISMATCH"].add("event_tutorial")
        levels = {str(x).upper() for x in (
            row.get("status"), row.get("level"), row.get("log_type"),
            meta.get("level"), row.get("severity"), meta.get("severity")
        )}
        for level in ("WARNING", "ERROR"):
            if level in levels:
                counts[level] += 1
                issues[level].add("event_" + level.lower())
        if duplicate or not _text(event_id):
            continue
        kind, step = row.get("kind"), meta.get("step_id")
        if kind not in ("log", "sensor"):
            continue
        if not _text(step):
            if "step_status" in meta or "result" in meta:
                issues["UNKNOWN"].add("missing_step_id")
            continue
        if step not in wanted:
            issues["MISMATCH"].add("unexpected_step")
            continue
        if kind == "log" and "step_status" in meta:
            status = _outcome(meta["step_status"])
            if not status or not _text(row.get("status")):
                issues["UNKNOWN"].add("incomplete_log")
            elif status in ("passed", "completed", "failed"):
                if row["status"] not in ("failed", "succeeded", "deployed"):
                    issues["UNKNOWN"].add("incomplete_log")
                elif (row["status"] == "failed") != (status == "failed"):
                    issues["MISMATCH"].add("contradictory_status")
            if status in ("planned", "pending") and wanted[step]["outcome"] not in ("planned", "pending"):
                continue
            logs[step].append(status)
        if kind == "sensor" and "result" in wanted[step]:
            if not _text(row.get("status")):
                issues["UNKNOWN"].add("incomplete_sensor")
            if row.get("status") == "failed" and wanted[step]["outcome"] in ("passed", "completed"):
                issues["MISMATCH"].add("sensor_status")
            results[step].append(meta.get("result"))

    steps = []
    for index, (step, spec) in enumerate(wanted.items()):
        observed = logs[step][0] if len(logs[step]) == 1 else None
        recorded = final.get(step, {}).get("outcome")
        if len(logs[step]) > 1:
            issues["DUPLICATE"].add("multiple_step_outcomes")
        elif observed is None:
            issues["UNKNOWN"].add("missing_step_outcome")
        elif observed != spec["outcome"]:
            issues["MISMATCH"].add("step_outcome")
        if recorded is None:
            issues["UNKNOWN"].add("missing_final_step")
        elif recorded != spec["outcome"]:
            issues["MISMATCH"].add("receipt_outcome")
        result = "NOT_REQUESTED"
        if "result" in spec:
            if len(results[step]) > 1:
                result = "DUPLICATE"
            elif not results[step] or results[step][0] is None:
                result = "UNKNOWN"
            elif _comparison_value(results[step][0]) != _comparison_value(spec["result"]):
                result = "MISMATCH"
            else:
                result = "MATCH"
            if result != "MATCH":
                issues[result].add("step_result")
        steps.append({"index": index, "expected": spec["outcome"], "observed": observed,
                      "receipt": recorded, "resultComparison": result})
    flags = [code for code in PRIORITY if issues[code]]
    return {"verdict": flags[0] if flags else "MATCH", "flags": flags,
            "reasons": sorted(set().union(*issues.values())), "eventCount": counts["events"],
            "warningCount": counts["WARNING"], "errorCount": counts["ERROR"],
            "receiptDigest": integrity, "signature": "NOT_CHECKED",
            "expectedOverall": expected["overallStatus"], "observedOverall": overall,
            # The comparator describes evidence only, even on a matching failure.
            "acceptanceGranted": False, "steps": steps}


def _read_events(path: Path, reader: str):
    if reader == "uribus":
        from uribus.records import read_jsonl
        try:
            return read_jsonl(path, strict=True, parse_float=Decimal)
        except TypeError:
            records = read_jsonl(path, strict=True)
        with path.open(encoding="utf-8") as stream:
            raw_rows = [_load_json(line) for line in stream if line.strip()]
        if len(raw_rows) == len(records):
            for record, raw in zip(records, raw_rows):
                raw_meta = raw.get("metadata") if isinstance(raw, dict) else None
                rec_meta = record.get("metadata") if isinstance(record, dict) else None
                if isinstance(raw_meta, dict) and "result" in raw_meta and isinstance(rec_meta, dict):
                    merged = dict(rec_meta)
                    merged["result"] = raw_meta["result"]
                    record["metadata"] = merged
        return records
    # Dependency-free path for local fixtures. Never glob, query or normalize.
    with path.open(encoding="utf-8") as stream:
        return [_load_json(line) for line in stream if line.strip()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    fresh = sub.add_parser("freshness")
    fresh.add_argument("snapshot", type=Path)
    fresh.add_argument("--at")
    compare = sub.add_parser("compare")
    compare.add_argument("expected", type=Path)
    compare.add_argument("events", type=Path)
    compare.add_argument("--receipt", type=Path)
    compare.add_argument("--reader", choices=("json", "uribus"), default="json")
    args = parser.parse_args(argv)
    try:
        if args.command == "freshness":
            report = registry_freshness(load_repo_registry(args.snapshot, refresh=False), now=args.at)
            ok = report["freshness"] == "FRESH" and report["publication"] == "VALID"
        else:
            expected = _load_json(args.expected.read_text(encoding="utf-8"))
            receipt = json.loads(args.receipt.read_text(encoding="utf-8")) if args.receipt else None
            report = compare_run_evidence(expected, _read_events(args.events, args.reader), receipt)
            ok = report["verdict"] == "MATCH"
    except (OSError, ValueError, ImportError, RecursionError, OverflowError) as exc:
        print(json.dumps({"verdict": "UNKNOWN", "error": type(exc).__name__}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
