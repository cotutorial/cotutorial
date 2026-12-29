"""Zero-skip tests for diagnostic catalog ranking and fail-closed explicit URI matching."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import apifit.read_choice as chooser

from cotutorial.decision import decide_action_uri
from cotutorial.diagnostic_catalog import MAX_READ_CHOICES, narrow_choices
from cotutorial.repo_registry import build_diagnostic_catalog, build_repo_registry

REPORT_URI = "proc://wellmanifest-report/validate-report-return-package/v1"
REPORT_ID = f"wellmanifest/report:{REPORT_URI}"
ATTESTATION_URI = "proc://wellmanifest-validation-attestation/validate-return-package/v1"
ATTESTATION_ID = f"wellmanifest/validation-attestation:{ATTESTATION_URI}"
RETIRED_REPORT_URI = "proc://wellmanifest-report/validate-return-package/v1"

REPORT_LABEL = (
    "Report: validate report return package — Validate a Report return bundle ZIP "
    "fail-closed across manifest SHA-256 verification, Scope secret/visibility audit, "
    "Report v2 conformance, and URG v1alpha2 validation."
)
ATTESTATION_LABEL = (
    "Validation-attestation: validate attestation return package — Validate a return "
    "package across manifest SHA-256, Scope visibility/secrets, Report v2 delivery "
    "binding, and URG v1alpha2/v1alpha1 closed schemas without granting authority."
)


def _model_reply(request: dict[str, Any], choice: str) -> dict[str, Any]:
    criteria = request["questions"]["operation"]["criteria"]
    others = [key for key in criteria if key != choice]
    remaining = round(0.1 / len(others), 6) if others else 0.0
    probabilities = {key: (0.9 if key == choice else remaining) for key in criteria}
    return {
        "model": request["model"],
        "answers": {
            "operation": {
                "type": "choice",
                "choice": choice,
                "confidence": 0.9,
                "probabilities": probabilities,
            }
        },
    }


def _repo(root: Path, rel: str, revision: str) -> Path:
    repo = root / rel
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "pyproject.toml").write_text(f'[project]\nname = "{repo.name}"\n', encoding="utf-8")
    (repo / ".git").mkdir(exist_ok=True)
    (repo / ".git/HEAD").write_text(f"{revision}\n", encoding="utf-8")
    return repo


def _write_dockuri_v1(path: Path, app: str, operations: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.dockuri/manifest/v1",
                "app": app,
                "repository": f"https://github.com/wellmanifest/{app}",
                "authority": "catalog_only_no_execution_grant",
                "grants_execution_authority": False,
                "operations": operations,
            }
        ),
        encoding="utf-8",
    )


def _report_and_attestation_choices(include_padding: bool) -> dict[str, str]:
    # Attestation precedes Report to match live round-robin host catalog ordering.
    choices: dict[str, str] = {
        ATTESTATION_ID: ATTESTATION_LABEL,
        REPORT_ID: REPORT_LABEL,
    }
    if include_padding:
        for idx in range(MAX_READ_CHOICES + 2):
            choices[f"semcod/fixos:proc://fixos/check-{idx}/v1"] = (
                f"FixOS: host check {idx} — Read-only diagnostic {idx}."
            )
    return choices


def _pair_workspace(root: Path) -> None:
    _repo(root, "wellmanifest/validation-attestation", "1" * 40)
    _repo(root, "wellmanifest/report", "2" * 40)
    _write_dockuri_v1(
        root / "wellmanifest/validation-attestation/profiles/dockuri.json",
        app="wellmanifest-validation-attestation",
        operations=[
            {
                "id": "validate_attestation_return_package",
                "uri": ATTESTATION_URI,
                "desc": (
                    "Validate a return package across manifest SHA-256, Scope "
                    "visibility/secrets, Report v2 delivery binding, and URG closed schemas."
                ),
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/report/operations/dockuri.json",
        app="wellmanifest-report",
        operations=[
            {
                "id": "validate_report_return_package",
                "uri": REPORT_URI,
                "desc": (
                    "Validate a Report return bundle ZIP fail-closed across manifest "
                    "SHA-256 verification and URG v1alpha2 validation."
                ),
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            }
        ],
    )


def test_natural_language_ranking_prefers_report_over_attestation_header_tie():
    for include_padding in (False, True):
        choices = _report_and_attestation_choices(include_padding=include_padding)
        ranked_report = list(narrow_choices("validate report return package", choices))
        assert ranked_report[0] == REPORT_ID

        ranked_attestation = list(narrow_choices("validate attestation return package", choices))
        assert ranked_attestation[0] == ATTESTATION_ID

        ranked_short_report = list(narrow_choices("report return package", choices))
        assert ranked_short_report[0] == REPORT_ID


def test_labels_without_em_dash_break_ties_via_service_prefix_and_identity():
    choices = {
        "wellmanifest/validation-attestation:proc://wellmanifest-validation-attestation/validate-return-package/v1": (
            "Validation-attestation: return package bound to report v2"
        ),
        "wellmanifest/report:proc://wellmanifest-report/validate-report-return-package/v1": (
            "Report: return package validation"
        ),
    }
    assert next(iter(narrow_choices("validate report return package", choices))) == REPORT_ID
    assert next(iter(narrow_choices("validate_report_return_package", choices))) == REPORT_ID


def test_explicit_uri_matching_is_exact_and_fails_closed():
    choices = _report_and_attestation_choices(include_padding=True)

    assert narrow_choices(REPORT_URI, choices) == {REPORT_ID: REPORT_LABEL}
    assert narrow_choices(ATTESTATION_URI, choices) == {ATTESTATION_ID: ATTESTATION_LABEL}
    assert narrow_choices(REPORT_ID, choices) == {REPORT_ID: REPORT_LABEL}
    assert narrow_choices(f"Verify {REPORT_URI}.", choices) == {REPORT_ID: REPORT_LABEL}

    wrong_owner = f"wellmanifest/other:{REPORT_URI}"
    assert narrow_choices(wrong_owner, choices) == {}
    assert narrow_choices(RETIRED_REPORT_URI, choices) == {}


def test_unrelated_queries_preserve_host_catalog_order():
    small = _report_and_attestation_choices(include_padding=False)
    assert list(narrow_choices("nothing in common", small)) == list(small)

    large = _report_and_attestation_choices(include_padding=True)
    assert list(narrow_choices("nothing in common", large)) == list(large)[:MAX_READ_CHOICES]
    assert list(narrow_choices("unrelated", large)) == list(large)[:MAX_READ_CHOICES]


def test_decide_action_uri_exact_and_retired_uri_end_to_end(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    _pair_workspace(root)
    registry = build_repo_registry([root], ttl_seconds=60)
    catalog = build_diagnostic_catalog(registry, arguments={})

    seen_requests: list[dict[str, Any]] = []

    def fake_request(req: dict[str, Any]) -> dict[str, Any]:
        seen_requests.append(req)
        return _model_reply(req, REPORT_ID)

    monkeypatch.setattr(chooser, "_request", fake_request)

    planned = decide_action_uri(REPORT_URI, use_remote=False, catalog=catalog)
    assert len(seen_requests) == 1
    assert set(seen_requests[0]["questions"]["operation"]["criteria"]) == {REPORT_ID, "reject"}
    assert planned["state"] == "plan"
    assert planned["selected_uri"] == REPORT_URI
    assert planned["execution_allowed"] is False
    assert planned["catalog_preview"]["executed"] is False
    assert planned["catalog_preview"]["executionAllowed"] is False

    seen_requests.clear()
    blocked = decide_action_uri(RETIRED_REPORT_URI, use_remote=False, catalog=catalog)
    assert seen_requests == []
    assert blocked["state"] == "blocked"
    assert blocked["blocked_by_constraint"] == "chooser_refused"
    assert blocked["selected_uri"] == ""
    assert blocked["execution_allowed"] is False
