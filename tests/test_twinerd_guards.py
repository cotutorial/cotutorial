"""Twinerd must stop at an unconfirmed action or an unresolved target."""

import json
import subprocess

import pytest

from cotutorial import runner, twinerd_bridge as bridge
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.surface_executor import encode_surface_action, execute_surface_step


class Client:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def call_tool(self, name, arguments=None):
        self.calls.append(name)
        if isinstance(self.reply, Exception):
            raise self.reply
        if name == "target_status":
            return {"data": {"status": "connected", "target_id": "lab"}}
        return self.reply


def step(*actions, sid="inventory", deps=None):
    return TutorialStep(
        id=sid, title=sid, actor="machine", kind="write", description="Check the target",
        bang_commands=[encode_surface_action(surface, {"action": action}) for surface, action in actions],
        depends_on=deps or [],
    )


@pytest.mark.parametrize("reply,reason", [
    ({"isError": True, "data": {"ok": True}}, "error"),
    ({"data": {"status": "denied", "ok": False}}, "denied"),
    ({"data": {"status": "pending"}}, "ambiguous"),
    ({"structuredContent": {"result": {"status": "refused"}}}, "denied"),
    ({"content": [{"type": "text", "text": '{"ok":false}'}]}, "error"),
    ({"structuredContent": {"ok": True}, "content": [{"type": "text", "text": "denied"}]}, "denied"),
    ({"data": {"ok": True, "error": "private-value"}}, "error"),
    ({"data": {"ok": "false"}}, "ambiguous"),
    ({"isError": False, "data": None}, "ambiguous"),
    ({"isError": False, "data": "private-value"}, "ambiguous"),
    (TimeoutError("private-value"), "timeout"),
    (subprocess.TimeoutExpired("private-value", 1), "timeout"),
    (RuntimeError("private-value"), "error"),
    ({}, "ambiguous"),
])
@pytest.mark.parametrize("surface,first", [
    ("gui", "targets_list"), ("tui", "terminal_type"), ("vui", "voice_test"),
])
def test_failure_stops_next_command_and_keeps_payload_private(reply, reason, surface, first):
    client = Client(reply)
    res = execute_surface_step(step((surface, first), ("gui", "target_status")),
                               env="twinerd", env_target="lab", mcp_client=client)
    assert res["status"] == "failed"
    assert res["actions"][0]["outcome"] == reason
    assert len(client.calls) == 1
    assert "private-value" not in json.dumps(res)


@pytest.mark.parametrize("reply", [
    {"isError": False, "data": []},
    {"structuredContent": {"result": '[{"id": "lab"}]'}},
    {"content": [{"type": "text", "text": '[{"id":"lab","note":"private-value"}]'}]},
])
def test_confirmed_result_continues(reply):
    client = Client(reply)
    res = execute_surface_step(step(("gui", "targets_list"), ("gui", "target_status")),
                               env="twinerd", env_target="lab", mcp_client=client)
    assert res["status"] == "passed"
    assert client.calls == ["targets_list", "target_status"]
    assert "private-value" not in json.dumps(res)


def test_refusal_propagates_to_receipt_without_retry(monkeypatch, tmp_path):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = Tutorial(id="mesh", title="mesh", summary="Target check", steps=[
        step(("gui", "targets_list")),
        step(("gui", "target_status"), sid="status", deps=["inventory"]),
    ])
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    client = Client({"data": {"ok": False, "status": "denied", "detail": "private-value"}})
    dest = tmp_path / "run.json"
    _, run = runner.run_tutorial(tut.id, executor="surface", env="twinerd", env_target="lab",
                                 yes=True, receipt_out=str(dest), surface_mcp_client=client,
                                 use_llm=False)
    assert client.calls == ["targets_list"]
    assert run.step_results["inventory"]["status"] == "failed"
    assert "status" not in run.step_results
    receipt = json.loads(dest.read_text())
    assert receipt["overallStatus"] == run.overall_status != "completed"
    assert "denied" in receipt["steps"][0]["message"]
    assert "private-value" not in dest.read_text()


def test_rpc_does_not_drop_structured_denial(monkeypatch):
    client = bridge.TwinerdMcpClient()
    monkeypatch.setattr(client, "_rpc", lambda *a: {
        "structuredContent": {"ok": False, "status": "denied", "result": []},
        "content": [{"type": "text", "text": "[]"}],
    })
    res = execute_surface_step(step(("gui", "targets_list")), env="twinerd", mcp_client=client)
    assert res["status"] == "failed"
    assert res["actions"][0]["outcome"] == "denied"


def test_ndjson_timeout_includes_partial_line(tmp_path):
    binary = tmp_path / "no-response"
    binary.write_text("#!/bin/sh\nprintf '{'\nexec sleep 3\n")
    binary.chmod(0o700)
    client = bridge.TwinerdMcpClient(str(binary), timeout=0.1)
    with pytest.raises(TimeoutError):
        with client:
            pytest.fail("incomplete response accepted")
    assert client._proc is None


