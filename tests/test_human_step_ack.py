"""Per-gate human acknowledgement for multi-stage procedures (ticket-048).

A multi-stage procedure has several human boundaries. ``--human-done`` keeps its
historical "mark every pending boundary" meaning; ``--human-step <id>`` acknowledges
exactly one named boundary and fails closed when the id is unknown or not human.
"""

from __future__ import annotations

import pytest

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep


def _tutorial() -> Tutorial:
    return Tutorial(
        id="multi-stage-gate",
        title="Multi-stage gate",
        summary="Two human boundaries in sequence",
        steps=[
            TutorialStep(
                id="gate-a",
                title="gate a",
                actor="human",
                kind="manual",
                description="first boundary",
            ),
            TutorialStep(
                id="gate-b",
                title="gate b",
                actor="human",
                kind="manual",
                description="second boundary",
                depends_on=["gate-a"],
            ),
        ],
    )


def _resolver(monkeypatch) -> None:
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *args, **kwargs: _tutorial())


def test_human_step_acknowledges_only_the_named_boundary(monkeypatch) -> None:
    _resolver(monkeypatch)
    _, run = runner.run_tutorial("multi-stage-gate", human_steps=("gate-a",))

    assert run.step_results["gate-a"]["status"] == "completed"
    assert run.step_results["gate-b"]["status"] == "awaiting_human"
    assert run.overall_status == "awaiting_human"


def test_human_step_rejects_unknown_or_machine_ids(monkeypatch) -> None:
    _resolver(monkeypatch)
    with pytest.raises(ValueError, match="unknown or non-human"):
        runner.run_tutorial("multi-stage-gate", human_steps=("gate-z",))


def test_human_done_keeps_its_historical_meaning(monkeypatch) -> None:
    _resolver(monkeypatch)
    _, run = runner.run_tutorial("multi-stage-gate", mark_human_done=True)

    assert run.step_results["gate-a"]["status"] == "completed"
    assert run.step_results["gate-b"]["status"] == "completed"
    assert run.overall_status == "completed"
