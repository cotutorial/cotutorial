"""Native action contracts must survive prose changes and executor=auto."""
from __future__ import annotations

import base64
import json

import pytest

from cotutorial import runner, task_router
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.surface_executor import encode_surface_action
from cotutorial.task_router import route_tutorial, route_tutorial_step
from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig, encode_twinerd_action_command

URL = "https://example.test/chat"
CHECK = {"action": "assert_text", "selector": "body", "contains": "Ready"}
CLICK = {"action": "click", "selector": "#chat-send"}
CMD = encode_twinerd_action_command(CLICK)
GUI = encode_surface_action("gui", {"action": "text_insert", "text": "Status Subactor"})


def step_for(actions, **options):
    return TutorialStep(**{
        "id": "chat", "actor": "machine", "kind": "write", "title": "click",
        "description": "Heyasa test chat on Twinerd", "actions": actions, **options,
    })


def tutorial(step):
    return Tutorial("test-chat", "Chat", "Exercise Heyasa", [step])


def routes(step, use_tui=True, env="logged-in-cdp-tab"):
    single = route_tutorial_step(step, env=env, use_twinerd_tui=use_tui)
    plan = route_tutorial(tutorial(step), env=env, use_twinerd_tui=use_tui)
    batch, = plan["decisions"]
    assert plan["executor_counts"] == {single["executor"]: 1}
    for key in ("selected_adapter", "executor", "human_gate_required"):
        assert single[key] == batch[key]
    return single


@pytest.mark.parametrize("use_tui", [True, False])
@pytest.mark.parametrize("description", ["Heyasa test chat on Twinerd", "CLI API form", "Logged-in browser form."])
@pytest.mark.parametrize("entry", [
    {"cmd": CMD}, {"payload": {"command": CMD}}, CLICK,
    {"uri": "browser://cdp/page/click", "payload": {"selector": "#chat-send"}},
    {"cmd": "twinerd-action-b64 " + base64.urlsafe_b64encode(json.dumps(CLICK).encode()).decode().rstrip("=")},
])
def test_native_actions_choose_the_scoped_executor(entry, description, use_tui):
    route = routes(step_for([entry], description=description), use_tui)
    assert route["selected_adapter"] == "cotutorial_scoped_tab"
    assert route["executor"] == "twinerd" and not route["human_gate_required"]


@pytest.mark.parametrize("use_tui", [True, False])
def test_bang_mapping_and_kvm_uris_route_like_the_executor(use_tui):
    assert routes(step_for([], bang_commands=[CMD]), use_tui)["executor"] == "twinerd"
    assert routes(step_for([{"cmd": CMD}], bang_commands=[CMD]), use_tui)["executor"] == "twinerd"
    for entry in [{"uri": "kvm://kvm/observe"}, {"uri": "twinerd://tab/click"}]:
        assert routes(step_for([entry]), use_tui)["executor"] == "twinerd"
    mapped = step_for([{"cmd": CMD}]).to_dict()
    assert route_tutorial_step(mapped, env="logged-in-cdp-tab", use_twinerd_tui=use_tui)["executor"] == "twinerd"


@pytest.mark.parametrize("use_tui", [True, False])
@pytest.mark.parametrize("surface", ["gui", "vui", "tui"])
def test_surface_commands_stay_on_surface_backend(surface, use_tui):
    payloads = {
        "gui": {"action": "text_insert", "text": "private-message-123"},
        "tui": {"action": "terminal_type", "text": "private-message-123"},
        "vui": {"action": "voice_dispatch", "utterance": "wpisz private-message-123"},
    }
    command = encode_surface_action(surface, payloads[surface])
    dec = routes(step_for([{"cmd": command}]), use_tui, "docker-novnc")
    assert dec["executor"] == "surface" and not dec["human_gate_required"]
    assert "private-message-123" not in json.dumps(dec)


@pytest.mark.parametrize("use_tui", [True, False])
@pytest.mark.parametrize("fields", [
    {"actor": "human"}, {"kind": "manual"}, {"description": "CAPTCHA"},
    {"title": "2FA required"}, {"description": "approve this step"},
    {"title": "[root] change settings"},
    {"actions": [{"cmd": CMD}, {"cmd": "echo do-not-drop"}]},
    {"bang_commands": ["echo do-not-drop"]}, {"actions": [{"cmd": CMD}, {"cmd": GUI}]},
    {"actions": [{"cmd": "twinerd-action-b64 malformed"}]},
    {"actions": [{"cmd": "twinerd-action"}]},
    {"actions": [{"cmd": "gui-action invalid"}]},
    {"actions": [{"cmd": encode_twinerd_action_command({"action": "unknown"})}]},
    {"actions": [{"cmd": GUI}], "description": "enter password"},
])
def test_ambiguous_or_restricted_steps_wait_for_a_human(fields, use_tui):
    route = routes(step_for(fields.get("actions", [{"cmd": CMD}]),
                            **{k: v for k, v in fields.items() if k != "actions"}), use_tui)
    assert route["executor"] == "human_gate" and route["human_gate_required"]


def run_auto(monkeypatch, step, *, outcome="passed", **kwargs):
    actions = []
    session = BoundTabSession(
        scope=TabScopeConfig(bound_url=URL, bound_host="example.test", browser="chrome",
                             vm="default", connector="twinerd", transfer_session=False),
        display=":100", novnc_url="", cdp_port=9223, target_id="test",
        ws_url="ws://127.0.0.1:9223/devtools/page/test", session_transfer_meta={},
    )

    def cdp(ws, action, **opts):
        actions.append(action["action"])
        return {"action": action["action"], "status": outcome, "result": {}}

    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **kw: tutorial(step))
    monkeypatch.setattr(runner, "_execute_step_commands", lambda *a, **kw: pytest.fail("unwanted shell"))
    _, run = runner.run_tutorial(
        "test-chat", executor="auto", yes=kwargs.pop("yes", True), use_llm=False,
        tab_url=URL, twinerd_session=session, cdp_runner=cdp, **kwargs,
    )
    return run.step_results["chat"], actions


