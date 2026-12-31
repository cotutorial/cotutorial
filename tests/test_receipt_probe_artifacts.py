"""A receipt binds the files a probe declares as its output (ticket-331, Atlas HST-11)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.run_receipt import receipt_digest, verify_run_receipt

REPORT = '{"status": "PASS", "disk": 98}\n'
SWAPPED = REPORT.replace("98", "12")


@pytest.fixture(autouse=True)
def _workspace(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path / "cotutorial-config"))
    monkeypatch.delenv("COTUTORIAL_RECEIPT_ACTOR", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    Path("emit.py").write_text(
        f"import pathlib\npathlib.Path('report.json').write_text({REPORT!r})\nprint('done')\n", encoding="utf-8"
    )


def _probe(**extra: Any) -> dict[str, Any]:
    return {"type": "shell", "command": f"{sys.executable} emit.py", "expect": {"exit": 0}, **extra}


def _receipt(monkeypatch, **extra: Any) -> Path:
    tutorial = Tutorial(id="artifacts", title="Artifacts", summary="One probe that writes a report", steps=[
        TutorialStep(id="collect", title="collect", actor="machine", kind="read", description="writes report.json",
                     probe=_probe(**extra)),
    ])
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    runner.run_tutorial("artifacts", receipt_out="receipt.json", allow_shell_probes=True)
    return Path("receipt.json")


def _step(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))["steps"][0]


def test_declared_artifact_is_bound(monkeypatch) -> None:
    step = _step(_receipt(monkeypatch, artifacts=["report.json"]))

    assert step["outcome"] == "passed"
    assert step["probeEvidence"]["artifacts"] == [
        {"path": "report.json", "bytes": len(REPORT), "sha256": hashlib.sha256(REPORT.encode()).hexdigest()}
    ]


def test_probe_without_artifacts_is_unchanged(monkeypatch) -> None:
    step = _step(_receipt(monkeypatch))

    assert step["outcome"] == "passed"
    assert set(step["probeEvidence"]) == {"exit", "stdoutSha256"}


def test_same_size_report_swap_is_rejected(monkeypatch) -> None:
    receipt = _receipt(monkeypatch, artifacts=["report.json"])
    files = {"collect": {"report.json": "report.json"}}

    genuine = verify_run_receipt(receipt, step_artifacts=files)
    assert genuine["ok"] is True
    assert genuine["stepArtifacts"] == {"collect": {"report.json": True}}

    assert len(SWAPPED) == len(REPORT)
    Path("report.json").write_text(SWAPPED, encoding="utf-8")
    swapped = verify_run_receipt(receipt, step_artifacts=files)
    assert swapped["ok"] is False
    assert swapped["digestMatches"] is True
    assert swapped["stepArtifacts"] == {"collect": {"report.json": False}}
    assert any("report.json" in error and "does not match" in error for error in swapped["errors"])


@pytest.mark.parametrize("declared", [
    ["missing.json"], ["/etc/hostname"], ["../work/report.json"], ["link.json"], ["linked/report.json"],
    ["report.json", "report.json"], ["."], [""], [7], [], "report.json", None,
])
def test_artifact_that_cannot_be_bound_fails_the_probe(monkeypatch, declared: Any) -> None:
    Path("link.json").symlink_to("report.json")
    Path("linked").symlink_to(".", target_is_directory=True)

    step = _step(_receipt(monkeypatch, artifacts=declared))

    assert step["outcome"] == "failed"
    assert "artifact" in step["message"]


def test_unbound_or_unreadable_artifact_fails_closed(monkeypatch) -> None:
    receipt = _receipt(monkeypatch, artifacts=["report.json"])

    for files, reason in (
        ({"collect": {"other.json": "report.json"}}, "no bound digest"),
        ({"no-such-step": {"report.json": "report.json"}}, "no bound digest"),
        ({"collect": {"report.json": "gone.json"}}, "unreadable"),
    ):
        report = verify_run_receipt(receipt, step_artifacts=files)
        assert report["ok"] is False
        assert any(reason in error for error in report["errors"])


def test_repeated_artifact_entry_cannot_choose_the_digest(monkeypatch) -> None:
    receipt = _receipt(monkeypatch, artifacts=["report.json"])
    doc = json.loads(receipt.read_text(encoding="utf-8"))
    rows = doc["steps"][0]["probeEvidence"]["artifacts"]
    rows.append({**rows[0], "sha256": hashlib.sha256(SWAPPED.encode()).hexdigest()})
    doc["digest"] = receipt_digest(doc)
    receipt.write_text(json.dumps(doc), encoding="utf-8")
    Path("report.json").write_text(SWAPPED, encoding="utf-8")

    assert verify_run_receipt(receipt, step_artifacts={"collect": {"report.json": "report.json"}})["ok"] is False