ROWS = [{"id": "left", "details": {"display": ":12"}, "novnc_url": "left-url"},
        {"target_id": "right", "display": ":12", "novnc_url": "right-url"}]


@pytest.mark.parametrize("vm,display,rows", [
    ("missing", ":12", ROWS), ("", None, ROWS), ("default", None, ROWS),
    ("left", ":13", ROWS), ("left", None, []),
    ("left", ":12", ROWS + [{"id": "left", "display": ":13"}]),
    ("left", None, [{"id": "left", "target_id": "other", "display": ":12"}]),
    ("left", None, [{"id": "left", "display": ":13", "details": {"display": ":12"}}]),
])
def test_unresolved_browser_does_not_launch_or_touch_profile(monkeypatch, tmp_path, vm, display, rows):
    monkeypatch.setattr(bridge, "discover_twinerd_targets", lambda: {"targets": rows})
    monkeypatch.setattr(bridge.subprocess, "Popen", lambda *a, **kw: pytest.fail("launch attempted"))
    monkeypatch.setattr(bridge.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("URL opened"))
    path = tmp_path / "unmodified"
    with pytest.raises(ValueError):
        bridge.launch_vm_browser_with_cdp(vm=vm, display=display, snapshot_dir=str(path), execute=True)
    assert not path.exists()


@pytest.mark.parametrize("rows", [ROWS, [{"id": "missing"}, {"id": "missing"}], [{}]])
@pytest.mark.parametrize("method", [bridge.run_twinerd_guide, bridge.run_twinerd_demo])
def test_invalid_target_stops_before_capture_or_control(method, rows):
    client = Client({"data": rows})
    tut = Tutorial(id="mesh", title="mesh", summary="No action", steps=[step(("gui", "target_status"))])
    args = {"use_kasm": True} if method is bridge.run_twinerd_guide else {"authorize_input": True, "dry_run": False}
    with pytest.raises(ValueError):
        method(tut, target_id="missing", mcp_client=client, **args)
    assert client.calls == ["targets_list"]


def test_discovery_preserves_ids_and_uses_matching_display(monkeypatch, tmp_path):
    monkeypatch.setenv("TWINERD_SESSION_REGISTRY_DIR", str(tmp_path))
    monkeypatch.delenv("COTUTORIAL_NOVNC_URL", raising=False)
    monkeypatch.setattr(bridge, "_probe_loopback_novnc_ports", lambda **kw: [])
    client = Client({"data": ROWS + [{"display": ":12"}]})
    found = bridge.discover_twinerd_targets(oqllm_token="", mcp_client=client)
    assert [r["target_id"] for r in found["targets"]] == ["left", "right"]
    monkeypatch.setattr(bridge, "discover_twinerd_targets", lambda: found)
    assert bridge._resolve_vm_target_meta("right", ":12") == (":12", "right-url", "")
    assert bridge._resolve_vm_target_meta("left", None) == (":12", "left-url", "")


def test_mcp_launch_denial_never_falls_back_to_host(monkeypatch, tmp_path):
    monkeypatch.setattr(bridge, "discover_twinerd_targets", lambda: {"targets": ROWS})
    monkeypatch.setattr(bridge, "find_twinerd_mcp_bin", lambda *a: "fake")
    monkeypatch.setattr(bridge.TwinerdMcpClient, "__enter__", lambda s: Client({"data": {"status": "denied"}}))
    monkeypatch.setattr(bridge.subprocess, "Popen", lambda *a, **kw: pytest.fail("host fallback"))
    with pytest.raises(RuntimeError, match="denied"):
        bridge.launch_vm_browser_with_cdp(vm="right", snapshot_dir=str(tmp_path), execute=True)


def test_denied_control_never_runs_demo_actions():
    class Denied(Client):
        def call_tool(self, name, arguments=None):
            self.calls.append(name)
            if name == "targets_list":
                return {"data": ROWS}
            if name == "desktop_observe":
                return {"data": {"ok": True}}
            return {"data": {"status": "denied", "detail": "private-value"}}

    client = Denied(None)
    tut = Tutorial(id="mesh", title="demo", summary="Demo", steps=[step(("gui", "target_status"))])
    with pytest.raises(RuntimeError, match="control_acquire returned denied"):
        bridge.run_twinerd_demo(tut, target_id="left", mcp_client=client,
                                authorize_input=True, dry_run=False, use_llm=False)
    assert client.calls == ["targets_list", "desktop_observe", "control_acquire"]