@pytest.mark.parametrize("outcome", ["passed", "failed"])
def test_auto_read_checks_reach_the_browser_and_decide_the_result(monkeypatch, outcome):
    result, calls = run_auto(monkeypatch, step_for([CHECK], kind="read"), outcome=outcome)
    assert calls == ["assert_text"]
    assert result["status"] == outcome and result["selected_adapter"] == "cotutorial_scoped_tab"


def test_failed_browser_check_is_not_hidden_by_passing_probe(monkeypatch, tmp_path):
    p = tmp_path / "present"
    p.write_text("exists")
    step = step_for([CHECK], kind="read", probe={"type": "file_contains", "path": str(p), "text": "exists"})
    assert runner.execute_read_probe(step.probe)["status"] == "passed"
    result, calls = run_auto(monkeypatch, step, outcome="failed")
    assert result["status"] == "failed" and calls == ["assert_text"]


@pytest.mark.parametrize("changes", [{"description": "CAPTCHA"}, {"requires_grant": True}])
def test_auto_read_honours_gates(monkeypatch, changes):
    result, calls = run_auto(monkeypatch, step_for([CHECK], kind="read", **changes))
    assert not calls and result["status"] == "awaiting_human"


def test_stale_auto_plan_must_not_omit_new_approval(monkeypatch):
    step = step_for([{"cmd": CMD}])
    plan = route_tutorial(tutorial(step), env="logged-in-cdp-tab")
    step.description = "Complete CAPTCHA"
    result, calls = run_auto(monkeypatch, step, routed_plan=plan)
    assert not calls and result["status"] == "awaiting_human"


def test_cached_shell_route_cannot_reinterpret_typed_actions(monkeypatch):
    step = step_for([{"cmd": CMD}])
    plan = route_tutorial(tutorial(step), env="logged-in-cdp-tab")
    plan["decisions"][0]["executor"] = "shell"
    result, calls = run_auto(monkeypatch, step, routed_plan=plan)
    assert result["status"] == "passed" and calls == ["click"]


def test_unknown_or_mixed_actions_never_run_a_partial_step(monkeypatch):
    for actions in [[{"cmd": CMD}, {"cmd": "echo do-not-drop"}], [{"cmd": "twinerd-action-b64 malformed"}]]:
        result, calls = run_auto(monkeypatch, step_for(actions))
        assert not calls and result["status"] == "awaiting_human"


@pytest.mark.parametrize("exists", [True, False])
def test_routed_check_and_probe_must_both_pass(monkeypatch, tmp_path, exists):
    p = tmp_path / "result"
    if exists:
        p.write_text("ready")
    step = step_for([CHECK], kind="read", probe={"type": "file_contains", "path": str(p), "text": "ready"})
    result, calls = run_auto(monkeypatch, step)
    assert result["status"] == ("passed" if exists else "failed")
    assert calls == ["assert_text"]


def test_raw_payload_is_not_sent_to_the_adapter_selector(monkeypatch):
    received = []

    class Capture:
        @staticmethod
        def route_workflow(payloads, env):
            received.extend(payloads)
            return {"decisions": [{"step_id": p["step_id"], "selected_adapter": "shell_api_direct"}
                                  for p in payloads]}

    monkeypatch.setattr(task_router, "_load_twinerd_router", lambda: Capture)
    cmd = encode_twinerd_action_command({"action": "fill", "value": "https://example.test/do-not-export-123"})
    plan = route_tutorial(tutorial(step_for([{"cmd": cmd}])), env="logged-in-cdp-tab")
    assert plan["decisions"][0]["executor"] == "twinerd"
    assert "do-not-export-123" not in json.dumps([plan, received])


def test_gated_command_does_not_repeat_form_input(monkeypatch):
    cmd = encode_twinerd_action_command({"action": "fill", "value": "private-input-123"})
    step = step_for([], description="CAPTCHA", bang_commands=[cmd])
    result, calls = run_auto(monkeypatch, step)
    assert not calls and result["status"] == "awaiting_human"
    assert "private-input-123" not in json.dumps(result)


@pytest.mark.parametrize("options", [{"yes": False}, {"dry_run": True}])
def test_auto_does_not_authorize_an_unrequested_check(monkeypatch, options):
    result, calls = run_auto(monkeypatch, step_for([CHECK], kind="read"), **options)
    assert result["status"] == "unverified" and not calls


def test_auto_write_executes_once_and_read_may_not_click(monkeypatch):
    result, calls = run_auto(monkeypatch, step_for([{"cmd": CMD}]))
    assert result["status"] == "passed" and calls == ["click"]
    result, calls = run_auto(monkeypatch, step_for([CLICK], kind="read"))
    assert not calls and result["status"] == "failed"


def test_backend_gate_cannot_be_overridden_by_native_command(monkeypatch):
    class Gate:
        @staticmethod
        def route_workflow(payloads, env):
            return {"decisions": [{"step_id": p["step_id"], "selected_adapter": "human_gate",
                                   "human_gate_required": True} for p in payloads]}

    monkeypatch.setattr(task_router, "_load_twinerd_router", lambda: Gate)
    result, calls = run_auto(monkeypatch, step_for([{"cmd": CMD}]))
    assert not calls and result["status"] == "awaiting_human"
