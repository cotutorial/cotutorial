# SPDX-License-Identifier: Apache-2.0
"""Read-only automatic bottleneck report and two-window throughput comparator (Atlas r6.56).

Pure stdlib aggregator operating over already-observed records without mutating
repositories, invoking external endpoints, imputing missing timestamps, or
granting acceptance, execution, or import authority.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

BOTTLENECK_REPORT_SCHEMA = "cotutorial.bottleneck-report/v1"
WINDOW_COMPARISON_SCHEMA = "cotutorial.bottleneck-window-comparison/v1"
STAGES = (
    "CREATED",
    "CLAIMED",
    "MERGED",
    "TESTED",
    "EVIDENCE_BOUND",
    "ACCEPTED",
    "UNKNOWN",
    "HOLD",
)
_STAGE_SET = frozenset(STAGES)
BLOCKER_KINDS = frozenset(
    {
        "missing_timestamp",
        "missing_actor",
        "missing_evidence_ref",
        "missing_text",
        "hash_mismatch",
        "missing_independent_verifier",
        "self_verified_disallowed",
        "version_mismatch",
        "contract_conflict",
        "unreachable_environment",
        "queue_wait",
        "grant_wait",
        "test_repeat",
        "missing_data",
    }
)
_WIP_STAGES = frozenset({"CREATED", "CLAIMED", "MERGED", "TESTED", "EVIDENCE_BOUND", "HOLD"})
_STAGE_RANK = {
    "UNKNOWN": 0,
    "CREATED": 1,
    "CLAIMED": 2,
    "HOLD": 3,
    "MERGED": 4,
    "TESTED": 5,
    "EVIDENCE_BOUND": 6,
    "ACCEPTED": 7,
}
_SECRET_VALUE_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"-----BEGIN [A-Z0-9 ]+PRIV" + r"ATE KEY-----",
        r"\bsk" + r"-[A-Za-z0-9_-]{8,}",
        r"\bgh" + r"[pousr]_[A-Za-z0-9]{12,}",
        r"\bgithub_" + r"pat_[A-Za-z0-9_]{12,}",
        r"\bAK" + r"IA[0-9A-Z]{16}\b",
    )
)
_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$",
    re.ASCII,
)
_SHA256_HEX_RE = re.compile(r"^(?:sha256:)?([0-9a-f]{64})$", re.ASCII)
_BOUND_TASK_AUDIT_STATUSES = frozenset(
    {"VALID_JSON_BOUND", "VERIFIED", "UNVERSIONED_OR_INCOMPLETE_EVIDENCE"}
)


def _non_authority_footer() -> dict[str, Any]:
    return {
        "authority": "advisory_only",
        "execution_allowed": False,
        "auto_import": False,
        "acceptance_granted": False,
        "production_gate": "HOLD",
    }


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sha256_digest(payload: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _scan_for_secrets(value: Any) -> None:
    if isinstance(value, str):
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(value):
                raise ValueError("secret_material_forbidden")
    elif isinstance(value, Mapping):
        for key, child in value.items():
            if isinstance(key, str):
                _scan_for_secrets(key)
            _scan_for_secrets(child)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _scan_for_secrets(item)


def _parse_rfc3339(value: Any) -> datetime | None:
    if not isinstance(value, str) or not _RFC3339_RE.fullmatch(value.strip()):
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _require_rfc3339(value: str, label: str) -> datetime:
    parsed = _parse_rfc3339(value)
    if parsed is None:
        raise ValueError(f"invalid_rfc3339_{label}")
    return parsed


def _clean_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _nonneg_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    if not math.isfinite(val) or val < 0:
        return None
    return val


def _percentile(values: Sequence[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    low = math.floor(idx)
    high = math.ceil(idx)
    if low == high:
        return round(ordered[low], 4)
    weight = idx - low
    return round(ordered[low] + (ordered[high] - ordered[low]) * weight, 4)


def _dist_summary(values: Sequence[float]) -> dict[str, Any]:
    return {
        "n": len(values),
        "p50_seconds": _percentile(values, 0.50),
        "p90_seconds": _percentile(values, 0.90),
    }


def _resolve_waiting_attribution(
    stage: str,
    blockers: set[str] | frozenset[str],
    producer_actor: str,
    verifier: str,
    explicit_owner: str = "",
    explicit_step: str = "",
) -> tuple[str | None, str | None]:
    if stage == "ACCEPTED":
        return None, None
    if explicit_step:
        step = explicit_step
    elif "missing_evidence_ref" in blockers:
        step = "evidence_binding"
    elif "missing_text" in blockers:
        step = "criterion_text_resolution"
    elif blockers & {"hash_mismatch", "version_mismatch", "contract_conflict"}:
        step = "integrity_conflict_resolution"
    elif (
        "self_verified_disallowed" in blockers
        or "missing_independent_verifier" in blockers
        or stage in {"MERGED", "TESTED", "EVIDENCE_BOUND"}
    ):
        step = "independent_acceptance"
    elif stage in {"CREATED", "CLAIMED"}:
        step = "merge_or_delivery"
    else:
        step = "blocker_resolution"

    if explicit_owner:
        owner = explicit_owner
    elif step == "independent_acceptance":
        owner = verifier if (verifier and verifier != producer_actor) else "UNASSIGNED_INDEPENDENT_VERIFIER"
    else:
        owner = producer_actor or "UNKNOWN_OWNER"
    return owner, step


def _item_has_lead_time(item: Mapping[str, Any]) -> bool:
    return any(
        item.get(field) is not None
        for field in (
            "assigned_to_merged_seconds",
            "merged_to_accepted_seconds",
            "active_seconds",
            "wait_seconds",
        )
    )


def _report_lead_time_valid(metrics: Mapping[str, Any]) -> bool:
    explicit = metrics.get("lead_time_measurement_valid")
    if isinstance(explicit, bool):
        return explicit
    for field in (
        "elapsed_assigned_to_merged",
        "elapsed_merged_to_accepted",
        "active_seconds",
        "wait_seconds",
    ):
        dist = metrics.get(field)
        if isinstance(dist, Mapping) and int(dist.get("n") or 0) > 0:
            return True
    return False


def _evaluate_record(
    raw: Mapping[str, Any],
    observed_dt: datetime,
) -> tuple[tuple[str, str, str, str], dict[str, Any]]:
    repo = _clean_str(raw.get("repo")) or "UNKNOWN"
    task_id = _clean_str(raw.get("task_id")) or "UNKNOWN"
    criterion_id = _clean_str(raw.get("criterion_id"))
    version = _clean_str(raw.get("version"))
    uri = _clean_str(raw.get("uri"))
    source_hash = _clean_str(raw.get("source_hash"))
    producer_actor = _clean_str(raw.get("producer_actor") or raw.get("actor"))
    verifier = _clean_str(raw.get("independent_verifier"))
    evidence_ref = _clean_str(raw.get("evidence_ref"))

    raw_stage = _clean_str(raw.get("stage")).upper()
    claimed_accepted = raw_stage == "ACCEPTED" or bool(raw.get("claimed_accepted"))
    if raw_stage == "DONE":
        # DONE is never treated as ACCEPTED; evaluate explicitly as UNKNOWN unless preconditions prove acceptance.
        raw_stage = "UNKNOWN"
    stage = raw_stage if raw_stage in _STAGE_SET else "UNKNOWN"

    blockers: set[str] = set()
    for b in raw.get("blockers") or ():
        if isinstance(b, str) and b in BLOCKER_KINDS:
            blockers.add(b)
    if raw.get("hash_mismatch") is True:
        blockers.add("hash_mismatch")
    if raw.get("version_mismatch") is True:
        blockers.add("version_mismatch")
    if raw.get("missing_text") is True:
        blockers.add("missing_text")
    if raw.get("contract_conflict") is True:
        blockers.add("contract_conflict")

    created_dt = _parse_rfc3339(raw.get("created_at"))
    claimed_dt = _parse_rfc3339(raw.get("claimed_at"))
    merged_dt = _parse_rfc3339(raw.get("merged_at"))
    accepted_dt = _parse_rfc3339(raw.get("accepted_at"))
    blocked_since_dt = _parse_rfc3339(raw.get("blocked_since"))
    item_observed_dt = _parse_rfc3339(raw.get("observed_at"))

    if not producer_actor:
        blockers.add("missing_actor")
    if raw_stage not in _STAGE_SET:
        blockers.add("missing_data")

    if claimed_accepted or stage == "ACCEPTED":
        precond_failed = False
        if not criterion_id or not version or not source_hash:
            blockers.add("missing_data")
            precond_failed = True
        if not producer_actor:
            blockers.add("missing_actor")
            precond_failed = True
        if not evidence_ref:
            blockers.add("missing_evidence_ref")
            precond_failed = True
        if not verifier:
            blockers.add("missing_independent_verifier")
            precond_failed = True
        elif producer_actor and verifier == producer_actor:
            blockers.add("self_verified_disallowed")
            precond_failed = True
        if blockers & {"hash_mismatch", "version_mismatch", "missing_text", "contract_conflict"}:
            precond_failed = True
        stage = "UNKNOWN" if precond_failed else "ACCEPTED"

    if raw_stage == "DONE" and stage != "ACCEPTED":
        blockers.add("missing_independent_verifier" if not verifier else "missing_evidence_ref")

    # Never impute missing timestamps from merged_at.
    start_dt = claimed_dt or created_dt
    assigned_to_merged_s: float | None = None
    if start_dt is not None and merged_dt is not None and merged_dt >= start_dt:
        assigned_to_merged_s = round((merged_dt - start_dt).total_seconds(), 4)
    elif merged_dt is not None and start_dt is None:
        blockers.add("missing_timestamp")

    merged_to_accepted_s: float | None = None
    if stage == "ACCEPTED":
        if merged_dt is not None and accepted_dt is not None and accepted_dt >= merged_dt:
            merged_to_accepted_s = round((accepted_dt - merged_dt).total_seconds(), 4)
        else:
            blockers.add("missing_timestamp")

    if item_observed_dt is None and created_dt is None and claimed_dt is None and merged_dt is None:
        blockers.add("missing_timestamp")

    blocked_age_s: float | None = None
    if stage != "ACCEPTED":
        anchor_dt = blocked_since_dt or item_observed_dt or created_dt
        if anchor_dt is not None and observed_dt >= anchor_dt:
            blocked_age_s = round((observed_dt - anchor_dt).total_seconds(), 4)

    active_s = _nonneg_number(raw.get("active_seconds"))
    wait_s = _nonneg_number(raw.get("wait_seconds"))
    attempts_hint = raw.get("attempt")
    attempt_num = attempts_hint if type(attempts_hint) is int and attempts_hint >= 1 else 1
    complete = (
        bool(repo != "UNKNOWN" and task_id != "UNKNOWN" and producer_actor)
        and "missing_timestamp" not in blockers
    )
    waiting_owner, waiting_step = _resolve_waiting_attribution(
        stage,
        blockers,
        producer_actor,
        verifier,
        _clean_str(raw.get("waiting_owner")),
        _clean_str(raw.get("waiting_step")),
    )

    key = (task_id, criterion_id, version, repo)
    item = {
        "repo": repo,
        "task_id": task_id,
        "criterion_id": criterion_id,
        "version": version,
        "uri": uri or None,
        "source_hash": source_hash or None,
        "stage": stage,
        "producer_actor": producer_actor or None,
        "independent_verifier": verifier or None,
        "evidence_ref": evidence_ref or None,
        "blockers": sorted(blockers),
        "waiting_owner": waiting_owner,
        "waiting_step": waiting_step,
        "assigned_to_merged_seconds": assigned_to_merged_s,
        "merged_to_accepted_seconds": merged_to_accepted_s,
        "active_seconds": active_s,
        "wait_seconds": wait_s,
        "blocked_age_seconds": blocked_age_s,
        "attempt_count": attempt_num,
        "complete": complete,
        "has_timestamp_gap": "missing_timestamp" in blockers,
    }
    return key, item


def _merge_item(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged_blockers = set(existing["blockers"]) | set(incoming["blockers"])
    merged_blockers.add("test_repeat")
    if _STAGE_RANK[incoming["stage"]] > _STAGE_RANK[existing["stage"]]:
        stage = incoming["stage"]
    else:
        stage = existing["stage"]
    if existing["stage"] == "ACCEPTED" or incoming["stage"] == "ACCEPTED":
        # Acceptance stays valid only if an accepted entry exists without disqualifying conflict.
        if merged_blockers & {"hash_mismatch", "version_mismatch", "contract_conflict"}:
            stage = "UNKNOWN"
        else:
            stage = "ACCEPTED"
    def pick(field: str) -> Any:
        return incoming[field] if incoming[field] is not None else existing[field]
    merged_producer = incoming["producer_actor"] or existing["producer_actor"]
    merged_verifier = incoming["independent_verifier"] or existing["independent_verifier"]
    waiting_owner, waiting_step = _resolve_waiting_attribution(
        stage,
        merged_blockers,
        merged_producer or "",
        merged_verifier or "",
    )
    return {
        **existing,
        "uri": incoming["uri"] or existing["uri"],
        "source_hash": incoming["source_hash"] or existing["source_hash"],
        "stage": stage,
        "producer_actor": merged_producer,
        "independent_verifier": merged_verifier,
        "evidence_ref": incoming["evidence_ref"] or existing["evidence_ref"],
        "blockers": sorted(merged_blockers),
        "waiting_owner": waiting_owner,
        "waiting_step": waiting_step,
        "assigned_to_merged_seconds": pick("assigned_to_merged_seconds"),
        "merged_to_accepted_seconds": pick("merged_to_accepted_seconds"),
        "active_seconds": pick("active_seconds"),
        "wait_seconds": pick("wait_seconds"),
        "blocked_age_seconds": pick("blocked_age_seconds"),
        "attempt_count": existing["attempt_count"] + 1,
        "complete": existing["complete"] and incoming["complete"],
        "has_timestamp_gap": existing["has_timestamp_gap"] or incoming["has_timestamp_gap"],
    }


def build_bottleneck_report(
    records: Sequence[Mapping[str, Any]],
    *,
    scope_id: str,
    release_id: str,
    delta_sha256: str,
    window_start: str,
    window_end: str,
    observed_at: str,
    catalog_scopes: Mapping[str, int] | None = None,
    causal_hypotheses: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, read-only bottleneck report from observed records."""
    _scan_for_secrets(
        {
            "records": list(records),
            "scope_id": scope_id,
            "release_id": release_id,
            "delta_sha256": delta_sha256,
            "catalog_scopes": dict(catalog_scopes) if catalog_scopes else None,
            "causal_hypotheses": list(causal_hypotheses) if causal_hypotheses else None,
        }
    )
    clean_scope = _clean_str(scope_id)
    clean_release = _clean_str(release_id)
    clean_delta = _clean_str(delta_sha256)
    if not clean_scope or not clean_release or not clean_delta:
        raise ValueError("scope_release_delta_required")

    start_dt = _require_rfc3339(window_start, "window_start")
    end_dt = _require_rfc3339(window_end, "window_end")
    observed_dt = _require_rfc3339(observed_at, "observed_at")
    if end_dt <= start_dt:
        raise ValueError("invalid_window_range")
    window_hours = round((end_dt - start_dt).total_seconds() / 3600.0, 6)

    deduped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    rework_count = 0
    for raw in records:
        if not isinstance(raw, Mapping):
            raise ValueError("record_must_be_mapping")
        key, item = _evaluate_record(raw, observed_dt)
        if key in deduped:
            rework_count += 1
            deduped[key] = _merge_item(deduped[key], item)
        else:
            deduped[key] = item

    items = [deduped[k] for k in sorted(deduped)]
    stage_counts = {stage: 0 for stage in STAGES}
    blocker_counts: dict[str, int] = defaultdict(int)
    blocker_repos: dict[str, set[str]] = defaultdict(set)
    waiting_buckets: dict[tuple[str, str], dict[str, Any]] = {}
    task_buckets: dict[tuple[str, str], dict[str, Any]] = {}
    repo_agg: dict[str, dict[str, Any]] = {}
    assigned_to_merged: list[float] = []
    merged_to_accepted: list[float] = []
    active_durations: list[float] = []
    wait_durations: list[float] = []
    blocked_ages: list[float] = []
    unknown_ts = 0
    complete_items = 0

    for item in items:
        st = item["stage"]
        repo = item["repo"]
        stage_counts[st] += 1
        bucket = repo_agg.setdefault(
            repo,
            {
                "stage_counts": {s: 0 for s in STAGES},
                "wip_count": 0,
                "rework_count": 0,
                "accepted_count": 0,
                "blocker_counts": {},
                "distinct_uris": set(),
            },
        )
        bucket["stage_counts"][st] += 1
        if st in _WIP_STAGES:
            bucket["wip_count"] += 1
        if st == "ACCEPTED":
            bucket["accepted_count"] += 1
        else:
            w_key = (
                item["waiting_owner"] or "UNKNOWN_OWNER",
                item["waiting_step"] or "blocker_resolution",
            )
            w_bucket = waiting_buckets.setdefault(
                w_key,
                {"count": 0, "affected_repos": set(), "ages": []},
            )
            w_bucket["count"] += 1
            w_bucket["affected_repos"].add(repo)
            if item["blocked_age_seconds"] is not None:
                w_bucket["ages"].append(item["blocked_age_seconds"])
        if item["attempt_count"] > 1:
            bucket["rework_count"] += item["attempt_count"] - 1
        if item["uri"]:
            bucket["distinct_uris"].add(item["uri"])
        for blk in item["blockers"]:
            blocker_counts[blk] += 1
            blocker_repos[blk].add(repo)
            bucket["blocker_counts"][blk] = bucket["blocker_counts"].get(blk, 0) + 1
        t_bucket = task_buckets.setdefault(
            (repo, item["task_id"]),
            {
                "total_criteria": 0,
                "blocked_criteria_count": 0,
                "accepted_criteria_count": 0,
                "stages": {},
                "blocker_counts": {},
                "waiting_owners": set(),
                "waiting_steps": set(),
                "ages": [],
            },
        )
        t_bucket["total_criteria"] += 1
        t_bucket["stages"][st] = t_bucket["stages"].get(st, 0) + 1
        if st == "ACCEPTED":
            t_bucket["accepted_criteria_count"] += 1
        else:
            t_bucket["blocked_criteria_count"] += 1
            if item["waiting_owner"]:
                t_bucket["waiting_owners"].add(item["waiting_owner"])
            if item["waiting_step"]:
                t_bucket["waiting_steps"].add(item["waiting_step"])
            if item["blocked_age_seconds"] is not None:
                t_bucket["ages"].append(item["blocked_age_seconds"])
        for blk in item["blockers"]:
            t_bucket["blocker_counts"][blk] = t_bucket["blocker_counts"].get(blk, 0) + 1
        if item["assigned_to_merged_seconds"] is not None:
            assigned_to_merged.append(item["assigned_to_merged_seconds"])
        if item["merged_to_accepted_seconds"] is not None:
            merged_to_accepted.append(item["merged_to_accepted_seconds"])
        if item["active_seconds"] is not None:
            active_durations.append(item["active_seconds"])
        if item["wait_seconds"] is not None:
            wait_durations.append(item["wait_seconds"])
        if item["blocked_age_seconds"] is not None:
            blocked_ages.append(item["blocked_age_seconds"])
        if item["has_timestamp_gap"]:
            unknown_ts += 1
        if item["complete"]:
            complete_items += 1

    per_repo = {
        repo: {
            "stage_counts": data["stage_counts"],
            "wip_count": data["wip_count"],
            "rework_count": data["rework_count"],
            "accepted_count": data["accepted_count"],
            "blocker_counts": dict(sorted(data["blocker_counts"].items())),
            "distinct_uris": sorted(data["distinct_uris"]),
        }
        for repo, data in sorted(repo_agg.items())
    }
    accepted_count = stage_counts["ACCEPTED"]
    unique_count = len(items)
    total_records = len(records)
    wip_count = sum(stage_counts[s] for s in _WIP_STAGES)
    blocker_summary = [
        {
            "blocker": blk,
            "count": cnt,
            "affected_repos": sorted(blocker_repos[blk]),
            "confirmed_symptom": True,
        }
        for blk, cnt in sorted(blocker_counts.items(), key=lambda pair: (-pair[1], pair[0]))
    ]
    waiting_summary = [
        {
            "waiting_owner": owner,
            "waiting_step": step,
            "count": data["count"],
            "affected_repos": sorted(data["affected_repos"]),
            "oldest_blocked_age_seconds": max(data["ages"]) if data["ages"] else None,
        }
        for (owner, step), data in sorted(
            waiting_buckets.items(),
            key=lambda pair: (-pair[1]["count"], pair[0][0], pair[0][1]),
        )
    ]
    task_backlog_summary = [
        {
            "repo": repo,
            "task_id": task_id,
            "total_criteria": data["total_criteria"],
            "blocked_criteria_count": data["blocked_criteria_count"],
            "accepted_criteria_count": data["accepted_criteria_count"],
            "stages": dict(sorted(data["stages"].items())),
            "blocker_counts": dict(sorted(data["blocker_counts"].items())),
            "waiting_owners": sorted(data["waiting_owners"]),
            "waiting_steps": sorted(data["waiting_steps"]),
            "has_missing_text": "missing_text" in data["blocker_counts"],
            "has_missing_evidence_ref": "missing_evidence_ref" in data["blocker_counts"],
            "oldest_blocked_age_seconds": max(data["ages"]) if data["ages"] else None,
        }
        for (repo, task_id), data in sorted(
            task_buckets.items(),
            key=lambda pair: (-pair[1]["blocked_criteria_count"], pair[0][0], pair[0][1]),
        )
        if data["blocked_criteria_count"] > 0
    ]
    lead_time_sample_count = (
        len(assigned_to_merged)
        + len(merged_to_accepted)
        + len(active_durations)
        + len(wait_durations)
    )
    lead_time_valid = lead_time_sample_count > 0
    lead_time_status = "MEASURED" if lead_time_valid else "NO_VALID_LEAD_TIME_MEASUREMENT"
    hypotheses = [
        {"hypothesis": text.strip(), "confirmed": False}
        for text in (causal_hypotheses or ())
        if isinstance(text, str) and text.strip()
    ]
    scopes_payload = (
        {
            "counts": {k: int(v) for k, v in sorted(catalog_scopes.items())},
            "mismatch": False,
        }
        if catalog_scopes
        else {"counts": {}, "mismatch": False}
    )

    body: dict[str, Any] = {
        "schema": BOTTLENECK_REPORT_SCHEMA,
        "scope_id": clean_scope,
        "release_id": clean_release,
        "delta_sha256": clean_delta,
        "window": {
            "start": window_start.strip(),
            "end": window_end.strip(),
            "hours": window_hours,
            "observed_at": observed_at.strip(),
        },
        "stage_counts": stage_counts,
        "metrics": {
            "total_records": total_records,
            "unique_items": unique_count,
            "rework_count": rework_count,
            "rework_rate": round(rework_count / total_records, 4) if total_records else 0.0,
            "wip_count": wip_count,
            "accepted_count": accepted_count,
            "window_hours": window_hours,
            "accepted_per_hour": round(accepted_count / window_hours, 4),
            "data_coverage": round(complete_items / unique_count, 4) if unique_count else 0.0,
            "unknown_timestamp_count": unknown_ts,
            "oldest_blocked_age_seconds": max(blocked_ages) if blocked_ages else None,
            "elapsed_assigned_to_merged": _dist_summary(assigned_to_merged),
            "elapsed_merged_to_accepted": _dist_summary(merged_to_accepted),
            "active_seconds": _dist_summary(active_durations),
            "wait_seconds": _dist_summary(wait_durations),
            "lead_time_measurement_valid": lead_time_valid,
            "lead_time_status": lead_time_status,
        },
        "per_repo": per_repo,
        "blocker_summary": blocker_summary,
        "waiting_summary": waiting_summary,
        "task_backlog_summary": task_backlog_summary,
        "causal_hypotheses": hypotheses,
        "catalog_scopes": scopes_payload,
        "items": items,
        **_non_authority_footer(),
    }
    body["report_digest"] = _sha256_digest(body)
    return body


