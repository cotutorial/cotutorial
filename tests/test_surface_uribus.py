import json

from cotutorial import runner, uribus_runtime
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.surface_executor import encode_surface_action


class LaunchClient:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def call_tool(self, name, arguments=None):
        self.calls.append(name)
        if name == "targets_list":
            return {"data": [{"target_id": "lab", "display": ":12"}]}
        assert name == "app_launch"
        return self.reply


def launch_run(monkeypatch, tmp_path, client):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(runner, "analyze_blocker", lambda *args: None)
    tutorial = Tutorial(id="canary", title="Canary", summary="Synthetic launch", steps=[
        TutorialStep(
            id="launch", title="Launch", description="Start fixture", actor="machine", kind="write",
            bang_commands=[encode_surface_action("gui", {"action": "app_launch"})],
        ),
        TutorialStep(
            id="verify", title="Verify", description="Check result", actor="machine", kind="read",
            depends_on=["launch"], probe={"type": "shell"},
        ),
    ])
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *args, **kwargs: tutorial)
    return {"target": tutorial.id, "executor": "surface", "env": "twinerd", "env_target": "lab",
                "surface_mcp_client": client, "yes": True, "use_llm": False}


def test_surface_trace_appends_resume_and_keeps_launch_distinct_from_exit(monkeypatch, tmp_path):
    payload = {"launched": True, "pid": 12345678, "detail": "private-response"}
    client = LaunchClient({"structuredContent": {"result": payload}})
    options = launch_run(monkeypatch, tmp_path, client)
    checks = iter([
        {"status": "failed", "stdout": "private-output"},
        {"status": "passed"},
    ])
    monkeypatch.setattr(runner, "execute_read_probe", lambda *args, **kwargs: next(checks))
    trace = tmp_path / "trace.jsonl"

    _, first = runner.run_tutorial(**options, surface_uribus_log=trace)
    original = trace.read_text()
    assert first.step_results["verify"]["status"] == "failed"
    _, final = runner.run_tutorial(**options, resume_run_id=first.run_id, surface_uribus_log=trace)

    text = trace.read_text()
    assert text.startswith(original)
    assert all(value not in text for value in ("private-response", "private-output", "12345678"))
    rows = [json.loads(line) for line in text.splitlines()]
    assert all(row["schema"] == "uritime.urtlog.record/v2" and row["run_id"] == first.run_id for row in rows)
    finishes = [row for row in rows if row["metadata"]["event"] == "step_finish"]
    assert [(row["metadata"]["step_id"], row["status"]) for row in finishes] == [
        ("launch", "passed"), ("verify", "failed"), ("verify", "passed"),
    ]
    assert finishes[0]["metadata"]["launch_acknowledged"] is True
    assert finishes[0]["metadata"]["process_exit_verified"] is False
    assert sum(row["metadata"]["event"] == "run_resume" for row in rows) == 1
    assert final.overall_status == "completed"
    assert client.calls == ["targets_list", "app_launch"]


def test_surface_trace_io_failure_preserves_resume_state(monkeypatch, tmp_path, caplog):
    client = LaunchClient({"structuredContent": {"result": {"launched": True, "pid": 2222}}})
    options = launch_run(monkeypatch, tmp_path, client)
    checks = iter([{"status": "failed"}, {"status": "passed"}])
    monkeypatch.setattr(runner, "execute_read_probe", lambda *args, **kwargs: next(checks))
    trace = tmp_path / "trace.jsonl"
    original_append = uribus_runtime.append_surface_event

    def append(path, **event):
        if event["event"] == "step_finish" and event["step_id"] == "launch":
            path.unlink()
            path.mkdir()
        original_append(path, **event)

    monkeypatch.setattr("cotutorial.uribus_runtime.append_surface_event", append)
    _, first = runner.run_tutorial(**options, surface_uribus_log=trace)
    _, final = runner.run_tutorial(**options, resume_run_id=first.run_id)
    assert "Surface UriBus log unavailable" in caplog.text
    assert final.overall_status == "completed"
    assert client.calls == ["targets_list", "app_launch"]
