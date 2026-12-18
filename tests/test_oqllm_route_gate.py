"""A failed OQLLM check must not look ready to a GitEv dispatcher."""

from cotutorial import runner
from cotutorial.models import Tutorial


def test_failed_route_blocks_without_a_second_model_and_resumes_once(tmp_path, monkeypatch):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path))
    tutorial = Tutorial.from_dict({
        "id": "gitev-route", "title": "GitEv", "summary": "Check the route first",
        "steps": [
            {"id": "verify", "actor": "machine", "kind": "read",
             "probe": {"type": "shell", "command": "python -m cotutorial.oqllm_probe --gitev"}},
            {"id": "job", "actor": "machine", "kind": "read", "depends_on": ["verify"],
             "probe": {"type": "file_contains", "path": "reply", "text": "OK"}},
        ],
    })
    probes, analysis = [], []

    def observe(probe, *, allow_shell):
        probes.append(probe["type"])
        if len(probes) == 1:
            return {"status": "failed", "exit": 2, "message": "model_not_listed"}
        return {"status": "passed"}

    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    monkeypatch.setattr(runner, "execute_read_probe", observe)
    monkeypatch.setattr(runner, "analyze_blocker", lambda *a: analysis.append(a))
    _, first = runner.run_tutorial(tutorial.id, use_llm=False)
    assert first.overall_status == "blocked"
    assert first.step_results["verify"]["message"] == "model_not_listed"
    assert analysis == [] and probes == ["shell"]
    assert runner.load_run(first.run_id)[1].overall_status == "blocked"

    for _ in range(2):
        _, resumed = runner.run_tutorial(tutorial.id, resume_run_id=first.run_id, use_llm=False)
        assert resumed.overall_status == "completed"
    assert probes == ["shell", "shell", "file_contains"]


def test_native_gitev_probe_does_not_assign_or_consult_another_model(tmp_path, monkeypatch):
    from cotutorial import gitev_route

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path))
    tutorial = Tutorial.from_dict({
        "id": "pinned-route", "title": "GitEv", "summary": "Route check",
        "steps": [{"id": "verify", "actor": "machine", "kind": "read",
                   "probe": {"type": "gitev_oqllm"}}],
    })
    calls = []

    class Route:
        def check(self):
            calls.append("check")
            if len(calls) == 1:
                raise gitev_route.RouteError("model_not_listed")

    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tutorial)
    monkeypatch.setattr(gitev_route, "GitEvRoute", Route)
    monkeypatch.setattr(runner, "analyze_blocker", lambda *a: calls.append("other_model"))
    _, run = runner.run_tutorial(tutorial.id)
    assert run.overall_status == "blocked"
    assert run.step_results["verify"]["message"] == "model_not_listed"
    _, resumed = runner.run_tutorial(tutorial.id, resume_run_id=run.run_id)
    assert resumed.overall_status == "completed" and calls == ["check", "check"]
