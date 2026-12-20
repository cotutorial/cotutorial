"""Subactor execution evidence must survive UriRun and UriBus aggregation."""
import json
from unittest.mock import MagicMock

import pytest

from cotutorial import uribus_runtime as runtime
from cotutorial.models import Tutorial, TutorialStep

URI = "subactor://control/execute-once?scope=PLF-42"
DONE = {
    "schema": "subactor.bounded-queue-execution/v1", "ok": True, "status": "completed",
    "ticket_id": "PLF-42", "completed": 1, "claims_acquired": 1,
    "status_uri": "/api/founder/autonomy/tickets/PLF-42",
    "receipt_ref": "planfile:PLF-42:completion_receipt",
}


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv("URIRUN_HOST_URL", "http://test.invalid")
    send = MagicMock()
    monkeypatch.setattr(runtime.urllib.request, "urlopen", send)
    monkeypatch.setattr(runtime, "save_run", lambda *args: None)

    def reply(body, code=200):
        response = send.return_value.__enter__.return_value
        response.status = code
        response.read.return_value = json.dumps(body).encode()

    return send, reply


def tutorial():
    first = TutorialStep("cycle", "Cycle", "machine", "write", "Subactor cycle", actions=[{"uri": URI}])
    second = TutorialStep("after", "After", "machine", "write", "Depends on cycle",
                          depends_on=["cycle"], actions=[{"uri": "subactor://shell/scope"}])
    return Tutorial("test-cycle", "Cycle test", "Isolated UriRun", steps=[first, second])


def run(tmp_path, **options):
    return runtime.execute_tutorial_uribus(
        tutorial(), uribus_path=tmp_path / "events.jsonl", **options
    )[1]


@pytest.mark.parametrize("body", [
    {}, [], {"ok": True}, {"ok": False, "status": "completed"},
    {"ok": True, "status": "failed"}, {"ok": True, "result": {"value": {"ok": False}}},
    {**DONE, "receipt_ref": "planfile:PLF-43:completion_receipt"}, {**DONE, "claims_acquired": True},
    {**DONE, "status_uri": ""}, {**DONE, "schema": "unknown"},
    {**DONE, "ticket_id": "PLF-43"}, {**DONE, "completed": 0},
    {"ok": True, "_meta": {"mode": "dry-run"}, "result": {"value": DONE}},
    {"ok": True, "_meta": {"uri": "subactor://other"}, "result": {"value": DONE}},
])
def test_unverified_result_stops_the_run(tmp_path, endpoint, body):
    send, reply = endpoint
    reply(body)
    result = run(tmp_path, yes=True)
    assert send.call_count == 1
    assert result.step_results["cycle"]["status"] == "failed"
    assert result.overall_status == "blocked"
    assert "after" not in result.step_results


@pytest.mark.parametrize("code,status", [(200, "pending"), (202, "running"), (202, "completed")])
def test_pending_is_not_completion_or_permission_to_resubmit(tmp_path, endpoint, monkeypatch, code, status):
    send, reply = endpoint
    reply({**DONE, "status": status}, code)
    result = run(tmp_path, yes=True)
    assert result.step_results["cycle"]["status"] == "pending"
    assert "after" not in result.step_results
    assert result.overall_status != "completed"
    monkeypatch.setattr(runtime, "load_run", lambda _: (tutorial(), result))
    run(tmp_path, yes=True, resume_run_id=result.run_id)
    assert send.call_count == 1


@pytest.mark.parametrize("dry,yes,host", [(True, True, True), (False, False, True), (False, True, False)])
def test_no_dispatch_does_not_finish_the_step(tmp_path, endpoint, monkeypatch, dry, yes, host):
    send, _ = endpoint
    if not host:
        monkeypatch.delenv("URIRUN_HOST_URL")
    result = run(tmp_path, dry_run=dry, yes=yes)
    send.assert_not_called()
    assert result.overall_status != "completed"
    assert result.step_results["cycle"]["status"] == ("planned" if host else "failed")
    assert "after" not in result.step_results


@pytest.mark.parametrize("body", [DONE, {"ok": True, "_meta": {"mode": "execute", "uri": URI},
                                         "result": {"value": DONE}}])
def test_verified_response_advances_dependencies(tmp_path, endpoint, body):
    send, reply = endpoint
    reply(body)
    task = tutorial()
    task.steps[1].actions = [{"uri": URI}]
    _, result, _ = runtime.execute_tutorial_uribus(task, uribus_path=tmp_path / "events.jsonl", yes=True)
    assert send.call_count == 2
    assert result.overall_status == "completed"


def test_pending_step_has_no_false_human_gate_or_deployment(tmp_path, endpoint):
    send, reply = endpoint
    reply({"ok": True, "status": "running", "async": True}, 202)
    task = tutorial()
    task.steps[0].actions.append({"uri": "subactor://shell/scope"})
    log = tmp_path / "events.jsonl"
    _, result, _ = runtime.execute_tutorial_uribus(task, uribus_path=log, yes=True)
    assert send.call_count == 1
    assert result.overall_status == "blocked"
    events = [json.loads(row) for row in log.read_text().splitlines()]
    assert events[-1]["metadata"]["hil_status"] == "started"


def test_failed_dispatch_exits_nonzero(tmp_path, endpoint, capsys):
    send, reply = endpoint
    reply({"ok": False})
    path = tmp_path / "tutorial.json"
    path.write_text(json.dumps(tutorial().to_dict()))
    assert runtime.main(["run", str(path), "--yes", "--uribus-log", str(tmp_path / "log.jsonl")]) == 1
    assert json.loads(capsys.readouterr().out)["overall_status"] == "blocked"
    assert send.call_count == 1


@pytest.mark.parametrize("suffix,payload", [
    ("", {}), ("?scope=", {}), ("?scope=all&scope=PLF-42", {}),
    ("?scope=PLF-42", {"ticket_id": "PLF-43"}), ("?scope=PLF-42", {"scope": "all"}),
])
def test_bad_target_rejected_before_dispatch(endpoint, suffix, payload):
    send, _ = endpoint
    result = runtime.dispatch_uri_action(
        {"uri": "subactor://control/execute-once" + suffix, "payload": payload}, yes=True
    )
    assert result["status"] == "failed"
    send.assert_not_called()
