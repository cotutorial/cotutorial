# SPDX-License-Identifier: Apache-2.0
"""Tests for cotutorial.bottleneck_report (Atlas r6.56 read-only bottleneck report)."""

from __future__ import annotations

import json
import os
import stat

import pytest

from cotutorial.bottleneck_report import (
    BOTTLENECK_REPORT_SCHEMA,
    STAGES,
    WINDOW_COMPARISON_SCHEMA,
    build_bottleneck_report,
    compare_bottleneck_windows,
    render_bottleneck_jsonl,
)


def _base_kwargs(**overrides):
    kwargs = {
        "scope_id": "atlas-r656-pilot",
        "release_id": "r6.56",
        "delta_sha256": "sha256:" + "a" * 64,
        "window_start": "2026-12-29T10:00:00Z",
        "window_end": "2026-12-29T12:00:00Z",
        "observed_at": "2026-12-29T12:05:00Z",
    }
    kwargs.update(overrides)
    return kwargs


def test_valid_and_incomplete_stages_never_equate_done_with_accepted():
    records = [
        {
            "repo": "wellmanifest/report",
            "task_id": "t-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "ACCEPTED",
            "producer_actor": "agent:builder",
            "independent_verifier": "app/ifuri-validator-agent",
            "evidence_ref": "receipt:report:22",
            "source_hash": "sha256:" + "1" * 64,
            "claimed_at": "2026-12-29T10:00:00Z",
            "merged_at": "2026-12-29T10:30:00Z",
            "accepted_at": "2026-12-29T11:00:00Z",
            "active_seconds": 600,
            "wait_seconds": 1200,
        },
        {
            "repo": "wellmanifest/report",
            "task_id": "t-2",
            "criterion_id": "AC-2",
            "version": "1.0.0",
            "stage": "DONE",
            "producer_actor": "agent:builder",
            "merged_at": "2026-12-29T10:20:00Z",
        },
        {
            "repo": "wellmanifest/urg",
            "task_id": "t-3",
            "criterion_id": "AC-3",
            "version": "1.0.0",
            "stage": "ACCEPTED",
            "producer_actor": "agent:same",
            "independent_verifier": "agent:same",
            "evidence_ref": "receipt:urg:16",
            "source_hash": "sha256:" + "2" * 64,
            "claimed_at": "2026-12-29T10:10:00Z",
            "merged_at": "2026-12-29T10:40:00Z",
            "accepted_at": "2026-12-29T11:10:00Z",
        },
        {
            "repo": "wellmanifest/urg",
            "task_id": "t-4",
            "criterion_id": "AC-4",
            "version": "1.0.0",
            "stage": "ACCEPTED",
            "producer_actor": "agent:builder",
            "independent_verifier": "app/verifier",
            "source_hash": "sha256:" + "3" * 64,
            "hash_mismatch": True,
            "version_mismatch": True,
        },
        {
            "repo": "uritime/urireactor",
            "task_id": "t-5",
            "criterion_id": "AC-5",
            "version": "1.0.0",
            "stage": "HOLD",
            "producer_actor": "agent:builder",
            "observed_at": "2026-12-29T10:05:00Z",
        },
    ]
    report = build_bottleneck_report(records, **_base_kwargs())
    assert report["schema"] == BOTTLENECK_REPORT_SCHEMA
    assert set(report["stage_counts"]) == set(STAGES)
    assert report["stage_counts"]["ACCEPTED"] == 1
    assert report["stage_counts"]["UNKNOWN"] == 3
    assert report["stage_counts"]["HOLD"] == 1
    assert report["authority"] == "advisory_only"
    assert report["acceptance_granted"] is False
    assert report["execution_allowed"] is False
    assert report["auto_import"] is False
    assert report["production_gate"] == "HOLD"

    by_task = {item["task_id"]: item for item in report["items"]}
    assert "self_verified_disallowed" in by_task["t-3"]["blockers"]
    assert "missing_evidence_ref" in by_task["t-4"]["blockers"]
    assert "hash_mismatch" in by_task["t-4"]["blockers"]
    assert "version_mismatch" in by_task["t-4"]["blockers"]
    assert by_task["t-2"]["stage"] == "UNKNOWN"
    assert report["metrics"]["accepted_per_hour"] == 0.5
    assert report["metrics"]["oldest_blocked_age_seconds"] == 7200.0


def test_missing_timestamps_are_never_imputed_from_merge_time():
    records = [
        {
            "repo": "wellmanifest/poa",
            "task_id": "p-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "MERGED",
            "producer_actor": "agent:a",
            "merged_at": "2026-12-29T11:00:00Z",
        },
        {
            "repo": "wellmanifest/poa",
            "task_id": "p-2",
            "criterion_id": "AC-2",
            "version": "1.0.0",
            "stage": "MERGED",
            "producer_actor": "agent:a",
            "claimed_at": "2026-12-29T10:00:00Z",
            "merged_at": "2026-12-29T10:30:00Z",
        },
    ]
    report = build_bottleneck_report(records, **_base_kwargs())
    by_task = {item["task_id"]: item for item in report["items"]}
    assert by_task["p-1"]["assigned_to_merged_seconds"] is None
    assert "missing_timestamp" in by_task["p-1"]["blockers"]
    assert report["metrics"]["unknown_timestamp_count"] == 1
    assert report["metrics"]["elapsed_assigned_to_merged"] == {
        "n": 1,
        "p50_seconds": 1800.0,
        "p90_seconds": 1800.0,
    }
    assert report["metrics"]["elapsed_merged_to_accepted"] == {
        "n": 0,
        "p50_seconds": None,
        "p90_seconds": None,
    }


