# SPDX-License-Identifier: Apache-2.0
"""Read URG audits without losing file bindings or following report-supplied paths."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from cotutorial.bottleneck_report import project_bottleneck_records

_AUDIT = "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1"
_RECORD = "wellmanifest.urg/criterion-evidence-record/v1alpha1"
_BODY = (
    "priority_scope",
    "as_of",
    "status",
    "counts",
    "task_counts",
    "priority_cards_summary",
    "task_audits",
    "evaluations",
    "missing_evidence_refs",
    "conflicts",
)
_FLAGS = ("authority", "auto_import", "execution_allowed", "acceptance_granted")
_ROWS = {"rows", "files", "audits", "evaluations", "task_audits"}
_LIMIT = 2_097_152


def _require(condition, reason):
    if not condition:
        raise ValueError(f"urg_audit:{reason}")


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate_json_key:{key}")
        out[key] = value
    return out


def _invalid_number(value):
    raise ValueError(f"invalid_json_number:{value}")


def _read(path):
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ValueError("snapshot_must_be_regular_file")
    with source.open("rb") as stream:
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError("snapshot_exceeds_size_limit")
    return raw, json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_pairs,
        parse_constant=_invalid_number,
    )


def load_json_payload(path: str, *, allow_list: bool = False) -> dict | list:
    _, data = _read(path)
    if isinstance(data, dict) or (allow_list and isinstance(data, list)):
        return data
    raise ValueError("snapshot_must_be_object")


def _text(value):
    return isinstance(value, str) and value and value.strip() == value


def _sha(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _keyed(rows, key):
    _require(isinstance(rows, list), key)
    result = {}
    for row in rows:
        _require(isinstance(row, dict) and _text(row.get(key)), key)
        _require(row[key] not in result, f"duplicate_{key}")
        result[row[key]] = row
    return result


def _validate_report(doc):
    _require(doc.get("schema") == _AUDIT, "schema")
    _require(
        all(doc.get(k) is False for k in _FLAGS)
        and doc.get("production_gate") == "HOLD",
        "authority",
    )
    _require(
        not ({"rows", "files", "audits", "consolidated_result"} & doc.keys()),
        "ambiguous_rows",
    )
    body = {k: doc[k] for k in _BODY}
    raw = json.dumps(
        body, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    _require(
        doc.get("report_digest") == "sha256:" + hashlib.sha256(raw).hexdigest(),
        "report_digest",
    )
    _require(_text(doc["as_of"]) and _text(doc["priority_scope"]), "metadata")
    tasks = _keyed(doc["task_audits"], "task_ref")
    evaluations = _keyed(doc["evaluations"], "criterion_id")
    statuses = Counter(e["status"] for e in evaluations.values())
    _require(statuses.keys() <= {"UNKNOWN", "EVIDENCE_BOUND", "CONFLICT"}, "status")
    missing = [e for e in evaluations.values() if e["status"] != "EVIDENCE_BOUND"]
    _require(
        {e["criterion_id"]: e for e in missing}
        == _keyed(doc["missing_evidence_refs"], "criterion_id"),
        "missing_evidence_refs",
    )
    counts = {
        "total": len(evaluations),
        "evidence_bound": statuses["EVIDENCE_BOUND"],
        "unknown": statuses["UNKNOWN"],
        "conflict": statuses["CONFLICT"],
    }
    _require(
        doc["counts"] == counts and all(type(v) is int for v in doc["counts"].values()),
        "counts",
    )
    files = Counter(t["file_status"] for t in tasks.values())
    _require(
        doc["task_counts"]
        == {"total_tasks": len(tasks), "by_file_status": dict(files)},
        "task_counts",
    )
    _require(
        doc["status"] in ("PASS", "UNKNOWN", "FAIL")
        and doc["valid"] is (doc["status"] == "PASS"),
        "valid",
    )
    _require(
        doc["status"] == "FAIL"
        or (
            not doc["conflicts"]
            and not statuses["CONFLICT"]
            and doc["valid"] is (not missing)
        ),
        "conflicts",
    )
    sizes = Counter(e["task_ref"] for e in evaluations.values())
    _require(sizes.keys() == tasks.keys(), "task_set")
    for ref, task in tasks.items():
        _require(
            type(task["criteria_count"]) is int
            and task["criteria_count"] == sizes[ref],
            "criteria_count",
        )
    for cid, row in evaluations.items():
        _require(cid.startswith(row["task_ref"] + "#"), "task_ref")
        _require(type(row["version"]) is int and row["version"] > 0, "version")
        if row["status"] == "EVIDENCE_BOUND":
            task = tasks[row["task_ref"]]
            _require(
                row["gap_codes"] == [] and _text(task["evidence_ref"]), "evidence_ref"
            )
            _require(
                task["file_status"]
                in {"VALID_JSON_BOUND", "UNVERSIONED_OR_INCOMPLETE_EVIDENCE"},
                "file_status",
            )
            _require(_sha(task["file_sha256"]), "file_sha256")
            _require(
                type(task["size_bytes"]) is int and task["size_bytes"] > 0, "size_bytes"
            )
    return tasks


def _load_evidence(index_path, paths):
    index = _keyed(load_json_payload(index_path, allow_list=True), "criterion")
    files = {}
    for path in paths:
        raw, doc = _read(path)
        _require(
            isinstance(doc, dict) and doc.get("schema") == _RECORD, "evidence_schema"
        )
        digest = hashlib.sha256(raw).hexdigest()
        files[digest] = (len(raw), doc, _keyed(doc["evidence_records"], "criterion_id"))
    return index, files


def _verify_binding(row, task, evidence):
    index, files = evidence
    cid, ref = row["criterion_id"], row["task_ref"]
    entry = index.get(cid)
    _require(entry and entry.get("acceptance_granted") is False, "index_entry")
    repo = ref.rsplit("/", 1)[0]
    _require(
        entry["repo"] == repo
        and _text(entry["path"])
        and task["evidence_ref"] == repo + "/" + entry["path"],
        "evidence_ref",
    )
    digest = task["file_sha256"]
    _require(entry["sha256"] == digest and digest in files, "evidence_digest")
    size, doc, records = files[digest]
    _require(size == task["size_bytes"], "size_bytes")
    _require(
        doc["repository"] == repo and doc["task_ref"] == ref and cid in records,
        "evidence_identity",
    )
    record = records[cid]
    _require(
        type(record["criterion_version"]) is int
        and record["criterion_version"] == row["version"],
        "version",
    )
    sha = entry["criterion_sha256"]
    _require(
        _sha(sha)
        and sha == record["criterion_sha256"]
        and cid.endswith(":" + sha[:16]),
        "criterion_digest",
    )
    actor, verifier = record["actor"], record["verifier_actor"]
    _require(_text(actor) and _text(verifier) and actor != verifier, "actor")
    _require(
        record["authority"] is False
        and record["acceptance_granted"] is False
        and record["production_gate"] == "HOLD",
        "evidence_authority",
    )
    return actor


def _project_audit(source, snapshot, evidence):
    """Keep both lists of each full report together. Legacy rows have no envelope."""
    doc = source
    if isinstance(source, dict) and "consolidated_result" in source:
        _require(not (_ROWS & source.keys()), "ambiguous_wrapper")
        doc = source["consolidated_result"]
    full = isinstance(doc, dict) and (
        {"evaluations", "task_audits"} <= doc.keys()
        or {
            "report_digest",
            "task_counts",
            "missing_evidence_refs",
            "priority_cards_summary",
        }
        & doc.keys()
    )
    if not full:
        _require(not evidence, "full_report_required")
        return project_bottleneck_records(urg_file_audits=source)
    tasks = _validate_report(doc)
    if evidence:
        _require(
            doc["priority_scope"] == snapshot["scope_id"]
            and doc["as_of"] == snapshot["observed_at"],
            "window",
        )
    projected = project_bottleneck_records(urg_file_audits=doc)
    for row, item in zip(doc["evaluations"], projected, strict=True):
        task = tasks[row["task_ref"]]
        expected = "EVIDENCE_BOUND" if row["status"] == "EVIDENCE_BOUND" else "UNKNOWN"
        _require(
            item["stage"] == expected
            and item["observed_at"] == doc["as_of"]
            and item["repo"] + "/" + item["task_id"] == row["task_ref"],
            "projection",
        )
        if expected == "EVIDENCE_BOUND":
            _require(
                item["source_hash"] == task["file_sha256"]
                and item["evidence_ref"] == task["evidence_ref"],
                "binding",
            )
            if evidence:
                item["producer_actor"] = _verify_binding(row, task, evidence)
        else:
            _require(
                not item["source_hash"] and not item["evidence_ref"],
                "unexpected_binding",
            )
    return projected


def project_window_sources(
    snapshot: dict, external: dict | None, index_path: str | None, paths: list[str]
) -> list[dict]:
    """Preserve existing source order and prevent later merges replacing checked data."""
    strict = index_path is not None
    _require(strict == bool(paths), "index_and_evidence_required_together")
    evidence = _load_evidence(index_path, paths) if strict else None
    combined = list(snapshot.get("records") or ())
    checked = set()
    inline = snapshot.get("sources") or {}
    embedded = inline.get("urg_file_audits")
    external = external or {}
    groups = (
        (inline, [] if embedded is None else [embedded]),
        (external, external.get("urg_file_audits", [])),
    )
    for sources, audits in groups:
        if not sources:
            continue
        combined.extend(
            project_bottleneck_records(
                readback_receipts=sources.get("readback_receipts") or (),
                urg_criterion_gaps=sources.get("urg_criterion_gaps") or (),
            )
        )
        for audit in audits:
            rows = _project_audit(audit, snapshot, evidence)
            if strict:
                checked.update(row["criterion_id"] for row in rows)
            combined.extend(rows)
        if sources.get("planfile_tasks"):
            combined.extend(
                project_bottleneck_records(planfile_tasks=sources["planfile_tasks"])
            )
    if strict:
        _require(checked, "audit_required")
        counts = Counter(
            str(row.get("criterion_id", "")).strip()
            for row in combined
            if isinstance(row, dict)
        )
        _require(all(counts[cid] == 1 for cid in checked), "ambiguous_criterion")
    return combined
