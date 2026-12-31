"""Run receipts for governance consumption — ``cotutorial.run-receipt/v1``.

A receipt records what a run actually proved: the plan digest, every step outcome and
the probe that produced it. It is **evidence, not approval**: when no actor identity is
available the receipt says so (``actor.identity: null``, ``signature: null``), and when
a PersonAuth session is stored the digest carries an HMAC-SHA256 signature keyed by that
session token so a later verifier on the same host can tell the receipt apart from one
somebody edited or scripted to look authorised. A signature never turns evidence into
approval.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

RECEIPT_SCHEMA = "cotutorial.run-receipt/v1"
ACTOR_ENV = "COTUTORIAL_RECEIPT_ACTOR"
SIGNATURE_ALG = "hmac-sha256"


def _canonical(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def receipt_digest(doc: Dict[str, Any]) -> str:
    """Hash the unsigned receipt body without consulting identity or session state."""
    body = {key: value for key, value in doc.items() if key != "digest"}
    if "signature" in body:
        body["signature"] = None
    return "sha256:" + hashlib.sha256(_canonical(body)).hexdigest()


def _personauth_session() -> Optional[Dict[str, Any]]:
    """Return stored PersonAuth credentials without contacting the issuer.

    Reading the session is deliberately offline: writing a receipt must not depend on
    the identity provider being reachable, and an expired or revoked token simply makes
    the signature unverifiable later rather than failing the run.
    """
    try:
        from cotutorial.auth import DEFAULT_ISSUER, derive_principal, load_credentials
    except Exception:
        return None
    creds = load_credentials()
    if not creds or not str(creds.get("access_token") or "").strip():
        return None
    principal = str(creds.get("principal") or "").strip()
    if not principal and creds.get("sub"):
        principal = derive_principal(str(creds.get("issuer") or DEFAULT_ISSUER), str(creds["sub"]))
    if not principal:
        return None
    return {"principal": principal, "access_token": str(creds["access_token"]), "sub": creds.get("sub")}


def _resolve_actor(actor: Optional[str]) -> Dict[str, Any]:
    """Return ``{"identity": ..., "source": ...}`` preferring an explicit actor."""
    if actor:
        return {"identity": actor, "source": ACTOR_ENV}
    declared = os.environ.get(ACTOR_ENV, "").strip()
    if declared:
        return {"identity": declared, "source": ACTOR_ENV}
    session = _personauth_session()
    if session:
        return {"identity": session["principal"], "source": "personauth"}
    return {"identity": None, "source": "unset"}


def actor_identity() -> Optional[str]:
    """Return the declared receipt actor, falling back to the PersonAuth principal."""
    return _resolve_actor(None)["identity"]


def _sign_digest(access_token: str, digest: str) -> str:
    return hmac.new(access_token.encode("utf-8"), digest.encode("utf-8"), hashlib.sha256).hexdigest()


def _probe_evidence(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the digests of the output a read probe judged, or None when it recorded none.

    The runner hashes the complete output but stores only its beginning, so the digest is the
    one value that ties a receipt to what the probe really printed.
    """
    nested = result.get("probe")
    source = nested if isinstance(nested, dict) else result
    if not source.get("stdoutSha256"):
        return None
    evidence = {"exit": source.get("exit"), "stdoutSha256": source["stdoutSha256"]}
    if source.get("stderrSha256"):
        evidence["stderrSha256"] = source["stderrSha256"]
    if source.get("artifacts"):
        evidence["artifacts"] = [{key: item.get(key) for key in ("path", "bytes", "sha256")} for item in source["artifacts"]]
    return evidence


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
                # Same rule for a read probe: its exit status and output digests, never the output.
                "probeEvidence": _probe_evidence(result),
            }
        )
    session = _personauth_session()
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "tutorialId": tutorial.id,
        "runId": run.run_id,
        "planSha256": run.plan_hash,
        "overallStatus": run.overall_status,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "actor": _resolve_actor(actor),
        "steps": steps,
        "signature": None,
        "signatureNote": (
            "signed with the stored PersonAuth session: evidence only, never approval"
            if session
            else "unsigned receipt: evidence only, never approval"
        ),
    }
    # The digest covers the receipt body with ``signature`` still null, so the unsigned
    # body is what a verifier hashes; the signature then authenticates that digest.
    receipt["digest"] = receipt_digest(receipt)
    if session:
        receipt["signature"] = {
            "alg": SIGNATURE_ALG,
            "keyId": session["principal"],
            "value": _sign_digest(session["access_token"], receipt["digest"]),
        }
    return receipt


def _step_evidence(steps: Any, step_id: str) -> Dict[str, Any]:
    """Return the evidence of one step, or an empty mapping when the id is absent or repeated."""
    entries = [e for e in steps if isinstance(e, dict) and e.get("id") == step_id] if isinstance(steps, list) else []
    # A repeated id would let the caller's file match whichever entry suits it.
    evidence = entries[0].get("probeEvidence") if len(entries) == 1 else None
    return evidence if isinstance(evidence, dict) else {}


