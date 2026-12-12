from __future__ import annotations

import pytest

from cotutorial.oqllm_bridge import get_template
from tests.scenario_assertions import assert_machine_probe_steps

CASES = [
    (
        "env-secrets-to-lockerless",
        "cotutorial twinerd env-to-lockerless .env --json",
        "step-1-plan-the-import",
        "step-4-prove-nothing-remains-planned",
        '"would_import": 0',
    ),
    (
        "terminal-lease-settlement",
        "python3 .governance/terminal_lease_release.py --root . --settle-verified",
        "step-1-plan-the-settlement",
        "step-4-prove-nothing-remains-planned",
        '"settled": []',
    ),
]


@pytest.mark.parametrize("scenario_id,plan,first_step,last_step,stdout_contains", CASES)
def test_machine_steps_observe_and_verify_with_declared_probes(
    scenario_id: str,
    plan: str,
    first_step: str,
    last_step: str,
    stdout_contains: str,
) -> None:
    steps = {step["id"]: step for step in get_template(scenario_id)["steps"]}
    assert_machine_probe_steps(
        steps,
        plan=plan,
        first_step=first_step,
        last_step=last_step,
        stdout_contains=stdout_contains,
    )