@pytest.mark.parametrize("target,rows", [("missing", ROWS), (None, ROWS), ("left", ROWS + [ROWS[0]])])
def test_no_input_sent_when_identity_is_uncertain(target, rows):
    client = Client({"data": rows})
    res = execute_surface_step(step(("tui", "terminal_type")), env="twinerd", env_target=target, mcp_client=client)
    assert res["status"] == "failed"
    assert client.calls == ["targets_list"]


def test_command_cannot_override_bound_device():
    client = Client({"data": ROWS})
    action = step(("gui", "desktop_observe"))
    action.bang_commands = [encode_surface_action("gui", {"action": "desktop_observe", "target_id": "right"})]
    res = execute_surface_step(action, env="twinerd", env_target="left", mcp_client=client)
    assert res["status"] == "failed"
    assert not client.calls


class LaunchClient(Client):
    def call_tool(self, name, arguments=None):
        if name == "targets_list":
            self.calls.append(name)
            return {"data": ROWS}
        return super().call_tool(name, arguments)


@pytest.mark.parametrize("reply,expected", [
    ({"launched": True, "pid": 42, "display": ":12"}, "success"),
    ({"data": {"status": "launched"}}, "success"),
    ({"launched": False, "ok": True}, "error"),
    ({"launched": "true", "pid": 42, "ok": True}, "ambiguous"),
    ({"launched": True}, "ambiguous"),
    ({"launched": True, "pid": True}, "ambiguous"),
    ({"launched": True, "pid": -1}, "ambiguous"),
    ({"launched": True, "pid": 42, "isError": True}, "error"),
    ({"data": {"launched": True, "pid": 42}, "status": "denied"}, "denied"),
    ({"data": {"launched": True, "pid": 42}, "content": [{"type": "text", "text": "timeout"}]}, "timeout"),
])
def test_launch_acknowledgment_is_tool_specific(reply, expected):
    assert bridge.mcp_outcome(reply, "app_launch") == expected
    assert bridge.mcp_outcome({"launched": True, "pid": 42}, "desktop_click") == "ambiguous"


def launch_run(monkeypatch, tmp_path, client, extra=None):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(runner, "analyze_blocker", lambda *args: None)
    verify = TutorialStep(id="verify", title="Verify result", actor="machine", kind="read",
                          description="Check exit", depends_on=["launch"], probe={"type": "shell"})
    tut = Tutorial(id="start", title="Launch", summary="Synthetic only", steps=[
        step(("gui", "app_launch"), sid="launch"), verify,
    ])
    if extra:
        tut.steps[0].bang_commands.append(extra)
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *args, **kwargs: tut)
    return dict(target=tut.id, executor="surface", env="twinerd", env_target="left",
                surface_mcp_client=client, yes=True, use_llm=False, receipt_out=str(tmp_path / "receipt.json"))


def test_launch_then_verify_separately_and_resume_only_verification(monkeypatch, tmp_path):
    payload = {"launched": True, "pid": 12345678, "display": ":12", "detail": "private-value"}
    client = LaunchClient({"structuredContent": {"result": payload},
                           "content": [{"type": "text", "text": json.dumps(payload)}]})
    options = launch_run(monkeypatch, tmp_path, client)
    checks = iter([{"status": "failed"}, {"status": "passed"}])
    monkeypatch.setattr(runner, "execute_read_probe", lambda *args, **kwargs: next(checks))
    _, run = runner.run_tutorial(**options)
    assert run.step_results["launch"]["status"] == "passed"
    assert run.step_results["verify"]["status"] == "failed"
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    assert receipt["overallStatus"] != "completed"
    assert "exit unverified" in receipt["steps"][0]["message"]
    for forbidden in ("private-value", "12345678"):
        assert forbidden not in json.dumps([receipt, run.step_results])
    _, resumed = runner.run_tutorial(**options, resume_run_id=run.run_id)
    assert resumed.overall_status == "completed"
    assert client.calls == ["targets_list", "app_launch"]


@pytest.mark.parametrize("reply", [{}, TimeoutError(), {"status": "denied"}])
def test_resume_cannot_repeat_unconfirmed_launch(monkeypatch, tmp_path, reply):
    client = LaunchClient(reply)
    options = launch_run(monkeypatch, tmp_path, client)
    _, run = runner.run_tutorial(**options)
    _, resumed = runner.run_tutorial(**options, resume_run_id=run.run_id)
    assert client.calls == ["targets_list", "app_launch"]
    assert resumed.step_results["launch"]["status"] == "failed"
    assert "verify" not in resumed.step_results


def test_legacy_ambiguous_launch_is_held_on_resume(monkeypatch, tmp_path):
    client = LaunchClient({})
    options = launch_run(monkeypatch, tmp_path, client)
    tut, run = runner.run_tutorial(**options)
    run.step_results["launch"]["actions"][0].pop("launch_attempted")
    runner.save_run(run, tut)
    _, resumed = runner.run_tutorial(**options, resume_run_id=run.run_id)
    assert client.calls.count("app_launch") == 1
    assert "held on resume" in resumed.step_results["launch"]["message"]


