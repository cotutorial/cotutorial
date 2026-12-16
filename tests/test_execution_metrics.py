import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from cotutorial import task_router, uribus_runtime as runtime
from cotutorial.models import Tutorial, TutorialStep


def _tutorial():
    return Tutorial("demo", "demo", "demo", [
        TutorialStep(key, key, "machine", "read", "private-description",
                     probe={"type": key}, depends_on=deps)
        for key, deps in (("bad", []), ("good", []), ("blocked", ["bad"]))
    ])


def test_failed_dispatch_waits_for_explicit_resume(monkeypatch, tmp_path):
    calls = []
    saved = {}
    log = tmp_path / "latency.jsonl"
    monkeypatch.setenv("COTUTORIAL_PERFORMANCE_LOG", str(log))
    monkeypatch.setattr(runtime, "evaluate_urirun_acceptance", lambda tut: {"accepted": True})
    monkeypatch.setattr(runtime, "mirror_records_to_urtlog", lambda *a, **k: {})
    monkeypatch.setattr(runtime, "save_run", lambda run, tut: saved.update({run.run_id: (tut, run)}))
    monkeypatch.setattr(runtime, "load_run", saved.__getitem__)

    def probe(payload):
        calls.append(payload["type"])
        return {"status": "failed" if payload["type"] == "bad" and not saved else "passed",
                "message": "private-result"}

    monkeypatch.setattr(runtime, "execute_read_probe", probe)
    path = tmp_path / "run.jsonl"
    _, run, _ = runtime.execute_tutorial_uribus(_tutorial(), uribus_path=path)
    assert sorted(calls) == ["bad", "good"]
    assert run.step_results["bad"]["status"] == "failed"
    runtime.execute_tutorial_uribus(None, uribus_path=path, resume_run_id=run.run_id)
    assert sorted(calls) == ["bad", "bad", "blocked", "good"]
    assert "private" not in log.read_text()
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(records) == 4
    assert sum(r["status"] == "failed" for r in records) == 1
    for row in records:
        urt = row["urt"]
        assert urt["kind"] == "interval" and datetime.fromisoformat(urt["start"]) <= datetime.fromisoformat(urt["end"])
        assert urt["urt_uri"] == f"urt:v1:interval:{urt['start']}/{urt['end']}"
        assert f"range={urt['start']}/{urt['end']}" in row["dsl"]


def test_router_probes_once_per_plan(monkeypatch):
    probes = []
    decisions = []

    def route(payload, env):
        decisions.append(env)
        return SimpleNamespace(selected_adapter="curllm_forms", to_dict=lambda: {})

    router = SimpleNamespace(
        detect_environment_profile=lambda **kw: probes.append(kw) or "desktop",
        route_step=route,
    )
    monkeypatch.setattr(task_router, "_load_twinerd_router", lambda: router)
    for _ in range(2):
        report = task_router.route_tutorial(_tutorial())
        assert report["executor_counts"] == {"nlp2cmd": 3}
    assert len(probes) == 2
    assert decisions == ["desktop"] * 6


def test_mirror_disabled_and_legacy_store_spools_all_modes(tmp_path, monkeypatch):
    from urtlog import dsl

    monkeypatch.delenv("URTLOG_STATE_DIR", raising=False)
    assert runtime._mirror_run([], None)["mirrored"] == 0
    monkeypatch.setattr(dsl, "VALID_KINDS", {"log", "intent"})
    rows = [{"kind": kind, "event_id": kind} for kind in ("log", "intent", "sensor", "trigger", "template")]
    result = runtime._mirror_run(rows, tmp_path)
    assert result["mode"] == "jsonl_spool_fallback"
    assert result["mirrored"] == 5
    assert runtime._mirror_run(rows, tmp_path)["skipped"] == 5
    assert not (tmp_path / "events.jsonl").exists()