def compare_bottleneck_windows(
    before_report: Mapping[str, Any],
    after_report: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare two bottleneck reports over the same scope and release without resetting denominator."""
    for label, rep in (("before", before_report), ("after", after_report)):
        if not isinstance(rep, Mapping) or rep.get("schema") != BOTTLENECK_REPORT_SCHEMA:
            raise ValueError(f"invalid_{label}_report_schema")

    if (
        before_report.get("scope_id") != after_report.get("scope_id")
        or before_report.get("release_id") != after_report.get("release_id")
    ):
        payload: dict[str, Any] = {
            "schema": WINDOW_COMPARISON_SCHEMA,
            "status": "SCOPE_MISMATCH",
            "before_scope_id": before_report.get("scope_id"),
            "after_scope_id": after_report.get("scope_id"),
            "before_release_id": before_report.get("release_id"),
            "after_release_id": after_report.get("release_id"),
            "before_digest": before_report.get("report_digest"),
            "after_digest": after_report.get("report_digest"),
            "deltas": None,
            "cohort_summary": None,
            "lead_time_measurement_valid": False,
            "lead_time_status": "NO_VALID_LEAD_TIME_MEASUREMENT",
            **_non_authority_footer(),
        }
        payload["comparison_digest"] = _sha256_digest(payload)
        return payload

    b_m = before_report["metrics"]
    a_m = after_report["metrics"]
    b_age = b_m.get("oldest_blocked_age_seconds")
    a_age = a_m.get("oldest_blocked_age_seconds")
    age_delta = round(a_age - b_age, 4) if (b_age is not None and a_age is not None) else None
    b_lt_valid = _report_lead_time_valid(b_m)
    a_lt_valid = _report_lead_time_valid(a_m)
    lt_valid = b_lt_valid and a_lt_valid
    lt_status = "MEASURED" if lt_valid else "NO_VALID_LEAD_TIME_MEASUREMENT"

    def _cohort_map(report: Mapping[str, Any]) -> dict[tuple[str, str, str, str], Mapping[str, Any]]:
        mapped: dict[tuple[str, str, str, str], Mapping[str, Any]] = {}
        for item in report.get("items", ()):
            if isinstance(item, Mapping):
                key = (
                    _clean_str(item.get("task_id")),
                    _clean_str(item.get("criterion_id")),
                    _clean_str(item.get("version")),
                    _clean_str(item.get("repo")),
                )
                mapped[key] = item
        return mapped

    before_by_key = _cohort_map(before_report)
    after_by_key = _cohort_map(after_report)
    before_keys = set(before_by_key)
    after_keys = set(after_by_key)
    matched_keys = sorted(before_keys & after_keys)
    added_count = len(after_keys - before_keys)
    removed_count = len(before_keys - after_keys)
    same_cohort = bool(before_keys) and (before_keys == after_keys)

    matched_b_acc = 0
    matched_a_acc = 0
    matched_b_wip = 0
    matched_a_wip = 0
    stage_advancements = 0
    stage_regressions = 0
    before_lt_count = 0
    after_lt_count = 0
    for key in matched_keys:
        b_item = before_by_key[key]
        a_item = after_by_key[key]
        b_stage = _clean_str(b_item.get("stage")).upper()
        a_stage = _clean_str(a_item.get("stage")).upper()
        if b_stage == "ACCEPTED":
            matched_b_acc += 1
        if a_stage == "ACCEPTED":
            matched_a_acc += 1
        if b_stage in _WIP_STAGES:
            matched_b_wip += 1
        if a_stage in _WIP_STAGES:
            matched_a_wip += 1
        b_rank = _STAGE_RANK.get(b_stage, 0)
        a_rank = _STAGE_RANK.get(a_stage, 0)
        if a_rank > b_rank:
            stage_advancements += 1
        elif a_rank < b_rank:
            stage_regressions += 1
        if _item_has_lead_time(b_item):
            before_lt_count += 1
        if _item_has_lead_time(a_item):
            after_lt_count += 1

    payload = {
        "schema": WINDOW_COMPARISON_SCHEMA,
        "status": "COMPARABLE",
        "scope_id": before_report["scope_id"],
        "release_id": before_report["release_id"],
        "before_digest": before_report.get("report_digest"),
        "after_digest": after_report.get("report_digest"),
        "lead_time_measurement_valid": lt_valid,
        "lead_time_status": lt_status,
        "cohort_summary": {
            "before_count": len(before_keys),
            "after_count": len(after_keys),
            "matched_count": len(matched_keys),
            "added_count": added_count,
            "removed_count": removed_count,
            "same_cohort": same_cohort,
            "matched_cohort_deltas": {
                "accepted_delta": matched_a_acc - matched_b_acc,
                "wip_delta": matched_a_wip - matched_b_wip,
                "stage_advancements": stage_advancements,
                "stage_regressions": stage_regressions,
            },
            "before_lead_time_valid_count": before_lt_count,
            "after_lead_time_valid_count": after_lt_count,
        },
        "deltas": {
            "accepted_delta": a_m["accepted_count"] - b_m["accepted_count"],
            "accepted_per_hour_delta": round(a_m["accepted_per_hour"] - b_m["accepted_per_hour"], 4),
            "wip_delta": a_m["wip_count"] - b_m["wip_count"],
            "rework_rate_delta": round(a_m["rework_rate"] - b_m["rework_rate"], 4),
            "oldest_blocked_age_delta_seconds": age_delta,
        },
        **_non_authority_footer(),
    }
    payload["comparison_digest"] = _sha256_digest(payload)
    return payload


def render_bottleneck_jsonl(report: Mapping[str, Any]) -> str:
    """Serialize a bottleneck report as deterministic read-only JSONL."""
    if not isinstance(report, Mapping) or report.get("schema") != BOTTLENECK_REPORT_SCHEMA:
        raise ValueError("invalid_report_schema")
    summary = {k: v for k, v in report.items() if k != "items"}
    lines = [_canonical_json({"record_type": "summary", **summary})]
    for item in report.get("items", ()):
        lines.append(_canonical_json({"record_type": "item", **item}))
    return "\n".join(lines) + "\n"


def _md_cell(value: Any) -> str:
    """Render a scalar or short mapping/sequence safely inside a Markdown table cell."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Mapping):
        text = ", ".join(f"{k}={value[k]}" for k in sorted(value))
    elif isinstance(value, (list, tuple)):
        text = ", ".join(_md_cell(item) for item in value)
    else:
        text = str(value)
    text = text.replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()
    return text if text else "-"


def render_bottleneck_markdown(payload: Mapping[str, Any]) -> str:
    """Render a bottleneck report or window comparison as deterministic read-only Markdown."""
    if not isinstance(payload, Mapping):
        raise ValueError("invalid_report_or_comparison_schema")
    _scan_for_secrets(payload)

    schema = payload.get("schema")
    if schema == BOTTLENECK_REPORT_SCHEMA:
        window = payload.get("window") if isinstance(payload.get("window"), Mapping) else {}
        metrics = payload.get("metrics") if isinstance(payload.get("metrics"), Mapping) else {}
        lines = [
            f"# Bottleneck Report: {_md_cell(payload.get('scope_id'))} ({_md_cell(payload.get('release_id'))})",
            "",
            f"- `report_digest`: `{_md_cell(payload.get('report_digest'))}`",
            f"- `window`: `{_md_cell(window.get('start'))}` .. `{_md_cell(window.get('end'))}` (observed_at `{_md_cell(window.get('observed_at'))}`)",
            f"- `authority`: `{_md_cell(payload.get('authority'))}` | `execution_allowed`: `{_md_cell(payload.get('execution_allowed'))}` | `auto_import`: `{_md_cell(payload.get('auto_import'))}` | `acceptance_granted`: `{_md_cell(payload.get('acceptance_granted'))}` | `production_gate`: `{_md_cell(payload.get('production_gate'))}`",
            "",
            "## Metrics",
            "",
            "| Metric | Value |",
            "|---|---|",
        ]
        for key in (
            "total_records",
            "unique_items",
            "accepted_count",
            "wip_count",
            "rework_count",
            "rework_rate",
            "data_coverage",
            "lead_time_status",
            "lead_time_measurement_valid",
        ):
            lines.append(f"| `{key}` | {_md_cell(metrics.get(key))} |")

        lines.extend(["", "## Stage Counts", ""])
        stage_counts = payload.get("stage_counts") if isinstance(payload.get("stage_counts"), Mapping) else {}
        if stage_counts:
            lines.extend(["| Stage | Count |", "|---|---:|"])
            for stage in sorted(stage_counts):
                lines.append(f"| `{_md_cell(stage)}` | {_md_cell(stage_counts[stage])} |")
        else:
            lines.append("_none_")

        lines.extend(["", "## Top Task Backlog", ""])
        backlog = payload.get("task_backlog_summary")
        if isinstance(backlog, Sequence) and not isinstance(backlog, (str, bytes)) and backlog:
            lines.extend(["| Repo | Task | Blocked | Total | Blockers | Stages |", "|---|---|---:|---:|---|---|"])
            for row in backlog[:10]:
                if not isinstance(row, Mapping):
                    continue
                lines.append(
                    f"| {_md_cell(row.get('repo'))} | `{_md_cell(row.get('task_id'))}` | "
                    f"{_md_cell(row.get('blocked_criteria_count'))} | {_md_cell(row.get('total_criteria'))} | "
                    f"{_md_cell(row.get('blocker_counts'))} | {_md_cell(row.get('stages'))} |"
                )
        else:
            lines.append("_none_")

        lines.extend(["", "## Waiting Summary", ""])
        waiting = payload.get("waiting_summary")
        if isinstance(waiting, Sequence) and not isinstance(waiting, (str, bytes)) and waiting:
            lines.extend(["| Waiting Owner | Waiting Step | Count | Affected Repos |", "|---|---|---:|---|"])
            for row in waiting:
                if not isinstance(row, Mapping):
                    continue
                lines.append(
                    f"| {_md_cell(row.get('waiting_owner'))} | {_md_cell(row.get('waiting_step'))} | "
                    f"{_md_cell(row.get('count'))} | {_md_cell(row.get('affected_repos'))} |"
                )
        else:
            lines.append("_none_")

        lines.extend(["", "## Blocker Summary", ""])
        blockers = payload.get("blocker_summary")
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes)) and blockers:
            lines.extend(["| Blocker | Count | Affected Repos |", "|---|---:|---|"])
            for row in blockers:
                if not isinstance(row, Mapping):
                    continue
                lines.append(
                    f"| `{_md_cell(row.get('blocker'))}` | {_md_cell(row.get('count'))} | "
                    f"{_md_cell(row.get('affected_repos'))} |"
                )
        else:
            lines.append("_none_")

        lines.extend(["", "## Causal Hypotheses", ""])
        hypotheses = payload.get("causal_hypotheses")
        if isinstance(hypotheses, Sequence) and not isinstance(hypotheses, (str, bytes)) and hypotheses:
            for item in hypotheses:
                if isinstance(item, Mapping):
                    lines.append(
                        f"- {_md_cell(item.get('hypothesis'))} (`confirmed`: `{_md_cell(item.get('confirmed'))}`)"
                    )
                else:
                    lines.append(f"- {_md_cell(item)}")
        else:
            lines.append("_none_")

        return "\n".join(lines) + "\n"

    if schema == WINDOW_COMPARISON_SCHEMA:
        lines = [
            f"# Bottleneck Window Comparison: {_md_cell(payload.get('scope_id'))} ({_md_cell(payload.get('release_id'))})",
            "",
            f"- `comparison_digest`: `{_md_cell(payload.get('comparison_digest'))}`",
            f"- `status`: `{_md_cell(payload.get('status'))}`",
            f"- `before_digest`: `{_md_cell(payload.get('before_digest'))}`",
            f"- `after_digest`: `{_md_cell(payload.get('after_digest'))}`",
            f"- `lead_time_status`: `{_md_cell(payload.get('lead_time_status'))}` (`lead_time_measurement_valid`: `{_md_cell(payload.get('lead_time_measurement_valid'))}`)",
            f"- `authority`: `{_md_cell(payload.get('authority'))}` | `execution_allowed`: `{_md_cell(payload.get('execution_allowed'))}` | `auto_import`: `{_md_cell(payload.get('auto_import'))}` | `acceptance_granted`: `{_md_cell(payload.get('acceptance_granted'))}` | `production_gate`: `{_md_cell(payload.get('production_gate'))}`",
            "",
            "## Window Deltas",
            "",
        ]
        deltas = payload.get("deltas") if isinstance(payload.get("deltas"), Mapping) else {}
        if deltas:
            lines.extend(["| Metric | Delta |", "|---|---:|"])
            for key in sorted(deltas):
                lines.append(f"| `{_md_cell(key)}` | {_md_cell(deltas[key])} |")
        else:
            lines.append("_none_")

        lines.extend(["", "## Cohort Summary", ""])
        cohort = payload.get("cohort_summary") if isinstance(payload.get("cohort_summary"), Mapping) else {}
        if cohort:
            lines.extend(["| Field | Value |", "|---|---|"])
            for key in sorted(cohort):
                lines.append(f"| `{_md_cell(key)}` | {_md_cell(cohort[key])} |")
        else:
            lines.append("_none_")

        return "\n".join(lines) + "\n"

    raise ValueError("invalid_report_or_comparison_schema")