def _file_matches(path: str | Path, bound: str, label: str, errors: List[str]) -> bool:
    """Compare one file with a bound digest and explain a difference."""
    try:
        actual = hashlib.sha256(Path(path).expanduser().read_bytes()).hexdigest()
    except OSError as exc:
        errors.append(f"unreadable {label}: {type(exc).__name__}")
        return False
    if actual != bound:
        errors.append(f"{label} does not match the digest bound in the receipt")
    return actual == bound


def _check_step_outputs(steps: Any, step_outputs: Mapping[str, str | Path], errors: List[str]) -> Dict[str, bool]:
    """Compare saved probe outputs with the digests bound in the receipt, failing closed."""
    matches: Dict[str, bool] = {}
    for step_id, output in step_outputs.items():
        bound = _step_evidence(steps, step_id).get("stdoutSha256")
        if not bound:
            errors.append(f"step {step_id} has no bound output digest")
        matches[step_id] = bool(bound) and _file_matches(output, bound, f"output for step {step_id}", errors)
    return matches


def _check_step_artifacts(
    steps: Any, step_artifacts: Mapping[str, Mapping[str, str | Path]], errors: List[str]
) -> Dict[str, Dict[str, bool]]:
    """Compare files with the artifact digests bound under their declared paths, failing closed."""
    matches: Dict[str, Dict[str, bool]] = {}
    for step_id, files in step_artifacts.items():
        declared = _step_evidence(steps, step_id).get("artifacts")
        rows = [row for row in declared if isinstance(row, dict)] if isinstance(declared, list) else []
        matches[step_id] = {}
        for name, path in files.items():
            digests = [row.get("sha256") for row in rows if row.get("path") == name]
            bound = digests[0] if len(digests) == 1 else None
            if not bound:
                errors.append(f"step {step_id} has no bound digest for artifact {name}")
            matches[step_id][name] = bool(bound) and _file_matches(
                path, bound, f"artifact {name} for step {step_id}", errors
            )
    return matches


def verify_run_receipt(
    path: str | Path,
    *,
    step_outputs: Optional[Mapping[str, str | Path]] = None,
    step_artifacts: Optional[Mapping[str, Mapping[str, str | Path]]] = None,
) -> Dict[str, Any]:
    """Re-derive a receipt's own digest and structure without trusting the emitter.

    `ok` means the body still matches its digest, the schema is the known one, and every step
    entry carries the fields a consumer needs. It never means approval: an unsigned receipt is
    the expected case, and a well-formed hmac-sha256 signature is checked against the stored
    PersonAuth session when one is present — with no matching session it is reported as
    unverified rather than believed.

    ``step_outputs`` maps a step id to a file holding that probe's full stdout. Each file must
    match the digest the receipt binds; a step without one, including every step of a receipt
    written before ``probeEvidence`` existed, is an error rather than a silent pass.
    ``step_artifacts`` does the same for files a probe declared under ``artifacts``, mapping a
    step id to ``{declared path: file to check}``.
    """
    target = Path(path).expanduser()
    report: Dict[str, Any] = {
        "schema": "cotutorial.run-receipt-verification/v1",
        "path": str(target),
        "digestMatches": False,
        "schemaMatches": False,
        "steps": 0,
        "actor": None,
        "signature": {"present": False, "alg": None, "keyId": None, "verified": None},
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

    declared = str(doc.get("digest") or "")
    recomputed = receipt_digest(doc)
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
    if step_outputs:
        report["stepOutputs"] = _check_step_outputs(steps, step_outputs, errors)
    if step_artifacts:
        report["stepArtifacts"] = _check_step_artifacts(steps, step_artifacts, errors)
    signature = doc.get("signature")
    if signature is not None:
        sig_report = report["signature"]
        sig_report["present"] = True
        if (
            not isinstance(signature, dict)
            or signature.get("alg") != SIGNATURE_ALG
            or not str(signature.get("value") or "")
        ):
            errors.append(
                "unsupported signature: this verifier only validates hmac-sha256 PersonAuth session signatures"
            )
        else:
            sig_report["alg"] = signature.get("alg")
            sig_report["keyId"] = signature.get("keyId")
            session = _personauth_session()
            if session and session["principal"] == signature.get("keyId"):
                expected = _sign_digest(session["access_token"], declared)
                sig_report["verified"] = bool(hmac.compare_digest(expected, str(signature.get("value"))))
                if not sig_report["verified"]:
                    errors.append("signature does not match the receipt digest under the stored PersonAuth session")
            else:
                sig_report["verified"] = False
                report["note"] += "; signature present but no matching local PersonAuth session to verify it"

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
