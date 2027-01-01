"""Generic read-only Planfile-to-Scope reconciliation scanner.

Performs no imports, store writes, GitHub API calls, or receipt synthesis.
All outputs carry ``authority=False`` and keep incomplete/stale evidence on ``HOLD``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

UTC = dt.timezone.utc
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
CANONICAL_MARKER_RE = re.compile(r"^Canonical Scope ID:\s*([^\s]+)\s*$", re.MULTILINE)
DEFAULT_TICKET_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
PLF_ID_RE = re.compile(r"^PLF-[0-9]+$")

DEFAULT_MAX_YAML_BYTES = 32_000_000
VALID_LOCAL_STATUSES = frozenset(
    {"open", "in_progress", "review", "blocked", "done", "canceled", "cancelled", "failed"}
)
TERMINAL_LOCAL_STATUSES = frozenset({"done", "canceled", "cancelled"})
_RECEIPT_OP_MAP = {
    "create": "created",
    "created": "created",
    "link": "linked",
    "linked": "linked",
    "update": "updated",
    "updated": "updated",
    "unchanged": "unchanged",
}
_MARKER_BYTE_HINTS = (
    b"Canonical Scope ID:",
    b"scope_id:",
    b"proposal_id:",
    b"dedupe_key:",
    b"dedupe:scope:",
)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_timestamp(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def is_fresh_timestamp(value: Any, now: dt.datetime, max_age_seconds: int) -> bool:
    if not isinstance(value, str):
        return False
    try:
        age = now - parse_timestamp(value)
        return dt.timedelta(0) <= age <= dt.timedelta(seconds=max_age_seconds)
    except (ValueError, TypeError, OverflowError):
        return False


def is_safe_repo(repo: Any) -> bool:
    return (
        isinstance(repo, str)
        and bool(REPO_RE.fullmatch(repo))
        and all(part not in (".", "..") for part in repo.split("/"))
    )


def is_valid_ticket_id(
    ticket_id: Any,
    *,
    allowed_legacy_prefixes: frozenset[str] | None = None,
) -> tuple[bool, bool]:
    """Return ``(valid, is_legacy_non_plf)`` without widening malformed IDs."""
    if not isinstance(ticket_id, str):
        return False, False
    if PLF_ID_RE.fullmatch(ticket_id):
        return True, False
    if not DEFAULT_TICKET_ID_RE.fullmatch(ticket_id):
        return False, False
    prefix = ticket_id.split("-", 1)[0]
    if allowed_legacy_prefixes is not None and prefix not in allowed_legacy_prefixes:
        return False, False
    return True, True


def iter_tickets(doc: Any) -> Iterable[dict[str, Any]]:
    """Yield ticket dicts from list, ``tickets`` dict, or ``sprint.tickets`` dict layouts."""
    if isinstance(doc, list):
        for item in doc:
            if isinstance(item, dict):
                yield item
        return
    if not isinstance(doc, dict):
        return
    sprint = doc.get("sprint")
    if isinstance(sprint, dict):
        yield from iter_tickets(sprint)
    tickets = doc.get("tickets")
    if isinstance(tickets, list):
        for item in tickets:
            if isinstance(item, dict):
                yield item
    elif isinstance(tickets, dict):
        for item in tickets.values():
            if isinstance(item, dict):
                yield item


def extract_scope_markers(ticket: Mapping[str, Any]) -> tuple[dict[str, str], bool]:
    """Extract ``{scope_id: marker_source}`` and conflict flag from exact fields only.

    Explicit fields take precedence over ``dedupe:scope:<id>`` labels. Never infers
    a scope ID from titles or free prose.
    """
    explicit: set[str] = set(CANONICAL_MARKER_RE.findall(str(ticket.get("description", ""))))
    for key in ("scope_id", "proposal_id"):
        val = ticket.get(key)
        if isinstance(val, str) and val.strip():
            explicit.add(val.strip())
    dedupe_key = ticket.get("dedupe_key")
    if isinstance(dedupe_key, str) and dedupe_key.startswith("scope:"):
        sid = dedupe_key[len("scope:") :].strip()
        if sid:
            explicit.add(sid)

    label_ids: set[str] = set()
    labels = ticket.get("labels")
    if isinstance(labels, list):
        for label in labels:
            if isinstance(label, str) and label.startswith("dedupe:scope:"):
                sid = label[len("dedupe:scope:") :].strip()
                if sid:
                    label_ids.add(sid)

    markers: dict[str, str] = {sid: "explicit" for sid in sorted(explicit)}
    for sid in sorted(label_ids - explicit):
        markers[sid] = "label:dedupe:scope"

    conflict = len(explicit | label_ids) > 1
    return markers, conflict


def _extract_sync_state(store: pathlib.Path, yaml_mod: Any) -> dict[str, int]:
    """Read ``ticket_map`` from ``.planfile/sync/github.state.yaml`` without mutating."""
    state_path = store / "sync" / "github.state.yaml"
    if not state_path.is_file() or state_path.is_symlink():
        return {}
    if not state_path.resolve().is_relative_to(store):
        return {}
    try:
        doc = yaml_mod.safe_load(state_path.read_bytes())
    except (OSError, ValueError, yaml_mod.YAMLError):
        return {}
    if not isinstance(doc, dict):
        return {}
    raw_map = doc.get("ticket_map")
    if not isinstance(raw_map, dict):
        return {}
    result: dict[str, int] = {}
    for key, val in raw_map.items():
        if isinstance(val, bool):
            continue
        if isinstance(val, int) and val > 0:
            result[str(key)] = val
        elif isinstance(val, str) and val.isdigit() and int(val) > 0:
            result[str(key)] = int(val)
    return result


def _extract_receipts(store: pathlib.Path) -> dict[str, dict[str, Any]]:
    """Read latest succeeded receipt metadata per ticket from ``github.receipts.jsonl``.

    Never fabricates missing timestamps or digests.
    """
    rc_path = store / "sync" / "github.receipts.jsonl"
    if not rc_path.is_file() or rc_path.is_symlink():
        return {}
    if not rc_path.resolve().is_relative_to(store):
        return {}
    latest: dict[str, dict[str, Any]] = {}
    try:
        raw_text = rc_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for line in raw_text.splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("outcome") != "succeeded":
            continue
        ticket_id = rec.get("ticket_id")
        if not isinstance(ticket_id, str) or not ticket_id:
            idem = str(rec.get("idempotency_key", ""))
            parts = idem.split(":")
            ticket_id = parts[2] if len(parts) >= 3 else ""
        if not ticket_id:
            continue
        raw_op = rec.get("operation")
        op = _RECEIPT_OP_MAP.get(raw_op, "UNKNOWN") if isinstance(raw_op, str) else "UNKNOWN"
        observed = rec.get("recorded_at") or rec.get("observed_at")
        latest[ticket_id] = {
            "sync_receipt_sha256": sha256_hex(line.encode("utf-8")),
            "sync_observed_at": observed if isinstance(observed, str) else None,
            "operation": op,
        }
    return latest


def _raw_contains_marker_hint(raw: bytes) -> bool:
    return any(hint in raw for hint in _MARKER_BYTE_HINTS)


def _issue_from_ticket(ticket: Mapping[str, Any], ticket_map: Mapping[str, int]) -> int | None:
    sync_cfg = ticket.get("sync")
    gh = sync_cfg.get("github") if isinstance(sync_cfg, dict) else None
    if isinstance(gh, dict):
        num = gh.get("issue_number", gh.get("number"))
        if not isinstance(num, bool) and isinstance(num, int) and num > 0:
            return num
    tid = str(ticket.get("id", ""))
    mapped = ticket_map.get(tid)
    return mapped if isinstance(mapped, int) and mapped > 0 else None


def scan_local(
    repos_root: str | pathlib.Path,
    expected: Sequence[Mapping[str, Any]],
    aliases: Mapping[str, str],
    *,
    max_yaml_bytes: int = DEFAULT_MAX_YAML_BYTES,
    now: dt.datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Scan local per-repo ``.planfile`` sprint YAMLs and sync ledgers read-only."""
    try:
        import yaml
    except ImportError:
        return [], {
            "status": "NOT_RUN",
            "reason": "PyYAML unavailable; supply an explicit local export.",
        }

    root = pathlib.Path(repos_root).resolve()
    observed_iso = (now or dt.datetime.now(UTC)).isoformat()
    expected_ids = {str(item["id"]) for item in expected}
    repos = sorted(
        {
            aliases.get(str(item["repo"]), str(item["repo"]))
            for item in expected
            if item.get("kind") == "planfile"
        }
    )

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    skipped_no_marker = 0
    oversized_files: list[str] = []
    stores_seen = 0

    for repo in repos:
        if not is_safe_repo(repo):
            continue
        store = (root / repo / ".planfile").resolve()
        if not store.is_relative_to(root) or not store.is_dir():
            continue
        stores_seen += 1
        ticket_map = _extract_sync_state(store, yaml)
        receipts = _extract_receipts(store)
        sprints_dir = store / "sprints"
        if not sprints_dir.is_dir():
            continue
        for path in sorted(sprints_dir.glob("**/*.yaml")):
            rel = str(path.relative_to(root))
            if path.is_symlink() or not path.resolve().is_relative_to(store):
                errors.append(rel)
                continue
            try:
                size = path.stat().st_size
                if size > max_yaml_bytes:
                    oversized_files.append(rel)
                    errors.append(rel)
                    continue
                raw = path.read_bytes()
            except OSError:
                errors.append(rel)
                continue
            if not _raw_contains_marker_hint(raw):
                skipped_no_marker += 1
                continue
            try:
                doc = yaml.safe_load(raw)
            except (ValueError, yaml.YAMLError):
                errors.append(rel)
                continue
            src_sha = sha256_hex(raw)
            for ticket in iter_tickets(doc):
                markers, conflict = extract_scope_markers(ticket)
                if not markers:
                    continue
                tid = ticket.get("id")
                issue_num = _issue_from_ticket(ticket, ticket_map)
                rc = receipts.get(str(tid)) if tid is not None else None
                for sid, marker_source in markers.items():
                    if sid not in expected_ids:
                        continue
                    rows.append(
                        {
                            "scope_id": sid,
                            "repo": repo,
                            "plf_id": tid,
                            "status": ticket.get("status"),
                            "github_issue": issue_num,
                            "source_sha256": src_sha,
                            "source_ref": rel,
                            "observed_at": observed_iso,
                            "sync_receipt_sha256": rc["sync_receipt_sha256"] if rc else None,
                            "sync_observed_at": rc["sync_observed_at"] if rc else None,
                            "operation": rc["operation"] if rc else "UNKNOWN",
                            "marker_source": marker_source,
                            "marker_conflict": conflict,
                            "source": "LOCAL_YAML_OBSERVATION",
                        }
                    )

    return rows, {
        "status": "OBSERVATION_ONLY",
        "stores_seen": stores_seen,
        "skipped_no_marker": skipped_no_marker,
        "oversized_files": oversized_files,
        "errors": errors,
        "note": "Read-only YAML/ledger observation; missing row is UNKNOWN.",
    }


