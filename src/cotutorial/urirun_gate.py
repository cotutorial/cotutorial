"""Deterministic urirun Acceptance Gate, DecisionLoop evaluator, and opt-in UrtLogStore live mirror."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from cotutorial import redact_secrets
from cotutorial.models import Tutorial

DECISION_LOOP_SCHEMA = "urirun.decision-loop.v1"
ALLOWED_ACTION_SCHEMES = frozenset(
    {"vm", "browser", "kvm", "shell", "proc", "subactor", "org", "plesk", "secret", "human", "sensor", "trigger"}
)
_SECRET_VALUE_KEYS = frozenset({"password", "otp", "totp", "secret_value", "api_key", "private_key", "passphrase", "raw_secret", "token_value"})
_SECRET_PATTERN = re.compile(r"(sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|oqllm_live_[A-Za-z0-9]{8,}|BEGIN [A-Z ]*PRIVATE KEY)")


def _find_secret_violation(payload: Dict[str, Any]) -> Optional[str]:
    for k, v in payload.items():
        if str(k).strip().lower() in _SECRET_VALUE_KEYS and str(v or "").strip():
            return f"Forbidden secret field `{k}` in URI action payload; must route through Lockerless."
        raw = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v or "")
        if _SECRET_PATTERN.search(raw):
            return f"Secret-like literal detected in URI action payload key `{k}`; redact or route via Lockerless."
    return None


def evaluate_urirun_acceptance(tut: Tutorial) -> Dict[str, Any]:
    """Deterministic `router://host/plan/query/accept` acceptance gate over a Tutorial's step URI actions."""
    violations: List[Dict[str, Any]] = []
    flow_steps: List[Dict[str, Any]] = []

    for step in tut.steps:
        for idx, action in enumerate(step.actions):
            uri = str(action.get("uri") or "").strip()
            payload = dict(action.get("payload") or {})
            parsed = urllib.parse.urlsplit(uri)
            scheme = parsed.scheme.lower()
            host = parsed.netloc.lower()

            if not scheme or not host or scheme not in ALLOWED_ACTION_SCHEMES:
                violations.append(
                    {
                        "step_id": step.id,
                        "action_index": idx,
                        "uri": uri,
                        "code": "UNROUTABLE_OR_DISALLOWED_URI",
                        "message": f"URI `{uri}` has disallowed or incomplete scheme `{scheme or 'none'}`.",
                    }
                )
                continue

            if sec_msg := _find_secret_violation(payload):
                violations.append(
                    {
                        "step_id": step.id,
                        "action_index": idx,
                        "uri": uri,
                        "code": "SECRET_PLANE_VIOLATION",
                        "message": sec_msg,
                    }
                )
                continue

            if step.kind == "read" and scheme in {"shell", "proc"} and not step.requires_grant:
                violations.append(
                    {
                        "step_id": step.id,
                        "action_index": idx,
                        "uri": uri,
                        "code": "MUTATING_EFFECT_ON_READ_STEP",
                        "message": f"Read-only step `{step.id}` cannot execute `{uri}` without `requires_grant: true`.",
                    }
                )
                continue

            flow_steps.append(
                {
                    "id": f"{step.id}#action-{idx + 1}",
                    "uri": uri,
                    "payload": json.loads(redact_secrets(json.dumps(payload, ensure_ascii=False))),
                }
            )

    accepted = len(violations) == 0
    return {
        "schema": DECISION_LOOP_SCHEMA,
        "accepted": accepted,
        "violations": violations,
        "intent": {
            "id": tut.id,
            "title": tut.title,
            "plan_hash": tut.plan_hash,
        },
        "flow": {
            "task": {"id": tut.id},
            "steps": flow_steps,
        },
        "execution": {
            "status": "ready" if accepted else "blocked",
        },
        "nextIntent": (
            {
                "id": "execute-uribus-flow",
                "uri": f"proc://cotutorial/run/{tut.id}",
                "automatic": True,
                "status": "ready",
            }
            if accepted
            else {
                "id": "repair-uri-chain",
                "uri": "urifix://host/chain/command/repair",
                "automatic": False,
                "status": "needs-input",
            }
        ),
    }