@pytest.mark.parametrize("connector,action,adapter", [
    ("curllm", "navigate", "curllm"), ("twinerd", "navigate", "cdp"),
    ("twinerd", "kvm_click", "kvm"),
])
def test_browser_adapter_intervals(monkeypatch, tmp_path, connector, action, adapter):
    from cotutorial import curllm_bridge, twinerd_executor as twin

    path = tmp_path / "browser.jsonl"
    monkeypatch.setenv("COTUTORIAL_PERFORMANCE_LOG", str(path))
    scope = twin.TabScopeConfig("https://private.invalid", "private.invalid", connector=connector)
    session = twin.BoundTabSession(scope, ":1", "", 0, "private-id", "")
    step = TutorialStep("demo", "demo", "machine", "write", "",
                        actions=[{"action": action, "value": "private-value"}])

    def execute(*args, **kwargs):
        return {"status": "passed", "message": "private-result"}

    monkeypatch.setattr(curllm_bridge, "execute_action", execute)
    monkeypatch.setattr(twin, "execute_cdp_tab_action", execute)
    monkeypatch.setattr(twin, "execute_kvm_tab_action", execute)
    assert twin.execute_twinerd_step(step, session=session)["status"] == "passed"
    assert "private" not in path.read_text()
    assert json.loads(path.read_text())["uri"]["raw"] == f"proc://cotutorial/executor/{adapter}"


def test_measurement_never_retries_or_replaces_result(monkeypatch, tmp_path):
    from cotutorial.execution_metrics import measured

    path = tmp_path / "timing.jsonl"
    monkeypatch.setenv("COTUTORIAL_PERFORMANCE_LOG", str(path))
    calls = []

    def operation(**kwargs):
        calls.append(kwargs)
        return {"status": kwargs.get("status", "passed")}

    measured("shell", operation, dry_run=True)
    measured("shell", operation, status="awaiting_human")
    measured("shell", operation, status="planned")
    assert not path.exists()
    with pytest.raises(RuntimeError, match="private-error"):
        measured("private-name", lambda: (_ for _ in ()).throw(RuntimeError("private-error")))
    assert "private" not in path.read_text()
    assert json.loads(path.read_text())["status"] == "failed"
    monkeypatch.setenv("COTUTORIAL_PERFORMANCE_LOG", str(tmp_path))
    assert measured("shell", operation) == {"status": "passed"}
    assert len(calls) == 4


def test_uri_execution_records_only_real_attempts(monkeypatch, tmp_path):
    from urtlog import UrtEventRecord

    path = tmp_path / "latency.jsonl"
    monkeypatch.setenv("COTUTORIAL_PERFORMANCE_LOG", str(path))
    monkeypatch.delenv("URTLOG_STATE_DIR", raising=False)
    monkeypatch.setattr(runtime, "evaluate_urirun_acceptance", lambda tut: {"accepted": True})
    monkeypatch.setattr(runtime, "save_run", lambda *args: None)
    action = {"uri": "shell://local/command", "payload": {"command": "printf private-input"}}
    step = TutorialStep("one", "one", "machine", "write", "", actions=[action])
    tut = Tutorial("demo", "demo", "demo", [step])
    runtime.execute_tutorial_uribus(tut, uribus_path=tmp_path / "dry.jsonl", dry_run=True)
    assert not path.exists()
    _, run, _ = runtime.execute_tutorial_uribus(tut, uribus_path=tmp_path / "live.jsonl", yes=True)
    assert run.step_results["one"]["status"] == "passed"
    assert "private" not in path.read_text()
    row = json.loads(path.read_text())
    assert row["uri"]["raw"] == "proc://cotutorial/executor/shell"
    assert UrtEventRecord.from_dict(row).to_dict()["urt"]["kind"] == "interval"


def test_workflow_router_shares_probes_and_preserves_human_gate(monkeypatch, tmp_path):
    log = tmp_path / 'routes.jsonl'
    monkeypatch.setenv('COTUTORIAL_PERFORMANCE_LOG', str(log))
    batches = []

    def route_workflow(steps, env):
        batches.append((steps, env))
        return {"ok": True, "decisions": [
            {"step_id": step["step_id"], "selected_adapter": adapter,
             "human_gate_required": adapter == "human_gate"}
            for step, adapter in zip(steps, ("curllm_forms", "nlp2cmd_forms", "human_gate"))
        ]}

    router = SimpleNamespace(route_workflow=route_workflow)
    monkeypatch.setattr(task_router, "_load_twinerd_router", lambda: router)
    tut = _tutorial()
    tut.steps[-1].actor = "human"
    result = task_router.route_tutorial(tut, env="headless-ci")
    assert len(batches) == 1
    assert batches[0][0][-1]["intent"] == "human_gate"
    assert result["human_gate_count"] == 1
    assert result["executor_counts"] == {"nlp2cmd": 2, "human_gate": 1}
    assert json.loads(log.read_text())["status"] == "succeeded"
    assert "private" not in log.read_text()
    router.route_workflow = lambda steps, env: {"decisions": [{}] * len(steps)}
    with pytest.raises(ValueError, match="Mismatched"):
        task_router.route_tutorial(tut, env="headless-ci")
