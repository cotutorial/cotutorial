"""The env secrets to Lockerless scenario is runnable, gated and self-verifying (ticket-092)."""

from __future__ import annotations

import json

from cotutorial.oqllm_bridge import get_template
from tests.scenario_assertions import assert_machine_probe_steps, assert_scenario_discoverable

PLAN = "cotutorial twinerd env-to-lockerless .env --json"
APPLY = PLAN + " --apply"
IDS = [
    "step-1-plan-the-import",
    "step-2-owner-reviews-the-plan",
    "step-3-apply-the-acknowledged-plan",
    "step-4-prove-nothing-remains-planned",
    "step-5-owner-decides-about-the-env-file",
]


def _steps() -> dict:
    return {step["id"]: step for step in get_template("env-secrets-to-lockerless")["steps"]}


def test_env_secrets_to_lockerless_is_discoverable_and_valid() -> None:
    assert_scenario_discoverable("env-secrets-to-lockerless", IDS)


def test_the_owner_gate_precedes_the_only_mutating_step() -> None:
    steps = _steps()
    human = {sid for sid, step in steps.items() if step["actor"] == "human"}
    writes = {sid for sid, step in steps.items() if step["kind"] == "write"}
    assert human == {"step-2-owner-reviews-the-plan", "step-5-owner-decides-about-the-env-file"}
    assert writes == {"step-3-apply-the-acknowledged-plan"}
    assert steps["step-3-apply-the-acknowledged-plan"]["depends_on"] == ["step-2-owner-reviews-the-plan"]
    for sid in human:
        assert steps[sid]["boundary_code"], sid
    # One declared command: the plan command plus --apply, nothing wider and no origin of its own.
    assert steps["step-3-apply-the-acknowledged-plan"]["actions"] == [{"cmd": APPLY}]
    assert steps["step-3-apply-the-acknowledged-plan"]["bang_commands"] == [APPLY]


def test_machine_steps_observe_and_verify_with_declared_probes() -> None:
    assert_machine_probe_steps(
        _steps(),
        plan=PLAN,
        first_step="step-1-plan-the-import",
        last_step="step-4-prove-nothing-remains-planned",
        stdout_contains='"would_import": 0',
    )


def test_scenario_stays_generic_and_binds_no_origin() -> None:
    scenario = json.dumps(get_template("env-secrets-to-lockerless"))
    for machine_specific in ("/home/", "/Users/", "/tmp/", ".local/share"):
        assert machine_specific not in scenario
    # The origin an entry is bound to belongs to the operator's environment, never to the template.
    assert "https://" not in scenario and "http://" not in scenario
    assert "--host" not in scenario
