# SPDX-License-Identifier: Apache-2.0
"""Tests for exact URG evaluations + task_audits join and fail-closed guards (ticket-307)."""

from __future__ import annotations

import pytest

from cotutorial.bottleneck_report import build_bottleneck_report, project_bottleneck_records

_SHA_A = "a" * 64
_SHA_B = "b" * 64
_SHA_C = "c" * 64
_AS_OF = "2026-12-29T14:55:00Z"


def _build_report(records: list[dict]) -> dict:
    return build_bottleneck_report(
        records,
        scope_id="scope://github.com/semcod/planfile",
        release_id="r6.58",
        delta_sha256="e60b11d83b4f36ac971ff14dcd9c4f00e86e728a272a8636ad0434779622eb8a",
        window_start="2026-12-29T00:00:00Z",
        window_end=_AS_OF,
        observed_at=_AS_OF,
    )


def test_join_owner_urg_local_shape_binds_evidence_ref_and_hash_without_extra_rows():
    payload = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": _AS_OF,
        "evaluations": [
            {
                "criterion_id": "wellmanifest/uriprocess/ur-01#primary:bf37a4b65351e835",
                "task_ref": "wellmanifest/uriprocess/ur-01",
                "review_label": "P01",
                "version": 1,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            },
            {
                "criterion_id": "wellmanifest/dsl/dsl-02#primary:f79ef5ac1b09de14",
                "task_ref": "wellmanifest/dsl/dsl-02",
                "review_label": "P02",
                "version": 1,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            },
            {
                "criterion_id": "uritime/uribus/ub-01#primary:b7a4dc9904480485",
                "task_ref": "uritime/uribus/ub-01",
                "review_label": "P01",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
        ],
        "task_audits": [
            {
                "task_ref": "wellmanifest/uriprocess/ur-01",
                "evidence_ref": "wellmanifest/uriprocess/docs/evidence/PR-12.json",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": _SHA_A,
                "gap_codes": [],
            },
            {
                "task_ref": "wellmanifest/dsl/dsl-02",
                "evidence_ref": "wellmanifest/dsl/docs/evidence/PR-58.json",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": f"sha256:{_SHA_B}",
                "gap_codes": [],
            },
            {
                "task_ref": "uritime/uribus/ub-01",
                "evidence_ref": None,
                "file_status": "MISSING_REF",
                "file_sha256": None,
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
            {
                # Must NEVER be emitted as an extra task-only row when evaluations are present.
                "task_ref": "wellmanifest/extra/task-only-01",
                "evidence_ref": "wellmanifest/extra/docs/evidence/PR-1.json",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": _SHA_C,
                "gap_codes": [],
            },
        ],
    }
    projected = project_bottleneck_records(urg_file_audits=payload)
    assert len(projected) == 3
    by_cid = {row["criterion_id"]: row for row in projected}

    ur = by_cid["wellmanifest/uriprocess/ur-01#primary:bf37a4b65351e835"]
    assert ur["stage"] == "EVIDENCE_BOUND"
    assert ur["evidence_ref"] == "wellmanifest/uriprocess/docs/evidence/PR-12.json"
    assert ur["source_hash"] == _SHA_A
    assert ur["blockers"] == []

    dsl = by_cid["wellmanifest/dsl/dsl-02#primary:f79ef5ac1b09de14"]
    assert dsl["stage"] == "EVIDENCE_BOUND"
    assert dsl["evidence_ref"] == "wellmanifest/dsl/docs/evidence/PR-58.json"
    assert dsl["source_hash"] == _SHA_B
    assert dsl["blockers"] == []

    ub = by_cid["uritime/uribus/ub-01#primary:b7a4dc9904480485"]
    assert ub["stage"] == "UNKNOWN"
    assert ub["evidence_ref"] is None
    assert ub["source_hash"] is None

    rep = _build_report(projected)
    assert rep["metrics"]["accepted_count"] == 0
    assert rep["acceptance_granted"] is False
    assert rep["production_gate"] == "HOLD"


def test_partial_multi_criterion_task_never_promotes_unknown_sibling():
    payload = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": _AS_OF,
        "evaluations": [
            {
                "criterion_id": "cotutorial/docs/ct-01#primary:1111",
                "task_ref": "cotutorial/docs/ct-01",
                "version": 1,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            },
            {
                "criterion_id": "cotutorial/docs/ct-01#r6101-reuse:2222",
                "task_ref": "cotutorial/docs/ct-01",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
            {
                "criterion_id": "wellmanifest/scope/pe-01#unknown:3333",
                "task_ref": "wellmanifest/scope/pe-01",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
        ],
        "task_audits": [
            {
                "task_ref": "cotutorial/docs/ct-01",
                "evidence_ref": "cotutorial/docs/docs/evidence/PR-23.json",
                "file_status": "UNVERSIONED_OR_INCOMPLETE_EVIDENCE",
                "file_sha256": _SHA_A,
                "gap_codes": [],
            },
            {
                "task_ref": "wellmanifest/scope/pe-01",
                "evidence_ref": "wellmanifest/scope/docs/evidence/PR-19.json",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": _SHA_B,
                "gap_codes": [],
            },
        ],
    }
    by_cid = {r["criterion_id"]: r for r in project_bottleneck_records(urg_file_audits=payload)}

    primary = by_cid["cotutorial/docs/ct-01#primary:1111"]
    assert primary["stage"] == "EVIDENCE_BOUND"
    assert primary["evidence_ref"] == "cotutorial/docs/docs/evidence/PR-23.json"
    assert primary["source_hash"] == _SHA_A

    sibling = by_cid["cotutorial/docs/ct-01#r6101-reuse:2222"]
    assert sibling["stage"] == "UNKNOWN"
    assert sibling["evidence_ref"] is None
    assert "missing_evidence_ref" in sibling["blockers"]

    scope_unknown = by_cid["wellmanifest/scope/pe-01#unknown:3333"]
    assert scope_unknown["stage"] == "UNKNOWN"
    assert scope_unknown["evidence_ref"] is None


@pytest.mark.parametrize(
    ("eval_override", "task_audits", "expected_blocker"),
    [
        (
            {"version": None},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A}],
            "version_mismatch",
        ),
        (
            {"version": 0},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A}],
            "version_mismatch",
        ),
        (
            {"version": 1, "criterion_version": 2},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A}],
            "version_mismatch",
        ),
        (
            {"version": 1},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": None}],
            "hash_mismatch",
        ),
        (
            {"version": 1},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": "not-a-sha256"}],
            "hash_mismatch",
        ),
        (
            {"version": 1, "source_hash": _SHA_B},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A}],
            "hash_mismatch",
        ),
        (
            {"version": 1},
            [],
            "missing_evidence_ref",
        ),
        (
            {"version": 1},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "ABSENT_FILE", "file_sha256": _SHA_A}],
            "missing_evidence_ref",
        ),
        (
            {"version": 1},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": None, "file_status": "MISSING_REF", "file_sha256": None}],
            "missing_evidence_ref",
        ),
        (
            {"version": 1},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "NON_JSON_EVIDENCE", "file_sha256": _SHA_A}],
            "missing_evidence_ref",
        ),
        (
            {"version": 1, "evidence_ref": "other.json"},
            [{"task_ref": "wm/repo/t-1", "evidence_ref": "ev.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A}],
            "contract_conflict",
        ),
        (
            {"version": 1},
            [
                {"task_ref": "wm/repo/t-1", "evidence_ref": "ev1.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_A},
                {"task_ref": "wm/repo/t-1", "evidence_ref": "ev2.json", "file_status": "VALID_JSON_BOUND", "file_sha256": _SHA_B},
            ],
            "contract_conflict",
        ),
    ],
)
def test_join_fail_closed_negative_cases(eval_override, task_audits, expected_blocker):
    ev = {
        "criterion_id": "wm/repo/t-1#primary:abcd",
        "task_ref": "wm/repo/t-1",
        "version": 1,
        "status": "EVIDENCE_BOUND",
        "gap_codes": [],
        **eval_override,
    }
    projected = project_bottleneck_records(
        urg_file_audits={"as_of": _AS_OF, "evaluations": [ev], "task_audits": task_audits}
    )
    assert len(projected) == 1
    row = projected[0]
    assert row["stage"] == "UNKNOWN"
    assert expected_blocker in row["blockers"]


def test_secret_in_task_audits_fails_closed():
    fake_tok = "gh" + "p_" + "A" * 24
    payload = {
        "as_of": _AS_OF,
        "evaluations": [
            {
                "criterion_id": "wm/repo/t-1#primary:abcd",
                "task_ref": "wm/repo/t-1",
                "version": 1,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            }
        ],
        "task_audits": [
            {
                "task_ref": "wm/repo/t-1",
                "evidence_ref": f"leak:{fake_tok}",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": _SHA_A,
            }
        ],
    }
    with pytest.raises(ValueError, match="secret"):
        project_bottleneck_records(urg_file_audits=payload)


def test_eval_only_without_task_audits_still_rejects_criterion_version_mismatch():
    payload = {
        "as_of": _AS_OF,
        "evaluations": [
            {
                "criterion_id": "wm/repo/t-1#primary:abcd",
                "task_ref": "wm/repo/t-1",
                "version": 1,
                "criterion_version": 3,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            }
        ],
    }
    projected = project_bottleneck_records(urg_file_audits=payload)
    assert projected[0]["stage"] == "UNKNOWN"
    assert "version_mismatch" in projected[0]["blockers"]
