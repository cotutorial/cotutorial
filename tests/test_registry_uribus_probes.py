"""Registry shell probes keep the same permission boundary as local probes."""
import json

import pytest

from cotutorial.cli import main
from cotutorial.models import Tutorial
from cotutorial.portal_sync import tutorial_from_registry_doc
from cotutorial.urirun_gate import evaluate_urirun_acceptance


def registry_doc(**overrides):
    step = {
        "id": "observe",
        "title": "Observe",
        "actor": "machine",
        "kind": "read",
        "probe": {"type": "shell", "command": "echo observed", "timeout_seconds": 60},
        **overrides,
    }
    return {"id": "local-fixture", "title": "Local fixture", "steps": [step]}


def test_registry_shell_probe_stays_a_read():
    doc = registry_doc()
    tut = Tutorial.from_dict(tutorial_from_registry_doc(doc))
    step = tut.steps[0]
    assert step.probe == doc["steps"][0]["probe"]
    assert step.kind == "read"
    assert step.actions == []
    assert evaluate_urirun_acceptance(tut)["accepted"]


@pytest.mark.parametrize("as_list", [False, True])
def test_declared_process_still_requires_authorization(as_list):
    action = {"uri": "proc://example/write"}
    doc = registry_doc(**({"actions": [action]} if as_list else action))
    tut = Tutorial.from_dict(tutorial_from_registry_doc(doc))
    assert tut.steps[0].actions == [action]
    gate = evaluate_urirun_acceptance(tut)
    assert not gate["accepted"]
    assert gate["violations"][0]["code"] == "MUTATING_EFFECT_ON_READ_STEP"


@pytest.mark.parametrize("structured", [False, True])
def test_uribus_reports_refusal_without_running_shell(tmp_path, monkeypatch, capsys, structured):
    marker = tmp_path / "ran"
    doc = registry_doc(probe={"type": "shell", "command": f"touch {marker}"})
    monkeypatch.setattr("cotutorial.portal_sync.get_user_registry_tutorial", lambda _: doc)
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    args = ["registry", "run", doc["id"], "--executor", "uribus", "--yes",
            "--uribus-log", str(tmp_path / "events.jsonl")]
    assert main(args + (["--json"] if structured else [])) == 1
    assert not marker.exists()
    output = capsys.readouterr().out
    if structured:
        result = json.loads(output)["run"]["step_results"]["observe"]
        assert result["status"] == "failed"
        output = result["message"]
    assert "--allow-shell-probes" in output
    assert "refusing" in output


def test_registry_command_and_human_step_keep_their_actions():
    doc = registry_doc(command="echo example")
    doc["steps"].append({"id": "review", "actor": "human", "kind": "manual"})
    command, human = Tutorial.from_dict(tutorial_from_registry_doc(doc)).steps
    assert command.kind == "write"
    assert command.actions[0]["uri"] == "shell://local/exec"
    assert human.actions == [{"uri": "proc://cotutorial/registry/local-fixture/review"}]


def test_standard_executor_still_accepts_opt_in(tmp_path, monkeypatch, capsys):
    doc = registry_doc()
    monkeypatch.setattr("cotutorial.portal_sync.get_user_registry_tutorial", lambda _: doc)
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    args = ["registry", "run", doc["id"], "--executor", "standard", "--yes",
            "--allow-shell-probes", "--json"]
    assert main(args) == 0
    run = json.loads(capsys.readouterr().out)["run"]
    assert run["step_results"]["observe"]["status"] == "passed"