def test_resume_after_target_lookup_failure_can_launch_once(monkeypatch, tmp_path):
    client = LaunchClient({"launched": True, "pid": 42})
    options = launch_run(monkeypatch, tmp_path, client)
    options["env_target"] = "missing"
    _, run = runner.run_tutorial(**options)
    assert client.calls == ["targets_list"]
    options["env_target"] = "left"
    monkeypatch.setattr(runner, "execute_read_probe", lambda *args, **kwargs: {"status": "passed"})
    _, resumed = runner.run_tutorial(**options, resume_run_id=run.run_id)
    assert resumed.overall_status == "completed"
    assert client.calls == ["targets_list", "targets_list", "app_launch"]


def test_later_command_pause_cannot_repeat_launch(monkeypatch, tmp_path):
    client = LaunchClient({"launched": True, "pid": 42})
    options = launch_run(monkeypatch, tmp_path, client, extra="check-result")
    _, run = runner.run_tutorial(**options)
    assert run.step_results["launch"]["status"] == "awaiting_human"
    _, resumed = runner.run_tutorial(**options, resume_run_id=run.run_id)
    assert client.calls == ["targets_list", "app_launch"]
    assert "held on resume" in resumed.step_results["launch"]["message"]


@pytest.mark.parametrize("reply,expected", [
    ({"sent": True, "method": "notify-send", "target_id": "default"}, "success"),
    ({"structuredContent": {"result": {"sent": True, "method": "notify-send"}}}, "success"),
    ({"content": [{"type": "text", "text": '{"sent": true, "method": "notify-send"}'}]}, "success"),
    ({"isError": False, "data": {"sent": True}}, "success"),
    ({"sent": False, "error": "notification unavailable"}, "error"),
    ({"sent": False}, "error"),
    ({"sent": False, "ok": True}, "error"),
    ({"sent": "true"}, "ambiguous"),
    ({"sent": 1}, "ambiguous"),
    ({"sent": None}, "ambiguous"),
    ({"sent": True, "isError": True}, "error"),
    ({"sent": True, "error": "boom"}, "error"),
    ({"data": {"sent": True}, "status": "denied"}, "denied"),
    ({"data": {"sent": True}, "content": [{"type": "text", "text": "timeout"}]}, "timeout"),
])
def test_desktop_notify_sent_acknowledgment_is_tool_specific(reply, expected):
    assert bridge.mcp_outcome(reply, "desktop_notify") == expected
    assert bridge.mcp_outcome({"sent": True, "method": "notify-send"}, "desktop_click") == "ambiguous"


def test_twinerd_guide_opens_after_sent_notification_and_stops_on_failure(monkeypatch, tmp_path):
    class GuideClient(Client):
        def __init__(self, notify_reply):
            super().__init__(notify_reply)

        def call_tool(self, name, arguments=None):
            self.calls.append(name)
            if name == "targets_list":
                return {"data": ROWS}
            if name == "app_launch":
                return {"launched": True, "pid": 42}
            return self.reply

    monkeypatch.setattr(bridge, "_default_guide_dir", lambda: tmp_path)
    tut = Tutorial(
        id="notify-guide",
        title="Notify guide",
        summary="Human gate after OSD notification",
        steps=[
            TutorialStep(
                id="decide",
                title="Owner decision",
                actor="human",
                kind="decision",
                description="Approve",
                bang_commands=[],
            )
        ],
    )

    ok_client = GuideClient({"sent": True, "method": "notify-send", "target_id": "left"})
    res = bridge.run_twinerd_guide(
        tut,
        target_id="left",
        open_browser=True,
        use_kasm=False,
        mcp_client=ok_client,
    )
    assert res["osd_sent"] is True
    assert res["browser_launched"] is True
    assert ok_client.calls == ["targets_list", "desktop_notify", "app_launch"]
    assert (tmp_path / f"{res['run_id']}.html").exists()

    err_client = GuideClient({"sent": False, "error": "notification unavailable"})
    with pytest.raises(RuntimeError, match="desktop_notify returned error"):
        bridge.run_twinerd_guide(
            tut,
            target_id="left",
            open_browser=True,
            use_kasm=False,
            mcp_client=err_client,
        )
    assert err_client.calls == ["targets_list", "desktop_notify"]

    amb_client = GuideClient({"sent": "yes"})
    with pytest.raises(RuntimeError, match="desktop_notify returned ambiguous"):
        bridge.run_twinerd_guide(
            tut,
            target_id="left",
            open_browser=True,
            use_kasm=False,
            mcp_client=amb_client,
        )
    assert amb_client.calls == ["targets_list", "desktop_notify"]