def _extract_rows_with_default_observed(
    source: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    keys: tuple[str, ...],
) -> tuple[list[Mapping[str, Any]], str | None]:
    if source is None:
        return [], None
    if isinstance(source, Mapping):
        default_obs = (
            _clean_str(source.get("as_of") or source.get("observed_at") or source.get("observedAt"))
            or None
        )
        for key in keys:
            candidate = source.get(key)
            if isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes)):
                return [row for row in candidate if isinstance(row, Mapping)], default_obs
        nested = source.get("consolidated_result")
        if isinstance(nested, Mapping):
            nested_obs = (
                default_obs
                or _clean_str(nested.get("as_of") or nested.get("observed_at") or nested.get("observedAt"))
                or None
            )
            for key in keys:
                candidate = nested.get(key)
                if isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes)):
                    return [row for row in candidate if isinstance(row, Mapping)], nested_obs
            return [], nested_obs
        return [], default_obs
    if isinstance(source, Sequence) and not isinstance(source, (str, bytes)):
        return [row for row in source if isinstance(row, Mapping)], None
    return [], None


def _split_task_ref(row: Mapping[str, Any]) -> tuple[str | None, str | None]:
    repo = row.get("repo") or row.get("repository")
    task_id = row.get("task_id") or row.get("taskId") or row.get("id")
    task_ref = _clean_str(
        row.get("task_ref")
        or row.get("taskRef")
        or row.get("ticketRef")
        or row.get("ticket_ref")
        or row.get("task")
    )
    if task_ref:
        parts = task_ref.split("/")
        if len(parts) >= 3:
            if not repo:
                repo = "/".join(parts[:2])
            if not task_id:
                task_id = "/".join(parts[2:])
        elif not task_id:
            task_id = task_ref
    return repo, task_id