def test_rework_deduplication_distinct_uris_and_catalog_scopes():
    report_uri = "proc://wellmanifest-report/validate-report-return-package/v1"
    va_uri = "proc://wellmanifest-validation-attestation/validate-return-package/v1"
    records = [
        {
            "repo": "wellmanifest/report",
            "task_id": "r-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "TESTED",
            "uri": report_uri,
            "producer_actor": "agent:x",
            "observed_at": "2026-12-29T10:00:00Z",
        },
        {
            "repo": "wellmanifest/report",
            "task_id": "r-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "ACCEPTED",
            "uri": report_uri,
            "producer_actor": "agent:x",
            "independent_verifier": "app/validator",
            "evidence_ref": "receipt:report:22",
            "source_hash": "sha256:" + "9" * 64,
            "claimed_at": "2026-12-29T10:00:00Z",
            "merged_at": "2026-12-29T10:15:00Z",
            "accepted_at": "2026-12-29T10:30:00Z",
        },
        {
            "repo": "wellmanifest/validation-attestation",
            "task_id": "va-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "EVIDENCE_BOUND",
            "uri": va_uri,
            "producer_actor": "agent:y",
            "observed_at": "2026-12-29T10:20:00Z",
        },
    ]
    report = build_bottleneck_report(
        records,
        **_base_kwargs(
            catalog_scopes={"scoped_catalog": 63, "full_registry": 117},
            causal_hypotheses=["Missing independent verifier accounts for queue wait"],
        ),
    )
    assert report["metrics"]["total_records"] == 3
    assert report["metrics"]["unique_items"] == 2
    assert report["metrics"]["accepted_count"] == 1
    assert report["metrics"]["rework_count"] == 1
    assert report["catalog_scopes"] == {
        "counts": {"full_registry": 117, "scoped_catalog": 63},
        "mismatch": False,
    }
    assert report["per_repo"]["wellmanifest/report"]["distinct_uris"] == [report_uri]
    assert report["per_repo"]["wellmanifest/validation-attestation"]["distinct_uris"] == [va_uri]
    assert report["causal_hypotheses"] == [
        {"hypothesis": "Missing independent verifier accounts for queue wait", "confirmed": False}
    ]
    assert all(entry["confirmed_symptom"] is True for entry in report["blocker_summary"])


def test_two_window_comparison_same_scope_and_scope_mismatch_fail_closed():
    rec_before = [
        {
            "repo": "wellmanifest/urg",
            "task_id": "u-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "CLAIMED",
            "producer_actor": "agent:a",
            "observed_at": "2026-12-29T10:00:00Z",
        }
    ]
    rec_after = [
        {
            "repo": "wellmanifest/urg",
            "task_id": "u-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "ACCEPTED",
            "producer_actor": "agent:a",
            "independent_verifier": "app/v",
            "evidence_ref": "receipt:urg:1",
            "source_hash": "sha256:" + "4" * 64,
            "claimed_at": "2026-12-29T10:00:00Z",
            "merged_at": "2026-12-29T10:30:00Z",
            "accepted_at": "2026-12-29T11:00:00Z",
        }
    ]
    before = build_bottleneck_report(rec_before, **_base_kwargs())
    after = build_bottleneck_report(rec_after, **_base_kwargs())
    comp = compare_bottleneck_windows(before, after)
    assert comp["schema"] == WINDOW_COMPARISON_SCHEMA
    assert comp["status"] == "COMPARABLE"
    assert comp["deltas"]["accepted_delta"] == 1
    assert comp["deltas"]["wip_delta"] == -1
    assert comp["acceptance_granted"] is False
    assert comp["production_gate"] == "HOLD"

    other_scope = build_bottleneck_report(rec_after, **_base_kwargs(scope_id="other-scope"))
    mismatch = compare_bottleneck_windows(before, other_scope)
    assert mismatch["status"] == "SCOPE_MISMATCH"
    assert mismatch["deltas"] is None


def test_determinism_jsonl_secret_rejection_and_zero_filesystem_writes(tmp_path):
    records = [
        {
            "repo": "wellmanifest/poa",
            "task_id": "p-1",
            "criterion_id": "AC-1",
            "version": "1.0.0",
            "stage": "TESTED",
            "producer_actor": "agent:a",
            "observed_at": "2026-12-29T11:00:00Z",
        }
    ]
    r1 = build_bottleneck_report(records, **_base_kwargs())
    r2 = build_bottleneck_report(list(reversed(records)), **_base_kwargs())
    assert r1["report_digest"] == r2["report_digest"]

    jsonl_lines = [json.loads(line) for line in render_bottleneck_jsonl(r1).splitlines()]
    assert len(jsonl_lines) == 2
    assert jsonl_lines[0]["record_type"] == "summary"
    assert jsonl_lines[1]["record_type"] == "item"

    fake_token = "gh" + "p_" + "A" * 24
    with pytest.raises(ValueError, match="secret_material_forbidden"):
        build_bottleneck_report(
            [{"repo": "x/y", "task_id": fake_token, "stage": "CREATED"}],
            **_base_kwargs(),
        )

    ro_dir = tmp_path / "readonly"
    ro_dir.mkdir()
    os.chmod(ro_dir, stat.S_IRUSR | stat.S_IXUSR)
    old_cwd = os.getcwd()
    try:
        os.chdir(ro_dir)
        out = build_bottleneck_report(records, **_base_kwargs())
        assert out["report_digest"] == r1["report_digest"]
    finally:
        os.chdir(old_cwd)
        os.chmod(ro_dir, stat.S_IRWXU)
    assert list(ro_dir.iterdir()) == []