def reconcile(
    expected: Sequence[Mapping[str, Any]],
    aliases: Mapping[str, str],
    local: Sequence[Mapping[str, Any]],
    remote: Sequence[Mapping[str, Any]],
    now: dt.datetime,
    max_age_seconds: int = 3600,
    *,
    allowed_legacy_prefixes: frozenset[str] | None = None,
) -> tuple[list[dict[str, Any]], list[Any]]:
    """Reconcile declared local/remote records without weakening HOLD or freshness gates."""
    expected_ids = {str(e["id"]) for e in expected}
    if len(expected_ids) != len(expected):
        raise ValueError("duplicate scope IDs in expected set")

    local_by: dict[str, list[Mapping[str, Any]]] = {}
    remote_by: dict[str, list[Mapping[str, Any]]] = {}
    unexpected: list[Any] = []
    for row, dest in [(x, local_by) for x in local] + [(x, remote_by) for x in remote]:
        sid = row.get("scope_id")
        if sid not in expected_ids:
            unexpected.append(sid)
            continue
        dest.setdefault(str(sid), []).append(row)

    results: list[dict[str, Any]] = []
    claimed: dict[tuple[str, str], list[dict[str, Any]]] = {}
    remote_claimed: dict[tuple[str, int], list[dict[str, Any]]] = {}

    for entry in expected:
        sid = str(entry["id"])
        repo = aliases.get(str(entry["repo"]), str(entry["repo"]))
        ls = local_by.get(sid, [])
        rs = remote_by.get(sid, [])
        row: dict[str, Any] = {
            "scope_id": sid,
            "canonical_repo": entry["repo"],
            "resolved_repo": repo,
            "disposition": entry["disposition"],
            "local": "UNKNOWN",
            "remote": "UNKNOWN",
            "plf_id": None,
            "github_issue": None,
            "local_observation_count": len(ls),
            "remote_observation_count": len(rs),
            "result": "HOLD",
            "reason": None,
        }
        if entry["disposition"] != "CANONICAL_LINKED":
            row.update(
                result="ADVISORY_HOLD" if entry.get("kind") == "planfile" else "CANDIDATE_HOLD",
                reason="NOT_IN_CANONICAL_EXECUTION_SET",
            )
            results.append(row)
            continue
        if len(ls) != 1:
            row["reason"] = "LOCAL_DUPLICATE" if ls else "LOCAL_NOT_OBSERVED"
            results.append(row)
            continue

        loc = ls[0]
        pid = loc.get("plf_id")
        row["plf_id"] = pid
        if "marker_source" in loc:
            row["marker_source"] = loc["marker_source"]
        id_ok, is_legacy = is_valid_ticket_id(
            pid, allowed_legacy_prefixes=allowed_legacy_prefixes
        )
        if (
            loc.get("repo") != repo
            or loc.get("marker_conflict")
            or not id_ok
            or not SHA256_RE.fullmatch(str(loc.get("source_sha256", "")))
            or not is_fresh_timestamp(loc.get("observed_at"), now, max_age_seconds)
            or loc.get("status") not in VALID_LOCAL_STATUSES
        ):
            row["reason"] = "LOCAL_IDENTITY_OR_FRESHNESS_UNVERIFIED"
            results.append(row)
            continue

        row["local"] = "OBSERVED"
        row["local_status"] = loc["status"]
        row["local_digest"] = loc["source_sha256"]
        row["legacy_ticket_id"] = is_legacy
        claimed.setdefault((repo, str(pid)), []).append(row)

        issue = loc.get("github_issue")
        row["github_issue"] = issue
        if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:
            row["reason"] = "LOCAL_ROUTE_MISSING"
            results.append(row)
            continue
        if len(rs) != 1:
            row["reason"] = "REMOTE_DUPLICATE" if rs else "REMOTE_NOT_OBSERVED"
            results.append(row)
            continue

        rem = rs[0]
        remote_claimed.setdefault((repo, issue), []).append(row)
        expected_url = f"https://github.com/{repo}/issues/{issue}"
        if (
            rem.get("repo") != repo
            or type(rem.get("issue")) is not int
            or rem["issue"] != issue
            or rem.get("plf_id") != pid
            or rem.get("url") != expected_url
            or not SHA256_RE.fullmatch(str(rem.get("source_sha256", "")))
            or not is_fresh_timestamp(rem.get("observed_at"), now, max_age_seconds)
            or rem.get("state") not in ("open", "closed")
        ):
            row["reason"] = "REMOTE_IDENTITY_OR_FRESHNESS_UNVERIFIED"
            results.append(row)
            continue

        row["remote"] = "OBSERVED"
        row["remote_state"] = rem["state"]
        row["remote_digest"] = rem["source_sha256"]
        row["github_url"] = rem["url"]
        if (loc["status"] in TERMINAL_LOCAL_STATUSES) != (rem["state"] == "closed"):
            row["reason"] = "STATUS_CONFLICT"
            results.append(row)
            continue
        if (
            loc.get("sync_receipt_sha256") is None
            or not SHA256_RE.fullmatch(str(loc.get("sync_receipt_sha256", "")))
            or not is_fresh_timestamp(loc.get("sync_observed_at"), now, max_age_seconds)
        ):
            row["reason"] = "SYNC_RECEIPT_MISSING_OR_STALE"
            results.append(row)
            continue

        op = loc.get("operation")
        row.update(
            result="BOUND_DECLARED_EVIDENCE",
            reason="MATCH",
            sync_receipt_sha256=loc["sync_receipt_sha256"],
            reported_operation=op if op in ("created", "linked", "updated", "unchanged") else "UNKNOWN",
        )
        results.append(row)

    for group in list(claimed.values()) + list(remote_claimed.values()):
        if len(group) > 1:
            for item in group:
                item.update(result="HOLD", reason="CROSS_SCOPE_COLLISION")

    return results, unexpected
