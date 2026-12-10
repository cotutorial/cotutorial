"""The OQL final safety review is a human boundary, not an unverified machine step (ticket-058)."""

from __future__ import annotations

from cotutorial import runner
from cotutorial.oql_bridge import oql_to_tutorial

OQL = """\
VERSION: 6
SCENARIO 'final-gate'

TASK vault answers:
  NAME 'vault answers'
  PROBE shell 'echo ok'
  EXPECT exit 0
"""


def test_compiled_final_step_is_a_human_boundary() -> None:
    tut = oql_to_tutorial(OQL, scenario_id="final-gate", lang="en", include_twinerd_probe=False)

    last = tut.steps[-1]
    assert last.id == "step-final-safety-review"
    assert last.actor == "human"
    assert last.kind == "manual"
    assert last.boundary_code == "final_safety_review"


def test_run_completes_once_the_final_gate_is_acknowledged(monkeypatch) -> None:
    tut = oql_to_tutorial(OQL, scenario_id="final-gate", lang="en", include_twinerd_probe=False)
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    _, first = runner.run_tutorial("final-gate", allow_shell_probes=True)
    assert first.step_results["step-1-vault-answers"]["status"] == "passed"
    assert first.step_results["step-final-safety-review"]["status"] == "awaiting_human"

    _, resumed = runner.run_tutorial(
        "final-gate",
        resume_run_id=first.run_id,
        allow_shell_probes=True,
        human_steps=("step-final-safety-review",),
    )
    assert resumed.step_results["step-final-safety-review"]["status"] == "completed"
    assert resumed.overall_status == "completed"
