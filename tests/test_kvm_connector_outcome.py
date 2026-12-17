"""KVM connector routes are judged by their declared outcome (PLF-019 / ticket-192)."""
from __future__ import annotations

import sys
import types
from typing import Any, Dict, List

import pytest

from cotutorial import twinerd_bridge, twinerd_executor
from cotutorial.models import KvmDemoAction
from cotutorial.twinerd_bridge import execute_kvm_route, kvm_reply
from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig, execute_kvm_tab_action

READ = "kvm://host/screen/query/capture"
COMMAND = "kvm://host/window/command/maximize"


def _action(uri: str = READ, step: str = "s1") -> KvmDemoAction:
    return KvmDemoAction(step_id=step, description="d", kvm_uri=uri, mcp_tool="desktop_observe")


@pytest.mark.parametrize(
    ("result", "is_error", "text"),
    [
        ({"ok": True, "outcome": "success"}, False, None),
        ({"ok": True, "degraded": True, "outcome": "degraded-backend"}, True, "degraded-backend"),
        ({"ok": False, "outcome": "precondition-unmet"}, True, "precondition-unmet"),
        ({"ok": False, "outcome": "failed", "texts": ["backend down"]}, True, "backend down"),
        ({"ok": True, "outcome": "contract-violation"}, True, "contract-violation"),
    ],
)
def test_only_success_outcome_is_not_an_error(result, is_error, text):
    reply = kvm_reply(result)
    assert reply["isError"] is is_error
    assert reply["outcome"] == result["outcome"]
    if text:
        assert reply["texts"][0] == text


def test_mcp_style_and_malformed_results():
    legacy = {"isError": True, "texts": ["lock held"]}
    assert kvm_reply(legacy) is legacy
    assert kvm_reply(None) == {"isError": True, "outcome": "contract-violation", "texts": ["contract-violation"]}


@pytest.fixture
def connector(monkeypatch):
    """A stand-in for urirun_connector_kvm with its public refusal contract."""
    calls: List[str] = []
    module = types.ModuleType("urirun_connector_kvm")

    class RouteRefused(PermissionError):
        def __init__(self, code: str, uri: str) -> None:
            self.code, self.uri = code, uri
            super().__init__(f"{code}: {uri}")

    def execute_uri(uri: str, payload: Dict[str, Any] | None = None, *, allow_command: bool = False):
        assert allow_command is False
        calls.append(uri)
        if uri == COMMAND:
            raise RouteRefused("command-not-allowed", uri)
        if uri.endswith("/undeclared"):
            raise RouteRefused("undeclared-route", uri)
        return {"ok": True, "degraded": True, "outcome": "degraded-backend"}

    module.RouteRefused, module.execute_uri = RouteRefused, execute_uri
    monkeypatch.setitem(sys.modules, "urirun_connector_kvm", module)
    monkeypatch.setattr(twinerd_bridge, "kvm_connector_available", lambda: True)
    return calls


def test_connector_never_receives_command_permission(connector):
    refused = execute_kvm_route(_action(COMMAND), connector="kvm")
    assert refused == {"isError": True, "outcome": "refused", "code": "command-not-allowed",
                       "texts": ["command-not-allowed"]}
    undeclared = execute_kvm_route(_action("kvm://host/x/undeclared"), connector="kvm")
    assert undeclared["code"] == "undeclared-route" and undeclared["isError"] is True


def test_degraded_read_is_an_error_not_a_success(connector):
    reply = execute_kvm_route(_action(), connector="kvm")
    assert reply["isError"] is True and reply["outcome"] == "degraded-backend"
    assert connector == [READ]


def test_unimportable_connector_falls_back_to_twinerd(monkeypatch):
    monkeypatch.setitem(sys.modules, "urirun_connector_kvm", None)
    monkeypatch.setattr(twinerd_bridge, "kvm_connector_available", lambda: True)
    with pytest.raises(RuntimeError, match="TwinerdMcpClient required"):
        execute_kvm_route(_action(), connector="kvm")


def test_injected_executor_results_are_judged_too():
    reply = execute_kvm_route(_action(), connector="kvm",
                              kvm_executor=lambda uri, params: {"ok": True, "outcome": "success", "data": uri})
    assert reply["isError"] is False and reply["data"] == READ


def _session() -> BoundTabSession:
    return BoundTabSession(
        scope=TabScopeConfig(bound_url="https://digitname.com/public", bound_host="digitname.com",
                             browser="chrome", vm="default", connector="kvm", transfer_session=True),
        display=":100", novnc_url="http://127.0.0.1:6080/vnc.html", cdp_port=9223, target_id="TAB1",
        ws_url="ws://127.0.0.1:9223/devtools/page/TAB1",
    )


def test_kvm_plan_fails_and_stops_after_a_failed_route(monkeypatch):
    planned = [_action(READ, "s1"), _action("kvm://host/screen/query/pixel", "s2")]
    monkeypatch.setattr(twinerd_executor, "plan_kvm_demo_actions", lambda *a, **kw: planned)
    routes: List[str] = []

    def executor(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name.startswith("kvm://"):
            routes.append(name)
            return {"ok": False, "outcome": "precondition-unmet"}
        return {"isError": False, "images": []}

    out = execute_kvm_tab_action({"action": "kvm_plan", "use_llm": False}, session=_session(),
                                 kvm_executor=executor, tab_focus_verifier=lambda _w, _h: "https://digitname.com/x")
    assert out["status"] == "failed" and out["error"] == "kvm_route_failed"
    assert out["result"]["executed"] == [{"tool": "desktop_observe", "ok": False, "outcome": "precondition-unmet"}]
    assert routes == [READ]


def test_kvm_plan_passes_when_every_route_succeeds(monkeypatch):
    monkeypatch.setattr(twinerd_executor, "plan_kvm_demo_actions", lambda *a, **kw: [_action()])
    out = execute_kvm_tab_action(
        {"action": "kvm_plan", "use_llm": False}, session=_session(),
        kvm_executor=lambda name, _args: {"ok": True, "outcome": "success"} if name.startswith("kvm://") else {"isError": False},
        tab_focus_verifier=lambda _w, _h: "https://digitname.com/x",
    )
    assert out["status"] == "passed" and "error" not in out