def _spool_records_jsonl(target_dir: Path, records: List[Dict[str, Any]], *, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Append deduplicated uritime.urtlog.record/v2 rows to a companion JSONL spool.

    Never writes directly to `events.jsonl` because `UrtLogStore` maintains a
    hash chain across SQLite and `events.jsonl`.
    """
    spool_path = target_dir / "cotutorial-uribus-spool.jsonl"
    existing_ids: set[str] = set()
    if spool_path.is_file():
        for raw_line in spool_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                eid = str(json.loads(line).get("event_id") or "").strip()
                if eid:
                    existing_ids.add(eid)
            except Exception:
                continue

    mirrored = 0
    skipped = 0
    with spool_path.open("a", encoding="utf-8") as fh:
        for row in records:
            eid = str(row.get("event_id") or "").strip()
            if eid and eid in existing_ids:
                skipped += 1
                continue
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            if eid:
                existing_ids.add(eid)
            mirrored += 1

    out: Dict[str, Any] = {
        "mirrored": mirrored,
        "skipped": skipped,
        "total": len(records),
        "mode": "jsonl_spool_fallback",
        "spool_path": str(spool_path),
        "state_dir": str(target_dir),
    }
    if extra:
        out.update(extra)
    return out


def mirror_records_to_urtlog(
    records: List[Dict[str, Any]],
    *,
    state_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Opt-in live mirror of `uritime.urtlog.record/v2` records into `urtlog`.

    Uses three tiers: (1) direct `urtlog.UrtLogStore`, (2) `urtlog` CLI bridge
    (`urtlog --state <dir> append-dsl <dsl>`), and (3) zero-dependency JSONL
    spool (`cotutorial-uribus-spool.jsonl`) without corrupting `events.jsonl`.
    """
    raw_dir = str(state_dir) if state_dir is not None else os.environ.get("URTLOG_STATE_DIR", "").strip()
    if not raw_dir:
        return {"mirrored": 0, "skipped": 0, "reason": "no_urtlog_state_dir"}

    target_dir = Path(raw_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)

    try:
        from urtlog import UrtEventRecord, UrtLogStore
    except ImportError:
        urtlog_bin = os.environ.get("URTLOG_BIN", "").strip() or (shutil.which("urtlog") or "")
        if urtlog_bin:
            mirrored = 0
            skipped = 0
            cli_failed = False
            cli_error = ""
            remaining: List[Dict[str, Any]] = []
            for row in records:
                dsl = str(row.get("dsl") or "").strip()
                if not dsl:
                    skipped += 1
                    continue
                if cli_failed:
                    remaining.append(row)
                    continue
                try:
                    proc = subprocess.run(
                        [urtlog_bin, "--state", str(target_dir), "append-dsl", dsl],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    if proc.returncode == 0:
                        parsed = json.loads(proc.stdout) if proc.stdout.strip() else {}
                        if parsed.get("inserted", True):
                            mirrored += 1
                        else:
                            skipped += 1
                    else:
                        cli_failed = True
                        cli_error = redact_secrets((proc.stderr or proc.stdout or f"rc={proc.returncode}").strip())[:180]
                        remaining.append(row)
                except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                    cli_failed = True
                    cli_error = redact_secrets(str(exc))[:180]
                    remaining.append(row)

            if not cli_failed:
                return {
                    "mirrored": mirrored,
                    "skipped": skipped,
                    "total": len(records),
                    "mode": "urtlog_cli_bridge",
                    "state_dir": str(target_dir),
                }
            spool_res = _spool_records_jsonl(target_dir, remaining, extra={"cli_fallback_error": cli_error})
            spool_res["mirrored"] += mirrored
            spool_res["skipped"] += skipped
            spool_res["total"] = len(records)
            return spool_res

        return _spool_records_jsonl(target_dir, records)

    mirrored = 0
    skipped = 0
    store = UrtLogStore(target_dir)
    try:
        for row in records:
            rec = UrtEventRecord.from_dict(row)
            if store.get_record(rec.event_id) is None:
                store.append(rec)
                mirrored += 1
            else:
                skipped += 1
    finally:
        store.close()
    return {
        "mirrored": mirrored,
        "skipped": skipped,
        "total": len(records),
        "mode": "python_store",
        "state_dir": str(target_dir),
    }
