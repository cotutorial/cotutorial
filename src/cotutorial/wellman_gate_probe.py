"""Read-only Wellman isolated Git-fixture discrimination probe helpers (Atlas r6.56)."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DISCRIMINATION_SCHEMA = "cotutorial.wellman-fixture-discrimination/v1"
TUTORIAL_SCHEMA = "cotutorial.tutorial/v1"
_PRECONDITION_PREFIX = "GOV-WORKTREE-ADMISSION-"
_TMP_ROOT = Path("/tmp").resolve()


def validate_git_fixture_root(root: Path) -> Path:
    """Validate that a fixture root is a non-symlink Git checkout outside /tmp."""
    if root.is_symlink():
        raise ValueError("GOV-WORKTREE-ADMISSION-001: Refusing symlink fixture root.")
    resolved = root.resolve()
    if resolved == _TMP_ROOT or _TMP_ROOT in resolved.parents:
        raise ValueError(
            "GOV-WORKTREE-ADMISSION-001: Refusing to run from a Git checkout below /tmp."
        )
    if not (resolved / ".git").exists():
        raise ValueError("GOV-WORKTREE-ADMISSION-005: Not inside a Git working tree.")
    return resolved


def build_isolated_fleet_check_plan(root: Path, *, wellman_bin: str = "wellman") -> dict[str, Any]:
    """Build a read-only CoTutorial plan for one validated isolated Git fixture."""
    resolved = validate_git_fixture_root(root)
    bin_q = shlex.quote(wellman_bin)
    root_q = shlex.quote(str(resolved))
    discover_cmd = f"{bin_q} fleet discover --root {root_q} --json"
    check_cmd = f"{bin_q} fleet check --root {root_q} --json"
    return {
        "schema": TUTORIAL_SCHEMA,
        "id": "wellman-isolated-fixture-fleet-check",
        "title": f"Isolated Wellman fleet check for {resolved.name}",
        "summary": "Read-only isolated Git-fixture discovery and compliance check.",
        "generator": "cotutorial-wellman-gate-probe",
        "tags": ["wellman", "cotutorial", "fleet-check", "read-only"],
        "steps": [
            {
                "id": "discover-fleet",
                "title": "Discover fixture repository",
                "actor": "machine",
                "kind": "read",
                "depends_on": [],
                "probe": {"type": "shell", "command": discover_cmd},
                "bang_links": [],
                "bang_commands": [],
                "boundary_code": None,
                "requires_grant": False,
                "status": "pending",
                "human_input": {},
                "actions": [{"cmd": discover_cmd, "expect": {"exit": 0}}],
                "triggers": [],
                "sensors": [],
                "description": "Discover the isolated Git fixture repository.",
            },
            {
                "id": "check-fleet",
                "title": "Verify fixture standards compliance",
                "actor": "machine",
                "kind": "read",
                "depends_on": ["discover-fleet"],
                "probe": {"type": "shell", "command": check_cmd},
                "bang_links": [],
                "bang_commands": [],
                "boundary_code": None,
                "requires_grant": False,
                "status": "pending",
                "human_input": {},
                "actions": [{"cmd": check_cmd, "expect": {"exit": 0}}],
                "triggers": [],
                "sensors": [],
                "description": "Run read-only wellman fleet check against the fixture.",
            },
        ],
    }


def _collect_findings(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    collected: list[Mapping[str, Any]] = []
    if isinstance(payload.get("repositories"), list):
        for repo in payload["repositories"]:
            if isinstance(repo, Mapping) and isinstance(repo.get("findings"), list):
                for item in repo["findings"]:
                    if isinstance(item, Mapping):
                        collected.append(item)
    if isinstance(payload.get("findings"), list):
        for item in payload["findings"]:
            if isinstance(item, Mapping):
                collected.append(item)
    return collected


def classify_wellman_probe_outcome(
    *,
    returncode: int,
    payload: Mapping[str, Any] | None,
    receipt: Mapping[str, Any] | None = None,
    timed_out: bool = False,
) -> dict[str, Any]:
    """Classify one Wellman fixture check without confusing precondition errors with conformance."""
    receipt_verified: bool | None = None
    receipt_status: str | None = None
    if receipt is not None:
        receipt_verified = bool(receipt.get("receiptVerified")) or (
            receipt.get("schema") == "cotutorial.run-receipt/v1"
            and bool(receipt.get("runId"))
            and bool(receipt.get("planSha256"))
        )
        raw_status = receipt.get("receiptStatus") or receipt.get("overallStatus")
        receipt_status = str(raw_status) if raw_status is not None else None

    if timed_out or not isinstance(payload, Mapping):
        return {
            "classification": "INCONCLUSIVE",
            "returncode": returncode,
            "errorCodes": [],
            "preconditionCodes": [],
            "receiptVerified": receipt_verified,
            "receiptStatus": receipt_status,
            "execution_authority": False,
            "executionAllowed": False,
        }

    findings = _collect_findings(payload)
    error_codes = sorted(
        {
            str(item.get("code"))
            for item in findings
            if item.get("severity") == "ERROR" and item.get("code")
        }
    )
    precondition_codes = sorted(
        {code for code in error_codes if code.startswith(_PRECONDITION_PREFIX)}
    )

    if precondition_codes:
        classification = "PRECONDITION_FAILURE"
    else:
        if "repositories" in payload:
            repos = payload.get("repositories")
            is_valid = bool(payload.get("valid")) and isinstance(repos, list) and len(repos) > 0
        else:
            is_valid = returncode == 0 and not error_codes

        if returncode == 0 and is_valid and not error_codes:
            if receipt is not None and (not receipt_verified or receipt_status != "completed"):
                classification = "INCONCLUSIVE"
            else:
                classification = "COMPLIANT"
        elif error_codes or ("valid" in payload and payload.get("valid") is False):
            classification = "NONCOMPLIANT"
        else:
            classification = "INCONCLUSIVE"

    return {
        "classification": classification,
        "returncode": returncode,
        "errorCodes": error_codes,
        "preconditionCodes": precondition_codes,
        "receiptVerified": receipt_verified,
        "receiptStatus": receipt_status,
        "execution_authority": False,
        "executionAllowed": False,
    }


def evaluate_fixture_discrimination(
    compliant: Mapping[str, Any],
    noncompliant: Mapping[str, Any],
    *,
    wellman_version: str,
    cotutorial_revision: str,
) -> dict[str, Any]:
    """Evaluate whether Wellman clearly discriminated compliant vs noncompliant fixtures."""
    discriminated = (
        compliant.get("classification") == "COMPLIANT"
        and noncompliant.get("classification") == "NONCOMPLIANT"
    )
    precondition_failures = sorted(
        {
            *compliant.get("preconditionCodes", ()),
            *noncompliant.get("preconditionCodes", ()),
        }
    )
    return {
        "schema": DISCRIMINATION_SCHEMA,
        "wellmanVersion": wellman_version,
        "cotutorialRevision": cotutorial_revision,
        "discriminated": discriminated,
        "compliant": dict(compliant),
        "noncompliant": dict(noncompliant),
        "preconditionFailures": precondition_failures,
        "execution_authority": False,
        "executionAllowed": False,
        "acceptance_granted": False,
        "auto_import": False,
        "production_gate": "HOLD",
    }
