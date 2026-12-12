"""The terminal lease settlement scenario is runnable, gated and self-verifying (ticket-091)."""

from __future__ import annotations

import json

from cotutorial.oqllm_bridge import get_template
from tests.scenario_assertions import assert_machine_probe_steps, assert_scenario_discoverable

PLAN = "python3 .governance/terminal_lease_release.py --root . --settle-verified"
IDS = [
    "step-1-plan-the-settlement",
    "step-2-owner-reviews-the-plan",
    "step-3-apply-the-acknowledged-plan",
    "step-4-prove-nothing-remains-planned",
    "step-5-owner-confirms-the-effect",
]


def _steps() -> dict:
    return {step["id"]: step for step in get_template("terminal-lease-settlement")["steps"]}


def test_terminal_lease_settlement_is_discoverable_and_valid() -> None:
    assert_scenario_discoverable("terminal-lease-settlement", IDS)


def test_the_owner_gate_precedes_the_only_mutating_step() -> None:
    steps = _steps()
    human = {sid for sid, step in steps.items() if step["actor"] == "human"}
    writes = {sid for sid, step in steps.items() if step["kind"] == "write"}
    assert human == {"step-2-owner-reviews-the-plan", "step-5-owner-confirms-the-effect"}
    assert writes == {"step-3-apply-the-acknowledged-plan"}
    assert steps["step-3-apply-the-acknowledged-plan"]["depends_on"] == ["step-2-owner-reviews-the-plan"]
    for sid in human:
        assert steps[sid]["boundary_code"], sid
    # One declared command: the plan command plus --apply, nothing wider.
    assert steps["step-3-apply-the-acknowledged-plan"]["actions"] == [{"cmd": PLAN + " --apply"}]


def test_machine_steps_observe_and_verify_with_declared_probes() -> None:
    assert_machine_probe_steps(
        _steps(),
        plan=PLAN,
        first_step="step-1-plan-the-settlement",
        last_step="step-4-prove-nothing-remains-planned",
        stdout_contains='"settled": []',
    )


def test_scenario_stays_generic() -> None:
    scenario = json.dumps(get_template("terminal-lease-settlement"))
    for machine_specific in ("/home/", "/Users/", "/tmp/", ".local/share"):
        assert machine_specific not in scenario
    for named_repository in ("repository-publisher-agent", "repair-agent", "llm-account-hub", "cotutorial/cotutorial"):
        assert named_repository not in scenario