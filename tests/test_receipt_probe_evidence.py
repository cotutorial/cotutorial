"""A receipt binds the output its read probes judged (ticket-330, Atlas HST-11)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.run_receipt import build_run_receipt, receipt_digest, verify_run_receipt, write_run_receipt

OUTPUT = "status: PASS " + "x" * 3000 + " tail-A\n"
SWAPPED = OUTPUT.replace("tail-A", "tail-B")


@pytest.fixture(autouse=True)
def _isolated_personauth_config(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path / "cotutorial-config"))
    monkeypatch.delenv("COTUTORIAL_RECEIPT_ACTOR", raising=False)


def _run_probe(monkeypatch, tmp_path: Path, *, expect_exit: int = 0) -> Path:
    """Run a real shell probe through the runner and return the receipt it wrote."""
    source = tmp_path / "source.txt"
    source.write_text(OUTPUT, encoding="utf-8")
    script = tmp_path / "emit.py"
    script.write_text("import pathlib, sys\nsys.stdout.write(pathlib.Path(sys.argv[1]).read_text())\n", encoding="utf-8")
    tutorial = Tutorial(
        id="probe-evidence",
        title="Probe evidence",
        summary="One shell probe and one human boundary",
        steps=[
            TutorialStep(
                id="audit",
                title="audit",
                actor="machine",
                kind="read",
                description="shell probe",
                probe={
                    "type": "shell",
                    "command": f"{sys.executable} {script} {source}",
                    "expect": {"exit": expect_exit},
                },
            ),
            TutorialStep(id="gate", title="gate", actor="human", kind="manual", description="human boundary"),
        ],
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    receipt = tmp_path / "receipt.json"
    runner.run_tutorial("probe-evidence", receipt_out=str(receipt), allow_shell_probes=True)
    return receipt


def _output(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "report.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_receipt_binds_full_probe_output_without_carrying_it(monkeypatch, tmp_path: Path) -> None:
    path = _run_probe(monkeypatch, tmp_path)
    steps = json.loads(path.read_text(encoding="utf-8"))["steps"]

    assert steps[0]["outcome"] == "passed"
    assert steps[0]["probeEvidence"] == {"exit": 0, "stdoutSha256": hashlib.sha256(OUTPUT.encode()).hexdigest()}
    assert steps[1]["probeEvidence"] is None
    assert "xxxx" not in path.read_text(encoding="utf-8")


def test_failed_probe_is_bound_too(monkeypatch, tmp_path: Path) -> None:
    step = json.loads(_run_probe(monkeypatch, tmp_path, expect_exit=3).read_text(encoding="utf-8"))["steps"][0]

    assert step["outcome"] == "failed"
    assert step["probeEvidence"]["exit"] == 0
    assert step["probeEvidence"]["stdoutSha256"] == hashlib.sha256(OUTPUT.encode()).hexdigest()
    assert step["probeEvidence"]["stderrSha256"] == hashlib.sha256(b"").hexdigest()


def test_same_length_output_swap_is_rejected(monkeypatch, tmp_path: Path) -> None:
    receipt = _run_probe(monkeypatch, tmp_path)
    assert len(SWAPPED) == len(OUTPUT) and SWAPPED[:2000] == OUTPUT[:2000]

    genuine = verify_run_receipt(receipt, step_outputs={"audit": _output(tmp_path, OUTPUT)})
    assert genuine["ok"] is True
    assert genuine["stepOutputs"] == {"audit": True}

    swapped = verify_run_receipt(receipt, step_outputs={"audit": _output(tmp_path, SWAPPED)})
    assert swapped["ok"] is False
    assert swapped["digestMatches"] is True
    assert swapped["stepOutputs"] == {"audit": False}
    assert any("audit" in error and "does not match" in error for error in swapped["errors"])


def test_editing_the_bound_digest_breaks_the_receipt(monkeypatch, tmp_path: Path) -> None:
    receipt = _run_probe(monkeypatch, tmp_path)
    doc = json.loads(receipt.read_text(encoding="utf-8"))
    doc["steps"][0]["probeEvidence"]["stdoutSha256"] = hashlib.sha256(SWAPPED.encode()).hexdigest()
    receipt.write_text(json.dumps(doc), encoding="utf-8")

    report = verify_run_receipt(receipt, step_outputs={"audit": _output(tmp_path, SWAPPED)})

    assert report["ok"] is False
    assert report["digestMatches"] is False


@pytest.mark.parametrize("step_id", ["gate", "no-such-step"])
def test_output_for_an_unbound_step_fails_closed(monkeypatch, tmp_path: Path, step_id: str) -> None:
    report = verify_run_receipt(
        _run_probe(monkeypatch, tmp_path), step_outputs={step_id: _output(tmp_path, OUTPUT)}
    )

    assert report["ok"] is False
    assert report["stepOutputs"] == {step_id: False}
    assert any("no bound output digest" in error for error in report["errors"])


def test_unreadable_output_fails_closed(monkeypatch, tmp_path: Path) -> None:
    report = verify_run_receipt(_run_probe(monkeypatch, tmp_path), step_outputs={"audit": tmp_path / "missing"})

    assert report["ok"] is False
    assert any("unreadable output" in error for error in report["errors"])


def test_duplicate_step_ids_cannot_choose_the_digest(tmp_path: Path) -> None:
    good = {"id": "audit", "actor": "machine", "kind": "read", "outcome": "passed",
            "probeEvidence": {"exit": 0, "stdoutSha256": hashlib.sha256(OUTPUT.encode()).hexdigest()}}
    bad = {**good, "probeEvidence": {"exit": 0, "stdoutSha256": hashlib.sha256(SWAPPED.encode()).hexdigest()}}
    doc = {"schema": "cotutorial.run-receipt/v1", "steps": [good, bad], "signature": None}
    doc["digest"] = receipt_digest(doc)
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(doc), encoding="utf-8")

    report = verify_run_receipt(path, step_outputs={"audit": _output(tmp_path, SWAPPED)})

    assert report["ok"] is False
    assert report["stepOutputs"] == {"audit": False}


def test_receipt_written_before_probe_evidence_still_verifies(monkeypatch, tmp_path: Path) -> None:
    doc = json.loads(_run_probe(monkeypatch, tmp_path).read_text(encoding="utf-8"))
    for step in doc["steps"]:
        step.pop("probeEvidence")
    doc["digest"] = receipt_digest(doc)
    old = tmp_path / "old.json"
    old.write_text(json.dumps(doc), encoding="utf-8")

    report = verify_run_receipt(old)
    assert report["ok"] is True
    assert "stepOutputs" not in report
    assert verify_run_receipt(old, step_outputs={"audit": _output(tmp_path, OUTPUT)})["ok"] is False


def test_nested_probe_result_is_bound(tmp_path: Path) -> None:
    """A mutate step keeps its follow-up probe under ``probe``; that is what gets bound."""
    tutorial = Tutorial(id="n", title="n", summary="n", steps=[
        TutorialStep(id="s", title="s", actor="machine", kind="mutate", description="s", probe={"type": "shell"}),
    ])
    run = type("R", (), {"run_id": "r", "plan_hash": "p", "overall_status": "completed", "step_results": {
        "s": {"status": "passed", "probe": {"status": "passed", "exit": 0, "stdout": "raw", "stdoutSha256": "c" * 64}},
    }})()
    receipt = build_run_receipt(tutorial, run)

    assert receipt["steps"][0]["probeEvidence"] == {"exit": 0, "stdoutSha256": "c" * 64}
    assert verify_run_receipt(write_run_receipt(tmp_path / "r.json", receipt))["ok"] is True
