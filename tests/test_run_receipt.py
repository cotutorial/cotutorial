"""Run receipts as governance evidence (ticket-049)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.run_receipt import RECEIPT_SCHEMA, build_run_receipt, write_run_receipt


def _tutorial() -> Tutorial:
    return Tutorial(
        id="receipt-demo",
        title="Receipt demo",
        summary="One machine probe and one human boundary",
        steps=[
            TutorialStep(
                id="probe",
                title="probe",
                actor="machine",
                kind="read",
                description="machine observation without a configured probe",
            ),
            TutorialStep(
                id="gate",
                title="gate",
                actor="human",
                kind="manual",
                description="human boundary",
            ),
        ],
    )


def test_run_writes_receipt_with_plan_and_step_outcomes(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("COTUTORIAL_RECEIPT_ACTOR", raising=False)
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: _tutorial())
    target = tmp_path / "receipt.json"

    _, run = runner.run_tutorial("receipt-demo", receipt_out=str(target))

    assert target.is_file()
    receipt = json.loads(target.read_text(encoding="utf-8"))
    assert receipt["schema"] == RECEIPT_SCHEMA
    assert receipt["planSha256"] == run.plan_hash
    assert receipt["runId"] == run.run_id
    assert [s["id"] for s in receipt["steps"]] == ["probe", "gate"]
    assert receipt["steps"][1]["outcome"] == "awaiting_human"
    assert receipt["steps"][0]["probe"] is None
    assert receipt["signature"] is None
    assert "evidence only" in receipt["signatureNote"]
    assert receipt["digest"].startswith("sha256:")
    assert receipt["actor"] == {"identity": None, "source": "unset"}


def test_receipt_records_declared_actor(monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_RECEIPT_ACTOR", "pa:deadbeef")
    tutorial = _tutorial()
    run = type("R", (), {"run_id": "run_x", "plan_hash": "abc", "overall_status": "awaiting_human", "step_results": {}})()
    receipt = build_run_receipt(tutorial, run)

    assert receipt["actor"] == {"identity": "pa:deadbeef", "source": "COTUTORIAL_RECEIPT_ACTOR"}
    assert receipt["steps"][0]["outcome"] == "pending"


def test_receipt_carries_executed_commands_without_raw_stdout(monkeypatch) -> None:
    tutorial = _tutorial()
    run = type(
        "R",
        (),
        {
            "run_id": "run_cmd",
            "plan_hash": "abc",
            "overall_status": "completed",
            "step_results": {
                "probe": {
                    "status": "passed",
                    "message": "1 step command(s) exited 0.",
                    "executor": "shell",
                    "commands": [
                        {"command": "git status", "exit": 0, "stdout": "## main", "stdoutSha256": "a" * 64}
                    ],
                }
            },
        },
    )()
    receipt = build_run_receipt(tutorial, run)

    executed = receipt["steps"][0]["commands"]
    assert executed == [{"command": "git status", "exit": 0, "stdoutSha256": "a" * 64}]
    assert "stdout" not in executed[0]
    assert receipt["steps"][1]["commands"] is None


def test_receipt_refuses_symlink(tmp_path: Path) -> None:
    link = tmp_path / "link.json"
    link.symlink_to(tmp_path / "real.json")
    with pytest.raises(ValueError, match="symlink"):
        write_run_receipt(link, {"schema": RECEIPT_SCHEMA})