def _normalize_version(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if type(value) is int:
        return str(value)
    return None


def _normalize_sha256_hex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = _SHA256_HEX_RE.fullmatch(value.strip())
    if not match:
        return None
    return match.group(1)


def _is_valid_positive_version(value: Any) -> bool:
    if type(value) is int:
        return value >= 1
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned == "0":
            return False
        if cleaned.startswith("-") and cleaned[1:].isdigit():
            return False
        if cleaned.isdigit() and int(cleaned) < 1:
            return False
        return True
    return False


def _extract_task_audits_for_join(
    source: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
) -> tuple[bool, list[Mapping[str, Any]]]:
    if not isinstance(source, Mapping):
        return False, []
    candidates: list[Mapping[str, Any]] = [source]
    nested = source.get("consolidated_result")
    if isinstance(nested, Mapping) and not any(
        isinstance(source.get(key), Sequence) and not isinstance(source.get(key), (str, bytes))
        for key in ("rows", "files", "audits", "evaluations")
    ):
        candidates.append(nested)
    for container in candidates:
        evals = container.get("evaluations")
        raw_task_audits = container.get("task_audits")
        if (
            isinstance(evals, Sequence)
            and not isinstance(evals, (str, bytes))
            and len(evals) > 0
            and isinstance(raw_task_audits, Sequence)
            and not isinstance(raw_task_audits, (str, bytes))
        ):
            return True, [row for row in raw_task_audits if isinstance(row, Mapping)]
    return False, []


def _collect_gap_codes(row: Mapping[str, Any]) -> list[str]:
    codes: list[str] = []
    single = _clean_str(row.get("gap_code") or row.get("code")).upper()
    if single:
        codes.append(single)
    for field in ("gap_codes", "gaps"):
        many = row.get(field)
        if isinstance(many, (list, tuple)):
            for item in many:
                cleaned = _clean_str(item).upper()
                if cleaned:
                    codes.append(cleaned)
    return codes


def _map_gap_codes_to_blockers(
    gap_codes: Sequence[str],
    *,
    missing_text_flag: bool = False,
    require_ev_ref: bool = False,
    ev_ref: str = "",
) -> list[str]:
    blockers: list[str] = []

    def _add(name: str) -> None:
        if name not in blockers:
            blockers.append(name)

    if (require_ev_ref and not ev_ref) or any(
        "MISSING-EVIDENCE" in c or "MISSING_REF" in c or "NO_BOUND_EVIDENCE" in c
        for c in gap_codes
    ):
        _add("missing_evidence_ref")
    if any("NO_INDEPENDENT_VERIFIER" in c or "MISSING-VERIFIER" in c for c in gap_codes):
        _add("missing_independent_verifier")
    if missing_text_flag or any("MISSING-TEXT" in c or "TEXT_MISSING" in c for c in gap_codes):
        _add("missing_text")
    if any("CONFLICT" in c or "REGISTER_DIFF" in c or "PROPOSAL_DIFF" in c for c in gap_codes):
        _add("contract_conflict")
    if any("HASH" in c for c in gap_codes):
        _add("hash_mismatch")
    return blockers


def project_bottleneck_records(
    *,
    readback_receipts: Sequence[Mapping[str, Any]] | Mapping[str, Any] = (),
    urg_criterion_gaps: Sequence[Mapping[str, Any]] | Mapping[str, Any] = (),
    urg_file_audits: Sequence[Mapping[str, Any]] | Mapping[str, Any] = (),
    planfile_tasks: Sequence[Mapping[str, Any]] | Mapping[str, Any] = (),
) -> list[dict[str, Any]]:
    """Project Report, URG, and Planfile read-only records into bottleneck_report inputs.

    Never promotes DONE, missing-evidence rows, or VERIFIED file audits to ACCEPTED,
    and rejects secret material fail-closed across all sources.
    """
    rb_rows, rb_as_of = _extract_rows_with_default_observed(readback_receipts, ("receipts",))
    gap_rows, gap_as_of = _extract_rows_with_default_observed(
        urg_criterion_gaps,
        ("rows", "gaps", "evaluations"),
    )
    audit_rows, audit_as_of = _extract_rows_with_default_observed(
        urg_file_audits,
        ("rows", "files", "audits", "evaluations", "task_audits"),
    )
    has_task_audits_join, task_audit_rows = _extract_task_audits_for_join(urg_file_audits)
    pf_rows, pf_as_of = _extract_rows_with_default_observed(planfile_tasks, ("tasks", "rows"))
    _scan_for_secrets(
        {
            "readback_receipts": rb_rows,
            "urg_criterion_gaps": gap_rows,
            "urg_file_audits": audit_rows,
            "urg_task_audits": task_audit_rows,
            "planfile_tasks": pf_rows,
        }
    )

    task_audit_by_ref: dict[str, Mapping[str, Any]] = {}
    task_audit_sig_by_ref: dict[str, tuple[str, str, str]] = {}
    conflicted_task_refs: set[str] = set()
    if has_task_audits_join:
        for ta in task_audit_rows:
            ta_repo, ta_task_id = _split_task_ref(ta)
            ta_ref = _clean_str(ta.get("task_ref") or ta.get("taskRef"))
            if not ta_ref and ta_repo and ta_task_id:
                ta_ref = f"{ta_repo}/{ta_task_id}"
            if not ta_ref:
                continue
            ta_ev = _clean_str(ta.get("evidence_ref") or ta.get("evidenceRef"))
            ta_raw_sha = _clean_str(ta.get("source_hash") or ta.get("sha256") or ta.get("file_sha256"))
            ta_sig = (
                ta_ev,
                _normalize_sha256_hex(ta_raw_sha) or ta_raw_sha,
                _clean_str(ta.get("file_status") or ta.get("status")).upper(),
            )
            if ta_ref in task_audit_sig_by_ref:
                if task_audit_sig_by_ref[ta_ref] != ta_sig:
                    conflicted_task_refs.add(ta_ref)
            else:
                task_audit_by_ref[ta_ref] = ta
                task_audit_sig_by_ref[ta_ref] = ta_sig

    projected: list[dict[str, Any]] = []

    for row in rb_rows:
        repo, task_id = _split_task_ref(row)
        gap_codes = _collect_gap_codes(row)
        rb_blockers = _map_gap_codes_to_blockers(gap_codes)
        projected.append(
            {
                "repo": repo,
                "task_id": task_id,
                "criterion_id": row.get("criterion_id") or row.get("criterionId"),
                "version": _normalize_version(row.get("version") or row.get("head")),
                "uri": row.get("uri"),
                "stage": row.get("stage") or row.get("status") or "UNKNOWN",
                "producer_actor": (
                    row.get("producer_actor")
                    or row.get("actor")
                    or row.get("agentRef")
                    or row.get("agent_ref")
                ),
                "independent_verifier": row.get("independent_verifier") or row.get("verifier"),
                "evidence_ref": row.get("evidence_ref") or row.get("evidenceRef"),
                "source_hash": row.get("source_hash") or row.get("evidenceSha256"),
                "observed_at": (
                    row.get("observed_at")
                    or row.get("observedAt")
                    or row.get("timestamp")
                    or rb_as_of
                ),
                "created_at": row.get("created_at") or row.get("createdAt"),
                "claimed_at": row.get("claimed_at") or row.get("claimedAt"),
                "merged_at": row.get("merged_at") or row.get("mergedAt"),
                "accepted_at": row.get("accepted_at") or row.get("acceptedAt"),
                "active_seconds": row.get("active_seconds"),
                "wait_seconds": row.get("wait_seconds"),
                "blockers": rb_blockers,
            }
        )

    for row in gap_rows:
        repo, task_id = _split_task_ref(row)
        gap_codes = _collect_gap_codes(row)
        ev_ref = _clean_str(row.get("evidence_ref") or row.get("evidenceRef"))
        blockers = _map_gap_codes_to_blockers(
            gap_codes,
            missing_text_flag=row.get("missing_text") is True,
            require_ev_ref=True,
            ev_ref=ev_ref,
        )
        projected.append(
            {
                "repo": repo,
                "task_id": task_id,
                "criterion_id": row.get("criterion_id") or row.get("criterionId"),
                "version": _normalize_version(row.get("version")),
                "stage": "UNKNOWN",
                "producer_actor": row.get("producer_actor") or row.get("actor"),
                "evidence_ref": ev_ref,
                "source_hash": row.get("source_hash") or row.get("textSHA") or row.get("sha256"),
                "observed_at": row.get("observed_at") or row.get("observedAt") or gap_as_of,
                "blockers": blockers,
            }
        )

    for row in audit_rows:
        repo, task_id = _split_task_ref(row)
        gap_codes = _collect_gap_codes(row)
        audit_status = _clean_str(row.get("file_status") or row.get("status")).upper()
        blockers: list[str] = []

        def _add_audit_blocker(name: str) -> None:
            if name not in blockers:
                blockers.append(name)

        if audit_status in {"ABSENT", "MISSING_REF"}:
            stage = "UNKNOWN"
            _add_audit_blocker("missing_evidence_ref")
        elif audit_status == "HASH_MISMATCH":
            stage = "UNKNOWN"
            _add_audit_blocker("hash_mismatch")
        elif audit_status == "NON_JSON":
            stage = "UNKNOWN"
            _add_audit_blocker("missing_data")
        elif audit_status in {"VERIFIED", "VALID_JSON_BOUND", "EVIDENCE_BOUND"}:
            # Verified/bound bytes alone bind evidence; they never grant independent acceptance.
            stage = "EVIDENCE_BOUND"
        else:
            stage = "UNKNOWN"
            blockers = _map_gap_codes_to_blockers(gap_codes)
            if not blockers:
                _add_audit_blocker("missing_data")

        row_ev_ref = _clean_str(row.get("evidence_ref") or row.get("evidenceRef"))
        row_hash = _clean_str(row.get("source_hash") or row.get("sha256") or row.get("file_sha256"))
        out_ev_ref: str | None = row_ev_ref or None
        out_hash: str | None = row_hash or None

        if stage == "EVIDENCE_BOUND":
            ver_norm = _normalize_version(row.get("version"))
            for alt_field in ("criterion_version", "expected_version"):
                if alt_field in row and row.get(alt_field) is not None and ver_norm is not None:
                    alt_norm = _normalize_version(row.get(alt_field))
                    if alt_norm is not None and alt_norm != ver_norm:
                        stage = "UNKNOWN"
                        _add_audit_blocker("version_mismatch")

            if has_task_audits_join:
                row_task_ref = _clean_str(row.get("task_ref") or row.get("taskRef"))
                if not row_task_ref and repo and task_id:
                    row_task_ref = f"{repo}/{task_id}"
                ta = task_audit_by_ref.get(row_task_ref) if row_task_ref else None
                ta_ev_ref = (
                    _clean_str(ta.get("evidence_ref") or ta.get("evidenceRef"))
                    if ta is not None
                    else ""
                )
                ta_hash = (
                    _clean_str(ta.get("source_hash") or ta.get("sha256") or ta.get("file_sha256"))
                    if ta is not None
                    else ""
                )
                joined_ev_ref = row_ev_ref or ta_ev_ref
                joined_hash = row_hash or ta_hash
                out_ev_ref = joined_ev_ref or None
                out_hash = joined_hash or None

                if not _is_valid_positive_version(row.get("version")):
                    stage = "UNKNOWN"
                    _add_audit_blocker("version_mismatch")

                if not row_task_ref:
                    stage = "UNKNOWN"
                    _add_audit_blocker("missing_evidence_ref")
                elif row_task_ref in conflicted_task_refs:
                    stage = "UNKNOWN"
                    _add_audit_blocker("contract_conflict")
                elif ta is None:
                    stage = "UNKNOWN"
                    _add_audit_blocker("missing_evidence_ref")
                else:
                    ta_status = _clean_str(ta.get("file_status") or ta.get("status")).upper()
                    if ta_status not in _BOUND_TASK_AUDIT_STATUSES:
                        stage = "UNKNOWN"
                        _add_audit_blocker(
                            "hash_mismatch" if ta_status == "HASH_MISMATCH" else "missing_evidence_ref"
                        )

                if row_ev_ref and ta_ev_ref and row_ev_ref != ta_ev_ref:
                    stage = "UNKNOWN"
                    _add_audit_blocker("contract_conflict")
                elif not joined_ev_ref:
                    stage = "UNKNOWN"
                    _add_audit_blocker("missing_evidence_ref")

                if row_hash and ta_hash:
                    r_hex = _normalize_sha256_hex(row_hash)
                    t_hex = _normalize_sha256_hex(ta_hash)
                    if r_hex is None or t_hex is None or r_hex != t_hex:
                        stage = "UNKNOWN"
                        _add_audit_blocker("hash_mismatch")
                elif _normalize_sha256_hex(joined_hash) is None:
                    stage = "UNKNOWN"
                    _add_audit_blocker("hash_mismatch")

                if stage == "EVIDENCE_BOUND":
                    out_hash = _normalize_sha256_hex(joined_hash)

        projected.append(
            {
                "repo": repo,
                "task_id": task_id,
                "criterion_id": row.get("criterion_id") or row.get("criterionId"),
                "version": _normalize_version(row.get("version")),
                "stage": stage,
                "producer_actor": row.get("producer_actor") or row.get("actor"),
                "evidence_ref": out_ev_ref,
                "source_hash": out_hash,
                "observed_at": row.get("observed_at") or row.get("observedAt") or audit_as_of,
                "blockers": blockers,
            }
        )

    for row in pf_rows:
        projected.append(
            {
                "repo": row.get("repo") or row.get("repository"),
                "task_id": row.get("task_id") or row.get("taskId") or row.get("id"),
                "criterion_id": row.get("criterion_id") or row.get("criterionId"),
                "version": _normalize_version(row.get("version")),
                "stage": row.get("stage") or row.get("status") or "UNKNOWN",
                "producer_actor": row.get("producer_actor") or row.get("actor"),
                "independent_verifier": row.get("independent_verifier") or row.get("verifier"),
                "evidence_ref": row.get("evidence_ref") or row.get("evidenceRef"),
                "source_hash": row.get("source_hash") or row.get("sha256"),
                "observed_at": row.get("observed_at") or row.get("observedAt") or pf_as_of,
                "created_at": row.get("created_at") or row.get("createdAt"),
                "claimed_at": row.get("claimed_at") or row.get("claimedAt"),
                "merged_at": row.get("merged_at") or row.get("mergedAt"),
                "accepted_at": row.get("accepted_at") or row.get("acceptedAt"),
            }
        )

    return projected
