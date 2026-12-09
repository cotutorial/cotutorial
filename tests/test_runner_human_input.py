"""Form-only human input links from the tutorial runner (ticket-045)."""

from __future__ import annotations

from cotutorial.models import Tutorial, TutorialStep
from cotutorial.runner import wait_for_human_input


class FakeServer:
    server_address = ("127.0.0.1", 18442)

    def __init__(self) -> None:
        self.stopped = False

    def serve_forever(self) -> None:
        return None

    def shutdown(self) -> None:
        self.stopped = True

    def server_close(self) -> None:
        return None


def test_tutorial_preserves_human_input_metadata():
    tutorial = Tutorial.from_dict({
        "id": "human-input-demo",
        "title": "Human input demo",
        "steps": [{
            "id": "step-1", "title": "Provide code", "actor": "human", "kind": "manual",
            "description": "Submit the code",
            "human_input": {"vault_name": "demo-code", "origin": "https://example.com", "field": "token"},
        }],
    })
    assert tutorial.steps[0].human_input["vault_name"] == "demo-code"
    assert "human_input" in tutorial.to_dict()["steps"][0]


def test_runner_waits_for_lockerless_and_returns_the_link(monkeypatch, capsys):
    monkeypatch.setattr("cotutorial.workspace_server.create_workspace_server", lambda **kwargs: FakeServer())
    states = [
        (True, False, None),
        (True, True, None),
    ]
    monkeypatch.setattr("cotutorial.runner._lockerless_entry_state", lambda *a, **k: states.pop(0))
    monkeypatch.setattr("cotutorial.runner.time.sleep", lambda *_: None)
    step = TutorialStep(
        id="step-1", title="Email code", actor="human", kind="manual", description="Submit the code",
        human_input={"vault_name": "demo-code", "origin": "https://example.com", "field": "token"},
    )
    result = wait_for_human_input(step)
    assert result["status"] == "completed"
    assert result["bang_links"] == ["http://127.0.0.1:18442/"]
    assert result["human_input"]["stored"] is True
    assert "!http://127.0.0.1:18442/" in capsys.readouterr().out


def test_runner_times_out_with_an_actionable_link(monkeypatch, capsys):
    monkeypatch.setattr("cotutorial.workspace_server.create_workspace_server", lambda **kwargs: FakeServer())
    monkeypatch.setattr("cotutorial.runner._lockerless_entry_state", lambda *a, **k: (True, False, None))
    monkeypatch.setattr("cotutorial.runner.time.sleep", lambda *_: None)
    clock = [0.0]
    def monotonic():
        clock[0] += 1.0
        return clock[0]
    monkeypatch.setattr("cotutorial.runner.time.monotonic", monotonic)
    step = TutorialStep(
        id="step-1", title="Email code", actor="human", kind="manual", description="Submit the code",
        human_input={"vault_name": "demo-code", "origin": "https://example.com", "field": "token"},
    )
    result = wait_for_human_input(step)
    assert result["status"] == "awaiting_human"
    assert result["bang_links"] == ["http://127.0.0.1:18442/"]
    assert result["human_input"]["stored"] is False
    assert "!http://127.0.0.1:18442/" in capsys.readouterr().out
