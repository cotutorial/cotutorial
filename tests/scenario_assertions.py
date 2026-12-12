"""Shared assertions for the built-in scenario contract tests."""

from __future__ import annotations

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template, load_builtin_templates


def assert_scenario_discoverable(scenario_id: str, expected_step_ids: list[str]) -> None:
    ids = [item["id"] for item in load_builtin_templates()]
    assert ids.count(scenario_id) == 1
    assert len(ids) == len(set(ids))
    tutorial = Tutorial.from_dict(get_template(scenario_id))
    assert tutorial.validate()
    assert [step.id for step in tutorial.steps] == expected_step_ids


def assert_machine_probe_steps(
    steps: dict,
    *,
    plan: str,
    first_step: str,
    last_step: str,
    stdout_contains: str,
) -> None:
    for step_id in (first_step, last_step):
        probe = steps[step_id]["probe"]
        assert probe["type"] == "shell" and probe["command"] == plan, step_id
        assert probe["expect"]["exit"] == 0, step_id
    assert steps[last_step]["probe"]["expect"]["stdout_contains"] == stdout_contains
    # The final step does not trust the apply exit code: it depends on the apply step and plans again.
    assert steps[last_step]["depends_on"] == ["step-3-apply-the-acknowledged-plan"]
