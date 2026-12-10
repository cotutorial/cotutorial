"""A receipt can be checked without trusting the process that wrote it (ticket-055)."""

from __future__ import annotations

import json
from pathlib import Path

from cotutorial.run_receipt import build_run_receipt, verify_run_receipt, write_run_receipt
from tests.test_run_receipt import _tutorial


def _receipt_file(tmp_path: Path) -> Path:
    run = type(
        "R",
        (),
        {
            "run_id": "run_verify",
            "plan_hash": "abc123",
            "overall_status": "completed",
            "step_results": {
                "probe": {"status": "passed", "message": "ok", "commands": [{"command": "git status", "exit": 0, "stdoutSha256": "b" * 64}]},
                "gate": {"status": "awaiting_human", "message": "human boundary"},
            },
        },
    )()
    return write_run_receipt(tmp_path / "receipt.json", build_run_receipt(_tutorial(), run))


def test_untouched_receipt_verifies(tmp_path: Path) -> None:
    report = verify_run_receipt(_receipt_file(tmp_path))

    assert report["ok"] is True
    assert report["digestMatches"] is True
    assert report["schemaMatches"] is True
    assert report["steps"] == 2
    assert report["errors"] == []
    assert "never approval" in report["note"]


def test_tampered_body_is_reported_as_digest_mismatch(tmp_path: Path) -> None:
    path = _receipt_file(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["steps"][0]["outcome"] = "passed-everything"
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    report = verify_run_receipt(path)

    assert report["ok"] is False
    assert report["digestMatches"] is False
    assert any("digest mismatch" in error for error in report["errors"])


def test_unexpected_schema_and_missing_fields_are_reported(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"schema": "something/else", "steps": [{"id": "s1"}]}), encoding="utf-8")

    report = verify_run_receipt(path)

    assert report["ok"] is False
    assert report["schemaMatches"] is False
    joined = " ".join(report["errors"])
    assert "unexpected schema" in joined
    assert "missing" in joined


def test_claimed_signature_is_not_believed(tmp_path: Path) -> None:
    path = tmp_path / "signed.json"
    path.write_text(json.dumps({"schema": "cotutorial.run-receipt/v1", "steps": [], "signature": "ed25519:deadbeef"}), encoding="utf-8")

    report = verify_run_receipt(path)

    assert report["ok"] is False
    assert any("does not validate signatures" in error for error in report["errors"])


def test_symlink_path_is_refused(tmp_path: Path) -> None:
    target = _receipt_file(tmp_path)
    link = tmp_path / "link.json"
    link.symlink_to(target)

    report = verify_run_receipt(link)

    assert report["ok"] is False
    assert any("symlink" in error for error in report["errors"])
