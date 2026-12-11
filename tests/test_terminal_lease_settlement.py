"""The terminal lease settlement scenario is runnable, gated and self-verifying (ticket-091)."""

from __future__ import annotations

import json

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template, load_builtin_templates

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
    ids = [item["id"] for item in load_builtin_templates()]
    assert ids.count("terminal-lease-settlement") == 1
    assert len(ids) == len(set(ids))
    tutorial = Tutorial.from_dict(get_template("terminal-lease-settlement"))
    assert tutorial.validate()
    assert [step.id for step in tutorial.steps] == IDS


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
    steps = _steps()
    for sid in ("step-1-plan-the-settlement", "step-4-prove-nothing-remains-planned"):
        probe = steps[sid]["probe"]
        assert probe["type"] == "shell" and probe["command"] == PLAN, sid
        assert probe["expect"]["exit"] == 0, sid
    assert steps["step-4-prove-nothing-remains-planned"]["probe"]["expect"]["stdout_contains"] == '"settled": []'
    # Step 4 does not trust the exit code of step 3: it depends on it and reads the plan again.
    assert steps["step-4-prove-nothing-remains-planned"]["depends_on"] == ["step-3-apply-the-acknowledged-plan"]


def test_scenario_stays_generic() -> None:
    scenario = json.dumps(get_template("terminal-lease-settlement"))
    for machine_specific in ("/home/", "/Users/", "/tmp/", ".local/share"):
        assert machine_specific not in scenario
    for named_repository in ("repository-publisher-agent", "repair-agent", "llm-account-hub", "cotutorial/cotutorial"):
        assert named_repository not in scenario