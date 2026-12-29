"""Read-only Wellman isolated Git-fixture discrimination probe helpers (Atlas r6.56)."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

DISCRIMINATION_SCHEMA = "cotutorial.wellman-fixture-discrimination/v1"
TUTORIAL_SCHEMA = "cotutorial.tutorial/v1"
MAX_PROBE_JSON_BYTES = 2_097_152
_PRECONDITION_PREFIX = "GOV-WORKTREE-ADMISSION-"
_TMP_ROOT = Path("/tmp").resolve()
_SECRET_VALUE_RE = re.compile(
    r"(?:"
    + "gh"
    + r"p_|"
    + "github_"
    + r"pat_|"
    + "sk"
    + r"-[A-Za-z0-9_-]{12,}|"
    + "AK"
    + r"IA[0-9A-Z]{16}|"
    + "PRIV"
    + r"ATE KEY|"
    + r"bearer\s+[A-Za-z0-9._-]{16,})",
    re.IGNORECASE,
)


def _scan_for_secrets(value: Any) -> None:
    if isinstance(value, str):
        if _SECRET_VALUE_RE.search(value):
            raise ValueError("secret_material_forbidden")
    elif isinstance(value, Mapping):
        for key, child in value.items():
            if isinstance(key, str):
                _scan_for_secrets(key)
            _scan_for_secrets(child)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _scan_for_secrets(item)


def _md_cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        text = ", ".join(_md_cell(item) for item in value)
    else:
        text = str(value)
    text = text.replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()
    return text if text else "-"


def render_wellman_probe_markdown(payload: Mapping[str, Any]) -> str:
    """Render a Wellman probe plan or discrimination evaluation as deterministic Markdown."""
    if not isinstance(payload, Mapping):
        raise ValueError("invalid_wellman_probe_schema")
    _scan_for_secrets(payload)

    schema = payload.get("schema")
    if schema == DISCRIMINATION_SCHEMA:
        lines = [
            "# Wellman Gate Probe Evaluation",
            "",
            f"- `wellmanVersion`: `{_md_cell(payload.get('wellmanVersion'))}`",
            f"- `cotutorialRevision`: `{_md_cell(payload.get('cotutorialRevision'))}`",
            f"- `discriminated`: `{_md_cell(payload.get('discriminated'))}`",
            f"- `preconditionFailures`: {_md_cell(payload.get('preconditionFailures') or [])}",
            f"- `execution_authority`: `{_md_cell(payload.get('execution_authority'))}` | `executionAllowed`: `{_md_cell(payload.get('executionAllowed'))}` | `acceptance_granted`: `{_md_cell(payload.get('acceptance_granted'))}` | `auto_import`: `{_md_cell(payload.get('auto_import'))}` | `production_gate`: `{_md_cell(payload.get('production_gate'))}`",
            "",
            "## Fixture Outcomes",
            "",
            "| Side | Classification | RC | Error Codes | Precondition Codes | Receipt Status |",
            "|---|---|---:|---|---|---|",
        ]
        for side in ("compliant", "noncompliant"):
            row = payload.get(side) if isinstance(payload.get(side), Mapping) else {}
            lines.append(
                f"| `{side}` | `{_md_cell(row.get('classification'))}` | "
                f"{_md_cell(row.get('returncode'))} | "
                f"{_md_cell(row.get('errorCodes') or [])} | "
                f"{_md_cell(row.get('preconditionCodes') or [])} | "
                f"{_md_cell(row.get('receiptStatus'))} |"
            )
        return "\n".join(lines) + "\n"

    if schema == TUTORIAL_SCHEMA:
        lines = [
            f"# Wellman Gate Probe Plan: {_md_cell(payload.get('id'))}",
            "",
            f"- `title`: {_md_cell(payload.get('title'))}",
            "- `executionAllowed`: `false` | `production_gate`: `HOLD`",
            "",
            "## Read Steps",
            "",
        ]
        steps = payload.get("steps")
        if isinstance(steps, Sequence) and not isinstance(steps, (str, bytes)) and steps:
            lines.extend(["| Step ID | Kind | Title |", "|---|---|---|"])
            for step in steps:
                if not isinstance(step, Mapping):
                    continue
                lines.append(
                    f"| `{_md_cell(step.get('id'))}` | `{_md_cell(step.get('kind'))}` | "
                    f"{_md_cell(step.get('title'))} |"
                )
        else:
            lines.append("_none_")
        return "\n".join(lines) + "\n"

    raise ValueError("invalid_wellman_probe_schema")


def load_strict_probe_json(path: Path) -> dict[str, Any]:
    """Load one bounded regular JSON object file, rejecting symlinks, duplicates, and NaN."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("probe_json_must_be_regular_file")
    if path.stat().st_size > MAX_PROBE_JSON_BYTES:
        raise ValueError("probe_json_exceeds_size_limit")

    def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate_json_key:{key}")
            out[key] = value
        return out

    def _reject_constant(token: str) -> Any:
        raise ValueError(f"invalid_json_constant:{token}")

    data = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique,
        parse_constant=_reject_constant,
    )
    if not isinstance(data, dict):
        raise TypeError("probe_json_must_be_object")
    return data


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


