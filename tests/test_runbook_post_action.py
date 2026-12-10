"""A synthesized runbook must not call a repeated probe a post-action verification (ticket-063)."""

from __future__ import annotations

from cotutorial import runner
from cotutorial.oqllm_bridge import generate_tutorial


def _fallback():
    # A low-similarity problem forces the deterministic fallback runbook.
    return generate_tutorial("zzz unrelated wording qqq", transcript="zzz transcript qqq", use_llm=False)


def test_post_action_step_is_an_owner_confirmation() -> None:
    tut = _fallback()
    step = next(s for s in tut.steps if s.id == "step-3-verify-outcome")

    assert step.actor == "human"
    assert step.kind == "manual"
    assert step.boundary_code == "owner_effect_confirmed"
    assert step.probe is None
    assert "cannot verify an effect" in step.description


def test_precondition_step_keeps_its_readiness_probe() -> None:
    tut = _fallback()
    step = next(s for s in tut.steps if s.id == "step-1-machine-context")

    assert step.actor == "machine"
    assert (step.probe or {}).get("type") == "oqllm_ready"


def test_runbook_completes_only_when_the_effect_is_confirmed(monkeypatch) -> None:
    tut = _fallback()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    _, run = runner.run_tutorial("runbook", mark_human_done=True)

    assert run.step_results["step-3-verify-outcome"]["status"] == "completed"
    assert run.overall_status == "completed"
