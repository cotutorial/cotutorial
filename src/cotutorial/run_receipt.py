"""Run receipts for governance consumption — ``cotutorial.run-receipt/v1``.

A receipt records what a run actually proved: the plan digest, every step outcome and
the probe that produced it. It is **evidence, not approval**: this module deliberately
emits ``signature: null`` because per-identity signing is not implemented yet, and the
field says so instead of pretending otherwise.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

RECEIPT_SCHEMA = "cotutorial.run-receipt/v1"
ACTOR_ENV = "COTUTORIAL_RECEIPT_ACTOR"


def _canonical(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def actor_identity() -> Optional[str]:
    """Return the declared receipt actor, or None when the run is unauthenticated."""
    value = os.environ.get(ACTOR_ENV, "").strip()
    return value or None


def build_run_receipt(tutorial: Any, run: Any, *, actor: Optional[str] = None) -> Dict[str, Any]:
    """Build a deterministic receipt for one finished or paused run."""
    steps = []
    for step in tutorial.steps:
        result = (run.step_results or {}).get(step.id) or {}
        probe = step.probe if isinstance(step.probe, dict) else {}
        executed = [
            {
                "command": entry.get("command"),
                "exit": entry.get("exit"),
                "stdoutSha256": entry.get("stdoutSha256"),
            }
            for entry in (result.get("commands") or [])
            if isinstance(entry, dict)
        ]
        steps.append(
            {
                "id": step.id,
                "actor": step.actor,
                "kind": step.kind,
                "probe": probe.get("type"),
                "outcome": str(result.get("status") or step.status),
                "message": result.get("message"),
                "probeStatus": (result.get("probe") or {}).get("status") if isinstance(result.get("probe"), dict) else None,
                # Executed commands are carried as evidence: command text, exit status and the
                # digest of stdout. Raw stdout is deliberately absent so a receipt can be shared
                # without leaking whatever a command happened to print.
                "commands": executed or None,
            }
        )
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "tutorialId": tutorial.id,
        "runId": run.run_id,
        "planSha256": run.plan_hash,
        "overallStatus": run.overall_status,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "actor": {"identity": actor or actor_identity(), "source": ACTOR_ENV if (actor or actor_identity()) else "unset"},
        "steps": steps,
        "signature": None,
        "signatureNote": "unsigned receipt: evidence only, never approval",
    }
    receipt["digest"] = "sha256:" + hashlib.sha256(_canonical(receipt)).hexdigest()
    return receipt


def verify_run_receipt(path: str | Path) -> Dict[str, Any]:
    """Re-derive a receipt's own digest and structure without trusting the emitter.

    `ok` means the body still matches its digest, the schema is the known one, and every step
    entry carries the fields a consumer needs. It never means approval: an unsigned receipt is
    the expected case, and a receipt that *claims* a signature is reported as unverifiable here
    rather than believed.
    """
    target = Path(path).expanduser()
    report: Dict[str, Any] = {
        "schema": "cotutorial.run-receipt-verification/v1",
        "path": str(target),
        "digestMatches": False,
        "schemaMatches": False,
        "steps": 0,
        "actor": None,
        "errors": [],
        "note": "integrity and structure only; this is never approval",
    }
    errors = report["errors"]
    if target.is_symlink():
        errors.append("receipt path is a symlink")
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"unreadable receipt: {type(exc).__name__}")
        report["ok"] = False
        return report
    if not isinstance(doc, dict):
        errors.append("receipt body is not an object")
        report["ok"] = False
        return report

    body = {key: value for key, value in doc.items() if key != "digest"}
    declared = str(doc.get("digest") or "")
    recomputed = "sha256:" + hashlib.sha256(_canonical(body)).hexdigest()
    report["declaredDigest"] = declared
    report["recomputedDigest"] = recomputed
    report["digestMatches"] = declared == recomputed
    if not report["digestMatches"]:
        errors.append("digest mismatch: the receipt body does not match its declared digest")
    report["schemaMatches"] = doc.get("schema") == RECEIPT_SCHEMA
    if not report["schemaMatches"]:
        errors.append(f"unexpected schema: {doc.get('schema')!r}")
    actor = doc.get("actor")
    report["actor"] = actor.get("identity") if isinstance(actor, dict) else None

    steps = doc.get("steps")
    if not isinstance(steps, list):
        errors.append("steps must be a list")
    else:
        report["steps"] = len(steps)
        for index, entry in enumerate(steps):
            if not isinstance(entry, dict):
                errors.append(f"step {index} is not an object")
                continue
            missing = [key for key in ("id", "actor", "kind", "outcome") if not entry.get(key)]
            if missing:
                errors.append(f"step {index} missing {', '.join(missing)}")
    if doc.get("signature") is not None:
        errors.append("receipt claims a signature; this verifier does not validate signatures")

    report["ok"] = not errors
    return report


def write_run_receipt(path: str | Path, receipt: Dict[str, Any]) -> Path:
    """Write the receipt as JSON, refusing to follow a symlink."""
    target = Path(path).expanduser()
    if target.is_symlink():
        raise ValueError(f"receipt path must not be a symlink: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
