"""Registry-saved step commands become executable actions (ticket-052)."""

from __future__ import annotations

from cotutorial import runner
from cotutorial.models import Tutorial

REGISTRY_PAYLOAD = {
    "id": "registry-exec",
    "title": "Registry saved tutorial",
    "summary": "Steps shaped exactly like `cotutorial registry save --cmd`",
    "steps": [
        {"id": "step-1", "title": "Step 1", "command": "echo registry"},
        {"id": "step-2", "title": "Step 2", "command": "  "},
        {"id": "step-3", "title": "Step 3"},
    ],
}


def test_registry_command_lands_on_the_executable_action() -> None:
    tutorial = Tutorial.from_dict(REGISTRY_PAYLOAD)

    assert tutorial.steps[0].actions == [{"cmd": "echo registry"}]
    assert tutorial.steps[0].kind == "write"
    assert tutorial.steps[1].actions == []
    assert tutorial.steps[2].actions == []
    assert tutorial.steps[2].kind == "read"


def test_registry_command_list_maps_to_several_actions() -> None:
    tutorial = Tutorial.from_dict(
        {
            "id": "registry-multi",
            "title": "Multi",
            "steps": [{"id": "s1", "title": "S1", "command": ["echo one", "echo two"]}],
        }
    )

    assert tutorial.steps[0].actions == [{"cmd": "echo one"}, {"cmd": "echo two"}]


def test_registry_normalized_action_payload_is_executable(monkeypatch) -> None:
    tutorial = Tutorial.from_dict(
        {
            "id": "registry-norm",
            "title": "Registry normalized",
            "steps": [
                {
                    "id": "s1",
                    "title": "S1",
                    "kind": "write",
                    "actions": [
                        {"uri": "shell://local/exec", "payload": {"command": "echo from-payload", "shell": True}}
                    ],
                },
                {
                    "id": "s2",
                    "title": "S2",
                    "kind": "write",
                    "actions": [{"uri": "sensor://c2004/oql-store/x", "payload": {"command": "not-a-command"}}],
                },
            ],
        }
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)

    _, run = runner.run_tutorial(
        "registry-norm", yes=True, executor="shell", allowed_commands=("echo from-payload",)
    )

    assert run.step_results["s1"]["commands"][0]["stdout"].strip() == "from-payload"
    # A non-shell action payload is data, never a command.
    assert run.step_results["s2"]["status"] == "skipped"
    assert run.step_results["s2"]["declared_commands"] == []


def test_registry_saved_tutorial_runs_through_the_shell_executor(monkeypatch) -> None:
    tutorial = Tutorial.from_dict(REGISTRY_PAYLOAD)
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)

    _, run = runner.run_tutorial(
        "registry-exec",
        yes=True,
        executor="shell",
        allowed_commands=("echo registry",),
    )

    assert run.step_results["step-1"]["status"] == "passed"
    assert run.step_results["step-1"]["commands"][0]["stdout"].strip() == "registry"
    # A blank or absent command leaves the step as a probe-less `read` step, which still
    # reports the legacy "No automated probe configured." pass. That residual is a separate
    # defect, stated in the ticket card, and deliberately asserted here rather than hidden.
    assert run.step_results["step-2"]["message"] == "No automated probe configured."
    assert run.step_results["step-3"]["message"] == "No automated probe configured."
