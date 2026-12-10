"""A template that cannot verify must not pretend to (ticket-067)."""

from __future__ import annotations

import json
from pathlib import Path

from cotutorial import runner
from cotutorial.models import Tutorial

DATA = Path(runner.__file__).with_name('data') / 'uribus-scenarios.json'


def test_no_machine_read_step_pretends_to_verify() -> None:
    doc = json.loads(DATA.read_text(encoding="utf-8"))
    naked = [
        f"{tpl['id']}/{step['id']}"
        for tpl in doc["templates"]
        for step in tpl.get("steps") or []
        if step.get("actor") == "machine" and step.get("kind") == "read" and not step.get("probe")
    ]
    assert naked == []


def test_needs_probe_fails_closed_and_names_the_way_out() -> None:
    result = runner.execute_read_probe({"type": "needs_probe", "reason": "needs a repository"})

    assert result["status"] == "failed"
    assert result["needs_human"] is True
    assert "needs a repository" in result["message"]
    assert "--probe" in result["message"]


def test_operator_override_turns_it_into_a_real_verification(monkeypatch, tmp_path: Path) -> None:
    doc = tmp_path / "evidence.txt"
    doc.write_text("delivered\n", encoding="utf-8")
    tut = Tutorial.from_dict(
        {
            "id": "needs-probe",
            "title": "t",
            "summary": "s",
            "steps": [
                {
                    "id": "step-1-collect",
                    "title": "collect",
                    "actor": "machine",
                    "kind": "read",
                    "description": "collect",
                    "probe": {"type": "needs_probe", "reason": "needs a path"},
                }
            ],
        }
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    _, blocked = runner.run_tutorial("needs-probe")
    assert blocked.step_results["step-1-collect"]["status"] == "failed"

    spec = '{"type": "file_contains", "path": "%s", "text": "delivered"}' % doc
    _, run = runner.run_tutorial("needs-probe", probe_overrides=(f"step-1-collect={spec}",))
    assert run.step_results["step-1-collect"]["status"] == "passed"
    assert run.step_results["step-1-collect"]["probe_source"] == "override"