def _write_snapshot(path, records, **overrides):
    payload = _base_kwargs(**overrides)
    payload["records"] = records
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_cli_bottleneck_report_json_and_jsonl(tmp_path, capsys):
    from cotutorial.cli import main

    snap = _write_snapshot(
        tmp_path / "snap.json",
        [
            {
                "repo": "wellmanifest/poa",
                "task_id": "p-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "TESTED",
                "producer_actor": "agent:a",
                "observed_at": "2026-12-29T11:00:00Z",
            }
        ],
    )
    assert main(["bottleneck-report", "--input", str(snap), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == BOTTLENECK_REPORT_SCHEMA
    assert payload["acceptance_granted"] is False
    assert payload["production_gate"] == "HOLD"

    assert main(["bottleneck-report", "--input", str(snap), "--jsonl"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(lines) == 2
    assert lines[0]["record_type"] == "summary"
    assert lines[1]["record_type"] == "item"


def test_cli_bottleneck_report_compare_after_and_scope_mismatch(tmp_path, capsys):
    from cotutorial.cli import main

    before = _write_snapshot(
        tmp_path / "before.json",
        [
            {
                "repo": "wellmanifest/urg",
                "task_id": "u-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "CLAIMED",
                "producer_actor": "agent:a",
                "observed_at": "2026-12-29T10:00:00Z",
            }
        ],
    )
    after = _write_snapshot(
        tmp_path / "after.json",
        [
            {
                "repo": "wellmanifest/urg",
                "task_id": "u-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "ACCEPTED",
                "producer_actor": "agent:a",
                "independent_verifier": "app/v",
                "evidence_ref": "receipt:urg:1",
                "source_hash": "sha256:" + "4" * 64,
                "claimed_at": "2026-12-29T10:00:00Z",
                "merged_at": "2026-12-29T10:30:00Z",
                "accepted_at": "2026-12-29T11:00:00Z",
            }
        ],
    )
    assert main(["bottleneck-report", "--input", str(before), "--compare-after", str(after), "--json"]) == 0
    comp = json.loads(capsys.readouterr().out)
    assert comp["schema"] == WINDOW_COMPARISON_SCHEMA
    assert comp["status"] == "COMPARABLE"
    assert comp["deltas"]["accepted_delta"] == 1

    other = _write_snapshot(tmp_path / "other.json", [], scope_id="different-scope")
    assert main(["bottleneck-report", "--input", str(before), "--compare-after", str(other), "--json"]) == 0
    mismatch = json.loads(capsys.readouterr().out)
    assert mismatch["status"] == "SCOPE_MISMATCH"
    assert mismatch["deltas"] is None

    assert main(["bottleneck-report", "--input", str(before), "--compare-after", str(after), "--jsonl", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "bottleneck_report_failed"


def test_cli_bottleneck_report_rejects_symlink_missing_and_secret(tmp_path, capsys):
    from cotutorial.cli import main

    real = _write_snapshot(tmp_path / "real.json", [])
    link = tmp_path / "link.json"
    link.symlink_to(real)
    assert main(["bottleneck-report", "--input", str(link), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["detail"] == "snapshot_must_be_regular_file"

    assert main(["bottleneck-report", "--input", str(tmp_path / "missing.json"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "bottleneck_report_failed"

    secret_snap = _write_snapshot(
        tmp_path / "secret.json",
        [{"repo": "x/y", "task_id": "gh" + "p_" + "A" * 24, "stage": "CREATED"}],
    )
    assert main(["bottleneck-report", "--input", str(secret_snap), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["detail"] == "secret_material_forbidden"


def test_project_bottleneck_records_from_report_urg_and_planfile():
    from cotutorial.bottleneck_report import project_bottleneck_records

    records = project_bottleneck_records(
        readback_receipts=[
            {
                "repository": "wellmanifest/report",
                "taskId": "r-22",
                "criterionId": "AC-1",
                "version": "1.0.0",
                "status": "ACCEPTED",
                "actor": "agent:builder",
                "verifier": "app/ifuri-validator-agent",
                "evidenceRef": "receipt:report:22",
                "evidenceSha256": "sha256:" + "1" * 64,
                "claimedAt": "2026-12-29T10:00:00Z",
                "mergedAt": "2026-12-29T10:20:00Z",
                "acceptedAt": "2026-12-29T10:40:00Z",
            }
        ],
        urg_criterion_gaps={
            "gap_count": 0,
            "rows": [
                {
                    "repository": "wellmanifest/urg",
                    "taskId": "u-10",
                    "criterionId": "AC-2",
                    "version": "1.0.0",
                    "gap_code": "GAP-CRIT-MISSING-EVIDENCE-REF",
                    "actor": "agent:a",
                    "observedAt": "2026-12-29T10:30:00Z",
                }
            ],
        },
        urg_file_audits=[
            {
                "repository": "wellmanifest/poa",
                "taskId": "p-1",
                "criterionId": "AC-1",
                "version": "1.0.0",
                "status": "VERIFIED",
                "actor": "agent:a",
                "evidenceRef": "file:poa.json",
                "sha256": "sha256:" + "2" * 64,
                "observedAt": "2026-12-29T10:30:00Z",
            },
            {
                "repository": "wellmanifest/poa",
                "taskId": "p-2",
                "criterionId": "AC-2",
                "version": "1.0.0",
                "status": "HASH_MISMATCH",
                "actor": "agent:a",
                "observedAt": "2026-12-29T10:30:00Z",
            },
            {
                "repository": "wellmanifest/poa",
                "taskId": "p-3",
                "criterionId": "AC-3",
                "version": "1.0.0",
                "status": "ABSENT",
                "actor": "agent:a",
                "observedAt": "2026-12-29T10:30:00Z",
            },
        ],
        planfile_tasks=[
            {
                "repository": "semcod/planfile",
                "id": "pf-1",
                "criterionId": "AC-1",
                "version": "1.0.0",
                "status": "DONE",
                "actor": "agent:a",
                "mergedAt": "2026-12-29T10:15:00Z",
            }
        ],
    )
    report = build_bottleneck_report(records, **_base_kwargs())
    assert report["stage_counts"]["ACCEPTED"] == 1
    assert report["stage_counts"]["EVIDENCE_BOUND"] == 1
    assert report["stage_counts"]["UNKNOWN"] == 4
    assert report["acceptance_granted"] is False
    assert report["production_gate"] == "HOLD"

    by_task = {item["task_id"]: item for item in report["items"]}
    assert "missing_evidence_ref" in by_task["u-10"]["blockers"]
    assert by_task["p-1"]["stage"] == "EVIDENCE_BOUND"
    assert "hash_mismatch" in by_task["p-2"]["blockers"]
    assert "missing_evidence_ref" in by_task["p-3"]["blockers"]
    assert by_task["pf-1"]["stage"] == "UNKNOWN"
    assert "missing_timestamp" in by_task["pf-1"]["blockers"]


def test_project_bottleneck_records_rejects_secrets():
    from cotutorial.bottleneck_report import project_bottleneck_records

    with pytest.raises(ValueError, match="secret_material_forbidden"):
        project_bottleneck_records(
            urg_criterion_gaps=[{"taskId": "gh" + "p_" + "B" * 24, "gap_code": "GAP-CRIT-MISSING-EVIDENCE-REF"}]
        )


def test_lead_time_validity_and_waiting_summary_attribution():
    no_lt_report = build_bottleneck_report(
        [
            {
                "repo": "wellmanifest/urg",
                "task_id": "u-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "TESTED",
                "producer_actor": "agent:builder",
                "observed_at": "2026-12-29T10:30:00Z",
            },
            {
                "repo": "wellmanifest/report",
                "task_id": "r-1",
                "criterion_id": "AC-2",
                "version": "1.0.0",
                "stage": "UNKNOWN",
                "producer_actor": "agent:doc",
                "blockers": ["missing_evidence_ref"],
                "observed_at": "2026-12-29T10:10:00Z",
            },
            {
                "repo": "semcod/planfile",
                "task_id": "pf-1",
                "criterion_id": "AC-3",
                "version": "1.0.0",
                "stage": "UNKNOWN",
                "producer_actor": "agent:pf",
                "blockers": ["missing_text"],
                "observed_at": "2026-12-29T10:20:00Z",
            },
            {
                "repo": "wellmanifest/poa",
                "task_id": "p-ok",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "ACCEPTED",
                "producer_actor": "agent:builder",
                "independent_verifier": "app/validator",
                "evidence_ref": "receipt:poa:27",
                "source_hash": "sha256:" + "5" * 64,
            },
        ],
        **_base_kwargs(),
    )
    assert no_lt_report["metrics"]["lead_time_measurement_valid"] is False
    assert no_lt_report["metrics"]["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    waiting = {(row["waiting_owner"], row["waiting_step"]): row for row in no_lt_report["waiting_summary"]}
    assert ("UNASSIGNED_INDEPENDENT_VERIFIER", "independent_acceptance") in waiting
    assert ("agent:doc", "evidence_binding") in waiting
    assert ("agent:pf", "criterion_text_resolution") in waiting
    assert all(row["waiting_owner"] != "app/validator" for row in no_lt_report["waiting_summary"])
    assert sum(row["count"] for row in no_lt_report["waiting_summary"]) == 3

    measured_report = build_bottleneck_report(
        [
            {
                "repo": "wellmanifest/poa",
                "task_id": "p-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "MERGED",
                "producer_actor": "agent:builder",
                "claimed_at": "2026-12-29T10:00:00Z",
                "merged_at": "2026-12-29T10:30:00Z",
            }
        ],
        **_base_kwargs(),
    )
    assert measured_report["metrics"]["lead_time_measurement_valid"] is True
    assert measured_report["metrics"]["lead_time_status"] == "MEASURED"


def test_compare_windows_cohort_summary_and_lead_time_status():
    before = build_bottleneck_report(
        [
            {
                "repo": "wellmanifest/urg",
                "task_id": "u-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "CLAIMED",
                "producer_actor": "agent:a",
                "observed_at": "2026-12-29T10:00:00Z",
            },
            {
                "repo": "wellmanifest/report",
                "task_id": "r-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "TESTED",
                "producer_actor": "agent:b",
                "observed_at": "2026-12-29T10:05:00Z",
            },
        ],
        **_base_kwargs(),
    )
    after = build_bottleneck_report(
        [
            {
                "repo": "wellmanifest/urg",
                "task_id": "u-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "MERGED",
                "producer_actor": "agent:a",
                "claimed_at": "2026-12-29T10:00:00Z",
                "merged_at": "2026-12-29T10:20:00Z",
            },
            {
                "repo": "wellmanifest/report",
                "task_id": "r-1",
                "criterion_id": "AC-1",
                "version": "1.0.0",
                "stage": "ACCEPTED",
                "producer_actor": "agent:b",
                "independent_verifier": "app/validator",
                "evidence_ref": "receipt:report:22",
                "source_hash": "sha256:" + "8" * 64,
                "claimed_at": "2026-12-29T10:05:00Z",
                "merged_at": "2026-12-29T10:15:00Z",
                "accepted_at": "2026-12-29T10:35:00Z",
            },
            {
                "repo": "semcod/planfile",
                "task_id": "pf-new",
                "criterion_id": "AC-9",
                "version": "1.0.0",
                "stage": "CREATED",
                "producer_actor": "agent:c",
                "observed_at": "2026-12-29T10:40:00Z",
            },
        ],
        **_base_kwargs(),
    )
    comp = compare_bottleneck_windows(before, after)
    assert comp["status"] == "COMPARABLE"
    assert comp["lead_time_measurement_valid"] is False
    assert comp["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    cohort = comp["cohort_summary"]
    assert cohort["before_count"] == 2
    assert cohort["after_count"] == 3
    assert cohort["matched_count"] == 2
    assert cohort["added_count"] == 1
    assert cohort["removed_count"] == 0
    assert cohort["same_cohort"] is False
    assert cohort["matched_cohort_deltas"] == {
        "accepted_delta": 1,
        "wip_delta": -1,
        "stage_advancements": 2,
        "stage_regressions": 0,
    }
    assert cohort["before_lead_time_valid_count"] == 0
    assert cohort["after_lead_time_valid_count"] == 2

    mismatch = compare_bottleneck_windows(
        before,
        build_bottleneck_report([], **_base_kwargs(scope_id="other-scope")),
    )
    assert mismatch["status"] == "SCOPE_MISMATCH"
    assert mismatch["cohort_summary"] is None
    assert mismatch["lead_time_measurement_valid"] is False
    assert mismatch["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"


def test_cli_bottleneck_report_source_flags_and_snapshot_sources(tmp_path, capsys):
    from cotutorial.cli import main

    snap = tmp_path / "snap_sources.json"
    meta = _base_kwargs()
    meta["sources"] = {
        "planfile_tasks": [
            {
                "repository": "semcod/planfile",
                "id": "pf-1",
                "criterionId": "AC-1",
                "version": "1.0.0",
                "status": "DONE",
                "actor": "agent:pf",
            }
        ]
    }
    snap.write_text(json.dumps(meta), encoding="utf-8")

    receipts = tmp_path / "receipts.json"
    receipts.write_text(
        json.dumps(
            {
                "receipts": [
                    {
                        "repository": "wellmanifest/report",
                        "taskId": "r-1",
                        "criterionId": "AC-1",
                        "version": "1.0.0",
                        "status": "TESTED",
                        "actor": "agent:r",
                        "observedAt": "2026-12-29T10:15:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    gaps = tmp_path / "gaps.json"
    gaps.write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "repository": "wellmanifest/urg",
                        "taskId": "u-1",
                        "criterionId": "AC-2",
                        "version": "1.0.0",
                        "gap_code": "GAP-CRIT-MISSING-EVIDENCE-REF",
                        "actor": "agent:u",
                        "observedAt": "2026-12-29T10:20:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    audits = tmp_path / "audits.json"
    audits.write_text(
        json.dumps(
            [
                {
                    "repository": "wellmanifest/poa",
                    "taskId": "p-1",
                    "criterionId": "AC-1",
                    "version": "1.0.0",
                    "status": "VERIFIED",
                    "actor": "agent:p",
                    "evidenceRef": "file:poa.json",
                    "sha256": "sha256:" + "3" * 64,
                    "observedAt": "2026-12-29T10:25:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )

    rc = main(
        [
            "bottleneck-report",
            "--input",
            str(snap),
            "--readback-receipts",
            str(receipts),
            "--urg-gaps",
            str(gaps),
            "--urg-audits",
            str(audits),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["metrics"]["unique_items"] == 4
    assert payload["metrics"]["accepted_count"] == 0
    assert payload["metrics"]["lead_time_measurement_valid"] is False
    assert payload["metrics"]["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    assert payload["waiting_summary"]

    # Reject symlink source file and external source flags combined with --compare-after
    link = tmp_path / "gaps_link.json"
    link.symlink_to(gaps)
    assert main(["bottleneck-report", "--input", str(snap), "--urg-gaps", str(link), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["detail"] == "snapshot_must_be_regular_file"

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap),
                "--compare-after",
                str(snap),
                "--urg-gaps",
                str(gaps),
                "--json",
            ]
        )
        == 2
    )
    assert (
        json.loads(capsys.readouterr().out)["detail"]
        == "source_flags_not_supported_with_compare_after"
    )


def test_urg_v1alpha1_evaluations_and_task_audits_projection_and_cli(tmp_path, capsys):
    from cotutorial.bottleneck_report import project_bottleneck_records
    from cotutorial.cli import main

    urg_eval_payload = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": "2026-12-29T13:29:48Z",
        "status": "UNKNOWN",
        "evaluations": [
            {
                "criterion_id": "cotutorial/docs/ct-01#primary:fb6d132c844b7cd6",
                "task_ref": "cotutorial/docs/ct-01",
                "review_label": "P01",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
            {
                "criterion_id": "wellmanifest/report/r-1#c2:abcd",
                "task_ref": "wellmanifest/report/r-1",
                "version": 2,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-TEXT"],
            },
        ],
    }
    records_eval = project_bottleneck_records(urg_file_audits=urg_eval_payload)
    rep_eval = build_bottleneck_report(records_eval, **_base_kwargs(observed_at="2026-12-29T14:00:00Z"))
    assert rep_eval["metrics"]["unique_items"] == 2
    assert rep_eval["metrics"]["accepted_count"] == 0
    assert rep_eval["metrics"]["lead_time_measurement_valid"] is False
    assert rep_eval["metrics"]["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    by_crit = {item["criterion_id"]: item for item in rep_eval["items"]}
    ct = by_crit["cotutorial/docs/ct-01#primary:fb6d132c844b7cd6"]
    assert ct["repo"] == "cotutorial/docs"
    assert ct["task_id"] == "ct-01"
    assert ct["version"] == "1"
    assert "missing_evidence_ref" in ct["blockers"]
    assert ct["waiting_step"] == "evidence_binding"
    wm = by_crit["wellmanifest/report/r-1#c2:abcd"]
    assert wm["repo"] == "wellmanifest/report"
    assert wm["task_id"] == "r-1"
    assert "missing_text" in wm["blockers"]
    assert wm["waiting_step"] == "criterion_text_resolution"

    urg_task_payload = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": "2026-12-29T13:29:48Z",
        "task_audits": [
            {
                "task_ref": "anonflow-com/anonflow-handoff/tc-12",
                "evidence_ref": None,
                "file_status": "MISSING_REF",
                "file_sha256": None,
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
            {
                "task_ref": "wellmanifest/poa/p-27",
                "evidence_ref": "file:poa.json",
                "file_status": "VERIFIED",
                "file_sha256": "a" * 64,
                "gap_codes": [],
            },
        ],
    }
    records_task = project_bottleneck_records(urg_file_audits=urg_task_payload)
    rep_task = build_bottleneck_report(records_task, **_base_kwargs(observed_at="2026-12-29T14:00:00Z"))
    by_task = {item["task_id"]: item for item in rep_task["items"]}
    assert by_task["tc-12"]["repo"] == "anonflow-com/anonflow-handoff"
    assert "missing_evidence_ref" in by_task["tc-12"]["blockers"]
    assert by_task["p-27"]["stage"] == "EVIDENCE_BOUND"
    assert by_task["p-27"]["source_hash"] == "a" * 64

    snap = tmp_path / "r657_snap.json"
    snap.write_text(json.dumps(_base_kwargs(observed_at="2026-12-29T14:00:00Z")), encoding="utf-8")
    audit_file = tmp_path / "urg_v1alpha1.json"
    audit_file.write_text(json.dumps(urg_eval_payload), encoding="utf-8")
    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap),
                "--urg-audits",
                str(audit_file),
                "--json",
            ]
        )
        == 0
    )
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["metrics"]["unique_items"] == 2
    assert cli_out["metrics"]["accepted_count"] == 0
    assert cli_out["metrics"]["lead_time_measurement_valid"] is False
    assert cli_out["metrics"]["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    assert cli_out["metrics"]["unknown_timestamp_count"] == 0
    assert cli_out["waiting_summary"]
    assert cli_out["acceptance_granted"] is False
    assert cli_out["production_gate"] == "HOLD"


def test_priority43_and_lane_e_consolidated_readback_three_source_cli(tmp_path, capsys):
    from cotutorial.bottleneck_report import project_bottleneck_records
    from cotutorial.cli import main

    priority43 = [
        {
            "criterion_id": "cotutorial/docs/ct-01#r6101-reuse:507c08804d001411",
            "task": "cotutorial/docs/ct-01",
            "textSHA": "507c08804d001411db2530bbc583515d3f315f3d88c63771124346da76e6d952",
            "status": "UNKNOWN",
            "gaps": [
                "NO_BOUND_EVIDENCE",
                "NO_INDEPENDENT_VERIFIER",
                "TEXT_MISSING",
                "REGISTER_DIFF",
                "PROPOSAL_DIFF",
            ],
        }
    ]
    lane_e = {
        "schema": "atlas.r656-lane-e-consolidated-readback/v1",
        "consolidated_result": {
            "schema": "wellmanifest.report/multi-agent-readback/v1",
            "receipts": [
                {
                    "ticketRef": "cotutorial/cotutorial/ticket-293",
                    "repo": "cotutorial/cotutorial",
                    "head": "8bba812244dda0aa6b982dc18a2f5fb2735005ee",
                    "agentRef": "agent:antigravity-readback",
                    "timestamp": "2026-12-29T13:29:48Z",
                    "status": "TESTED",
                    "evidenceRef": "r656-tracks/lane-f.json",
                    "evidenceSha256": "5d3d915bd6fe040aef831c17ea928a6ad049c5317ae43d3199d1a6b6be5520e4",
                    "gaps": [],
                }
            ],
        },
    }
    urg_audit = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": "2026-12-29T13:29:48Z",
        "evaluations": [
            {
                "criterion_id": "wellmanifest/urg/u-1#c1:deadbeef",
                "task_ref": "wellmanifest/urg/u-1",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            }
        ],
    }

    records = project_bottleneck_records(
        readback_receipts=lane_e,
        urg_criterion_gaps=priority43,
        urg_file_audits=urg_audit,
    )
    rep = build_bottleneck_report(records, **_base_kwargs(observed_at="2026-12-29T14:00:00Z"))
    assert rep["metrics"]["unique_items"] == 3
    assert rep["metrics"]["accepted_count"] == 0
    by_task = {item["task_id"]: item for item in rep["items"]}
    assert by_task["ct-01"]["repo"] == "cotutorial/docs"
    assert by_task["ct-01"]["source_hash"] == priority43[0]["textSHA"]
    assert {
        "missing_evidence_ref",
        "missing_independent_verifier",
        "missing_text",
        "contract_conflict",
    }.issubset(set(by_task["ct-01"]["blockers"]))
    assert by_task["ticket-293"]["stage"] == "TESTED"
    assert by_task["ticket-293"]["waiting_owner"] == "UNASSIGNED_INDEPENDENT_VERIFIER"
    assert by_task["ticket-293"]["waiting_step"] == "independent_acceptance"

    snap = tmp_path / "snap3.json"
    snap.write_text(json.dumps(_base_kwargs(observed_at="2026-12-29T14:00:00Z")), encoding="utf-8")
    rb_file = tmp_path / "lane_e.json"
    rb_file.write_text(json.dumps(lane_e), encoding="utf-8")
    gap_file = tmp_path / "p43.json"
    gap_file.write_text(json.dumps(priority43), encoding="utf-8")
    audit_file = tmp_path / "urg.json"
    audit_file.write_text(json.dumps(urg_audit), encoding="utf-8")

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap),
                "--readback-receipts",
                str(rb_file),
                "--urg-gaps",
                str(gap_file),
                "--urg-audits",
                str(audit_file),
                "--json",
            ]
        )
        == 0
    )
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["metrics"]["total_records"] == 3
    assert cli_out["metrics"]["accepted_count"] == 0
    assert cli_out["metrics"]["lead_time_measurement_valid"] is False
    assert cli_out["metrics"]["lead_time_status"] == "NO_VALID_LEAD_TIME_MEASUREMENT"
    assert cli_out["acceptance_granted"] is False
    assert cli_out["production_gate"] == "HOLD"


def test_task_backlog_summary_ranking_and_determinism():
    records = [
        {
            "repo": "wellmanifest/report",
            "task_id": "t-small",
            "criterion_id": "c-1",
            "version": "1",
            "stage": "UNKNOWN",
            "producer_actor": "agent:doc",
            "blockers": ["missing_text"],
            "observed_at": "2026-12-29T10:00:00Z",
        },
        {
            "repo": "wellmanifest/urg",
            "task_id": "t-big",
            "criterion_id": "c-1",
            "version": "1",
            "stage": "UNKNOWN",
            "producer_actor": "agent:urg",
            "blockers": ["missing_evidence_ref"],
            "observed_at": "2026-12-29T10:00:00Z",
        },
        {
            "repo": "wellmanifest/urg",
            "task_id": "t-big",
            "criterion_id": "c-2",
            "version": "1",
            "stage": "TESTED",
            "producer_actor": "agent:urg",
            "observed_at": "2026-12-29T10:15:00Z",
        },
        {
            "repo": "wellmanifest/urg",
            "task_id": "t-big",
            "criterion_id": "c-3",
            "version": "1",
            "stage": "ACCEPTED",
            "producer_actor": "agent:urg",
            "independent_verifier": "app/validator",
            "evidence_ref": "receipt:urg:16",
            "source_hash": "sha256:" + "1" * 64,
        },
        {
            "repo": "wellmanifest/poa",
            "task_id": "t-done",
            "criterion_id": "c-1",
            "version": "1",
            "stage": "ACCEPTED",
            "producer_actor": "agent:poa",
            "independent_verifier": "app/validator",
            "evidence_ref": "receipt:poa:27",
            "source_hash": "sha256:" + "2" * 64,
        },
    ]
    r1 = build_bottleneck_report(records, **_base_kwargs())
    r2 = build_bottleneck_report(list(reversed(records)), **_base_kwargs())
    assert r1["report_digest"] == r2["report_digest"]
    backlog = r1["task_backlog_summary"]
    assert [(row["repo"], row["task_id"], row["blocked_criteria_count"]) for row in backlog] == [
        ("wellmanifest/urg", "t-big", 2),
        ("wellmanifest/report", "t-small", 1),
    ]
    big = backlog[0]
    assert big["total_criteria"] == 3
    assert big["accepted_criteria_count"] == 1
    assert big["has_missing_evidence_ref"] is True
    assert big["has_missing_text"] is False
    assert big["waiting_owners"] == ["UNASSIGNED_INDEPENDENT_VERIFIER", "agent:urg"]
    assert big["waiting_steps"] == ["evidence_binding", "independent_acceptance"]
    assert backlog[1]["has_missing_text"] is True


def test_project_and_cli_preserve_urg_evidence_bound_and_valid_json_bound(tmp_path, capsys):
    from cotutorial.bottleneck_report import project_bottleneck_records
    from cotutorial.cli import main

    # Direct projection preserves both evaluations[].status=EVIDENCE_BOUND and task_audits[].file_status=VALID_JSON_BOUND
    eval_audit = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": "2026-12-29T14:26:00Z",
        "evaluations": [
            {
                "criterion_id": "wellmanifest/uriprocess/ur-01#primary:bf37a4b65351e835",
                "task_ref": "wellmanifest/uriprocess/ur-01",
                "version": 1,
                "status": "EVIDENCE_BOUND",
                "gap_codes": [],
            },
            {
                "criterion_id": "wellmanifest/urg/u-1#c1:deadbeef",
                "task_ref": "wellmanifest/urg/u-1",
                "version": 1,
                "status": "UNKNOWN",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
        ],
    }
    task_audit = {
        "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
        "as_of": "2026-12-29T14:26:00Z",
        "task_audits": [
            {
                "task_ref": "wellmanifest/dsl/dsl-02",
                "evidence_ref": "wellmanifest/dsl/docs/evidence/PR-58.json",
                "file_status": "VALID_JSON_BOUND",
                "file_sha256": "6e2e6b8d9937" + "0" * 52,
                "gap_codes": [],
            },
            {
                "task_ref": "wellmanifest/urg/u-2",
                "evidence_ref": None,
                "file_status": "MISSING_REF",
                "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
            },
        ],
    }

    projected_evals = project_bottleneck_records(urg_file_audits=eval_audit)
    by_cid = {row["criterion_id"]: row for row in projected_evals}
    assert by_cid["wellmanifest/uriprocess/ur-01#primary:bf37a4b65351e835"]["stage"] == "EVIDENCE_BOUND"
    assert by_cid["wellmanifest/uriprocess/ur-01#primary:bf37a4b65351e835"]["blockers"] == []
    assert by_cid["wellmanifest/urg/u-1#c1:deadbeef"]["stage"] == "UNKNOWN"
    assert "missing_evidence_ref" in by_cid["wellmanifest/urg/u-1#c1:deadbeef"]["blockers"]

    projected_tasks = project_bottleneck_records(urg_file_audits=task_audit)
    by_task = {row["task_id"]: row for row in projected_tasks}
    assert by_task["dsl-02"]["stage"] == "EVIDENCE_BOUND"
    assert by_task["dsl-02"]["blockers"] == []
    assert by_task["u-2"]["stage"] == "UNKNOWN"
    assert "missing_evidence_ref" in by_task["u-2"]["blockers"]

    snap = tmp_path / "snap_bound.json"
    snap.write_text(json.dumps(_base_kwargs(observed_at="2026-12-29T14:26:00Z")), encoding="utf-8")
    urg_file = tmp_path / "urg_bound.json"
    urg_file.write_text(json.dumps(eval_audit), encoding="utf-8")

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap),
                "--urg-audits",
                str(urg_file),
                "--json",
            ]
        )
        == 0
    )
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["metrics"]["total_records"] == 2
    assert cli_out["metrics"]["wip_count"] == 1
    assert cli_out["metrics"]["accepted_count"] == 0
    assert cli_out["acceptance_granted"] is False
    assert cli_out["production_gate"] == "HOLD"


def test_render_bottleneck_markdown_report_determinism_escaping_and_guards():
    from cotutorial.bottleneck_report import (
        build_bottleneck_report,
        render_bottleneck_markdown,
    )

    kwargs = _base_kwargs(
        observed_at="2026-12-29T14:26:00Z",
        records=[
            {
                "repo": "wellmanifest/urg",
                "task_id": "task|pipe\nline",
                "criterion_id": "c-1",
                "stage": "UNKNOWN",
                "blockers": ["missing_text"],
                "waiting_owner": "agent:urg",
                "waiting_step": "criterion_text",
                "observed_at": "2026-12-29T14:20:00Z",
            }
        ],
        causal_hypotheses=["Backlog driven by missing text"],
    )
    report = build_bottleneck_report(**kwargs)
    md1 = render_bottleneck_markdown(report)
    md2 = render_bottleneck_markdown(report)
    assert md1 == md2
    assert md1.endswith("\n") and not md1.endswith("\n\n")
    assert report["report_digest"] in md1
    assert "`production_gate`: `HOLD`" in md1
    assert "`execution_allowed`: `false`" in md1
    assert "`acceptance_granted`: `false`" in md1
    assert "NO_VALID_LEAD_TIME_MEASUREMENT" in md1
    assert "## Top Task Backlog" in md1
    assert "## Waiting Summary" in md1
    assert "## Blocker Summary" in md1
    assert "## Causal Hypotheses" in md1
    assert r"task\|pipe line" in md1
    assert "Backlog driven by missing text" in md1

    with pytest.raises(ValueError, match="invalid_report_or_comparison_schema"):
        render_bottleneck_markdown({"schema": "unknown/v0"})

    secret_token = "gh" + "p_" + "A" * 24
    tampered = dict(report)
    tampered["scope_id"] = secret_token
    with pytest.raises(ValueError, match="secret_material_forbidden"):
        render_bottleneck_markdown(tampered)


def test_cli_bottleneck_report_markdown_single_compare_and_flag_conflicts(tmp_path, capsys):
    from cotutorial.bottleneck_report import (
        build_bottleneck_report,
        compare_bottleneck_windows,
        render_bottleneck_markdown,
    )
    from cotutorial.cli import main

    before_kwargs = _base_kwargs(
        observed_at="2026-12-29T14:26:00Z",
        records=[
            {
                "repo": "wellmanifest/urg",
                "task_id": "ur-01",
                "criterion_id": "c-1",
                "stage": "UNKNOWN",
                "blockers": ["missing_evidence_ref"],
                "waiting_owner": "agent:urg",
                "waiting_step": "evidence_binding",
                "observed_at": "2026-12-29T14:20:00Z",
            }
        ],
    )
    after_kwargs = _base_kwargs(
        observed_at="2026-12-29T14:56:00Z",
        records=[
            {
                "repo": "wellmanifest/urg",
                "task_id": "ur-01",
                "criterion_id": "c-1",
                "stage": "EVIDENCE_BOUND",
                "blockers": [],
                "observed_at": "2026-12-29T14:50:00Z",
            }
        ],
    )
    snap_b = tmp_path / "before.json"
    snap_a = tmp_path / "after.json"
    snap_b.write_text(json.dumps(before_kwargs), encoding="utf-8")
    snap_a.write_text(json.dumps(after_kwargs), encoding="utf-8")

    assert main(["bottleneck-report", "--input", str(snap_b), "--markdown"]) == 0
    out_single = capsys.readouterr().out
    expected_single = render_bottleneck_markdown(build_bottleneck_report(**before_kwargs))
    assert out_single == expected_single

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap_b),
                "--compare-after",
                str(snap_a),
                "--markdown",
            ]
        )
        == 0
    )
    out_cmp = capsys.readouterr().out
    expected_cmp = render_bottleneck_markdown(
        compare_bottleneck_windows(
            build_bottleneck_report(**before_kwargs),
            build_bottleneck_report(**after_kwargs),
        )
    )
    assert out_cmp == expected_cmp
    assert "# Bottleneck Window Comparison:" in out_cmp
    assert "## Window Deltas" in out_cmp
    assert "## Cohort Summary" in out_cmp

    assert main(["bottleneck-report", "--input", str(snap_b), "--markdown", "--json"]) == 2
    capsys.readouterr()
    assert main(["bottleneck-report", "--input", str(snap_b), "--markdown", "--jsonl"]) == 2
    capsys.readouterr()
    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap_b),
                "--compare-after",
                str(snap_a),
                "--jsonl",
            ]
        )
        == 2
    )
    capsys.readouterr()


def test_cli_bottleneck_report_compare_after_with_after_source_flags_json_and_markdown(
    tmp_path, capsys
):
    from cotutorial.cli import main

    snap_before = tmp_path / "snap_before.json"
    snap_after = tmp_path / "snap_after.json"
    snap_before.write_text(
        json.dumps(_base_kwargs(observed_at="2026-12-29T14:26:00Z")),
        encoding="utf-8",
    )
    snap_after.write_text(
        json.dumps(_base_kwargs(observed_at="2026-12-29T14:56:00Z")),
        encoding="utf-8",
    )
    audits_before = tmp_path / "audits_before.json"
    audits_after = tmp_path / "audits_after.json"
    audits_before.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
                "as_of": "2026-12-29T14:26:00Z",
                "evaluations": [
                    {
                        "criterion_id": "wellmanifest/uriprocess/ur-01#c1:deadbeef",
                        "task_ref": "wellmanifest/uriprocess/ur-01",
                        "version": 1,
                        "status": "UNKNOWN",
                        "gap_codes": ["GAP-CRIT-MISSING-EVIDENCE-REF"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    audits_after.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
                "as_of": "2026-12-29T14:56:00Z",
                "evaluations": [
                    {
                        "criterion_id": "wellmanifest/uriprocess/ur-01#c1:deadbeef",
                        "task_ref": "wellmanifest/uriprocess/ur-01",
                        "version": 1,
                        "status": "EVIDENCE_BOUND",
                        "gap_codes": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap_before),
                "--urg-audits",
                str(audits_before),
                "--compare-after",
                str(snap_after),
                "--after-urg-audits",
                str(audits_after),
                "--json",
            ]
        )
        == 0
    )
    cmp_json = json.loads(capsys.readouterr().out)
    assert cmp_json["status"] == "COMPARABLE"
    assert cmp_json["cohort_summary"]["same_cohort"] is True
    assert cmp_json["cohort_summary"]["before_count"] == 1
    assert cmp_json["cohort_summary"]["after_count"] == 1
    assert cmp_json["cohort_summary"]["matched_cohort_deltas"]["stage_advancements"] == 1
    assert cmp_json["production_gate"] == "HOLD"

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap_before),
                "--urg-audits",
                str(audits_before),
                "--compare-after",
                str(snap_after),
                "--after-urg-audits",
                str(audits_after),
                "--markdown",
            ]
        )
        == 0
    )
    cmp_md = capsys.readouterr().out
    assert "# Bottleneck Window Comparison:" in cmp_md
    assert "## Cohort Summary" in cmp_md
    assert "`production_gate`: `HOLD`" in cmp_md


def test_cli_bottleneck_report_after_source_flags_require_compare_after(tmp_path, capsys):
    from cotutorial.cli import main

    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps(_base_kwargs(observed_at="2026-12-29T14:26:00Z")), encoding="utf-8")
    audits = tmp_path / "audits.json"
    audits.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
                "as_of": "2026-12-29T14:26:00Z",
                "evaluations": [],
            }
        ),
        encoding="utf-8",
    )

    assert (
        main(
            [
                "bottleneck-report",
                "--input",
                str(snap),
                "--after-urg-audits",
                str(audits),
                "--json",
            ]
        )
        == 2
    )
    assert (
        json.loads(capsys.readouterr().out)["detail"]
        == "after_source_flags_require_compare_after"
    )