def register_wellman_gate_probe_parser(parser: argparse.ArgumentParser) -> None:
    """Register `plan` and `evaluate` subcommands for Wellman fixture discrimination."""
    sub = parser.add_subparsers(dest="wellman_gate_probe_command", required=True)

    p_plan = sub.add_parser(
        "plan",
        help="Emit a read-only cotutorial.tutorial/v1 plan for an isolated non-/tmp Git fixture",
    )
    p_plan.add_argument(
        "--root",
        required=True,
        metavar="PATH",
        help="Validated non-/tmp Git fixture checkout root",
    )
    p_plan.add_argument(
        "--wellman-bin",
        default="wellman",
        help="Wellman executable name or path",
    )
    p_plan.add_argument("--markdown", action="store_true", help="Emit deterministic read-only Markdown")
    p_plan.add_argument("--json", action="store_true", help="Emit JSON output")

    p_eval = sub.add_parser(
        "evaluate",
        help="Evaluate compliant vs noncompliant Wellman check JSON outputs fail-closed",
    )
    p_eval.add_argument(
        "--compliant-payload",
        default=None,
        metavar="PATH",
        help="Strict JSON payload from Wellman check on compliant fixture",
    )
    p_eval.add_argument(
        "--noncompliant-payload",
        default=None,
        metavar="PATH",
        help="Strict JSON payload from Wellman check on noncompliant fixture",
    )
    p_eval.add_argument("--compliant-rc", type=int, default=0)
    p_eval.add_argument("--noncompliant-rc", type=int, default=1)
    p_eval.add_argument(
        "--compliant-receipt",
        default=None,
        metavar="PATH",
        help="Optional CoTutorial run receipt JSON for compliant fixture",
    )
    p_eval.add_argument(
        "--noncompliant-receipt",
        default=None,
        metavar="PATH",
        help="Optional CoTutorial run receipt JSON for noncompliant fixture",
    )
    p_eval.add_argument("--compliant-timed-out", action="store_true")
    p_eval.add_argument("--noncompliant-timed-out", action="store_true")
    p_eval.add_argument(
        "--wellman-version",
        default="unknown",
        help="Pinned Wellman version string (e.g. 0.29.1)",
    )
    p_eval.add_argument(
        "--cotutorial-revision",
        default="unknown",
        help="Pinned CoTutorial revision SHA",
    )
    p_eval.add_argument("--markdown", action="store_true", help="Emit deterministic read-only Markdown")
    p_eval.add_argument("--json", action="store_true", help="Emit JSON output")


def _load_side(
    *,
    label: str,
    payload_path: str | None,
    receipt_path: str | None,
    returncode: int,
    timed_out: bool,
) -> dict[str, Any]:
    if payload_path is not None:
        payload: dict[str, Any] | None = load_strict_probe_json(Path(payload_path))
    elif timed_out:
        payload = None
    else:
        raise ValueError(f"{label}_payload_required_unless_timed_out")
    receipt = load_strict_probe_json(Path(receipt_path)) if receipt_path is not None else None
    return classify_wellman_probe_outcome(
        returncode=returncode,
        payload=payload,
        receipt=receipt,
        timed_out=timed_out,
    )


def handle_wellman_gate_probe(args: argparse.Namespace) -> int:
    """Execute a parsed `wellman-gate-probe` CLI invocation without mutating state."""
    try:
        if getattr(args, "json", False) and getattr(args, "markdown", False):
            raise ValueError("conflicting_output_format_flags")
        if args.wellman_gate_probe_command == "plan":
            plan = build_isolated_fleet_check_plan(
                Path(args.root), wellman_bin=args.wellman_bin
            )
            if getattr(args, "markdown", False):
                print(render_wellman_probe_markdown(plan), end="")
            elif args.json:
                print(json.dumps(plan, indent=2, ensure_ascii=False))
            else:
                print(f"plan: {plan['id']} ({len(plan['steps'])} read steps)")
            return 0

        if args.wellman_gate_probe_command == "evaluate":
            compliant = _load_side(
                label="compliant",
                payload_path=args.compliant_payload,
                receipt_path=args.compliant_receipt,
                returncode=args.compliant_rc,
                timed_out=args.compliant_timed_out,
            )
            noncompliant = _load_side(
                label="noncompliant",
                payload_path=args.noncompliant_payload,
                receipt_path=args.noncompliant_receipt,
                returncode=args.noncompliant_rc,
                timed_out=args.noncompliant_timed_out,
            )
            report = evaluate_fixture_discrimination(
                compliant,
                noncompliant,
                wellman_version=args.wellman_version,
                cotutorial_revision=args.cotutorial_revision,
            )
            if getattr(args, "markdown", False):
                print(render_wellman_probe_markdown(report), end="")
            elif args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                print(
                    f"discriminated={report['discriminated']} "
                    f"compliant={compliant['classification']} "
                    f"noncompliant={noncompliant['classification']}"
                )
            return 0 if report["discriminated"] else 1

        raise ValueError(f"unknown_command:{args.wellman_gate_probe_command}")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {"error": "wellman_gate_probe_failed", "detail": str(exc)},
                    ensure_ascii=False,
                )
            )
        else:
            print(f"wellman-gate-probe failed: {exc}", file=sys.stderr)
        return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone read-only CLI entry point (`python -m cotutorial.wellman_gate_probe`)."""
    parser = argparse.ArgumentParser(
        prog="python -m cotutorial.wellman_gate_probe",
        description=(
            "Plan or evaluate read-only Wellman isolated Git-fixture discrimination "
            "(Atlas r6.56/r6.57)."
        ),
    )
    register_wellman_gate_probe_parser(parser)
    return handle_wellman_gate_probe(parser.parse_args(list(argv) if argv is not None else None))


if __name__ == "__main__":
    raise SystemExit(main())
