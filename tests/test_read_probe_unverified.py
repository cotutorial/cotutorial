"""A read step that observes nothing must not report success (ticket-053)."""

from __future__ import annotations

from pathlib import Path

from cotutorial import runner
from cotutorial.models import Tutorial, TutorialStep


def _tutorial(*steps: TutorialStep) -> Tutorial:
    return Tutorial(id="read-probe", title="Read probes", summary="read-step semantics", steps=list(steps))


def _run(monkeypatch, tutorial: Tutorial, **kwargs):
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    return runner.run_tutorial("read-probe", **kwargs)


def test_read_step_without_probe_is_unverified_not_passed(monkeypatch) -> None:
    _, run = _run(
        monkeypatch,
        _tutorial(TutorialStep(id="observe", title="observe", actor="machine", kind="read", description="observe")),
    )

    result = run.step_results["observe"]
    assert result["status"] == "unverified"
    assert "not verified" in result["message"]
    assert run.overall_status != "completed"


def test_dependent_step_stays_blocked_behind_an_unverified_step(monkeypatch) -> None:
    _, run = _run(
        monkeypatch,
        _tutorial(
            TutorialStep(id="observe", title="observe", actor="machine", kind="read", description="observe"),
            TutorialStep(
                id="apply",
                title="apply",
                actor="machine",
                kind="write",
                description="apply",
                depends_on=["observe"],
                actions=[{"cmd": "echo applied"}],
            ),
        ),
        yes=True,
        executor="shell",
        allowed_commands=("echo applied",),
    )

    assert run.step_results["observe"]["status"] == "unverified"
    # Dependencies require passed/completed/skipped, so the executor never runs.
    assert "apply" not in run.step_results


def test_read_step_with_a_real_probe_still_passes(monkeypatch, tmp_path: Path) -> None:
    doc = tmp_path / "evidence.txt"
    doc.write_text("delivered\n", encoding="utf-8")
    _, run = _run(
        monkeypatch,
        _tutorial(
            TutorialStep(
                id="observe",
                title="observe",
                actor="machine",
                kind="read",
                description="observe the file",
                probe={"type": "file_contains", "path": str(doc), "text": "delivered"},
            )
        ),
    )

    result = run.step_results["observe"]
    assert result["status"] == "passed"
    assert run.overall_status == "completed"
