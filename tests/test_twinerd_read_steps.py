"""A read step runs its browser checks or says that it did not; a DOM action runs on a visible tab."""
from __future__ import annotations

from typing import Any, Dict, List

import pytest

from cotutorial import runner as cotutorial_runner, twinerd_executor
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.runner import run_tutorial
from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig, execute_twinerd_step

URL = "https://digitname.com/public"


def _session() -> BoundTabSession:
    return BoundTabSession(
        scope=TabScopeConfig(bound_url=URL, bound_host="digitname.com", browser="chrome", vm="default",
                             connector="twinerd", transfer_session=True),
        display=":100", novnc_url="", cdp_port=9223, target_id="TAB1",
        ws_url="ws://127.0.0.1:9223/devtools/page/TAB1", session_transfer_meta={},
    )


def _step(actions: List[Dict[str, Any]], *, kind: str = "read", probe: Dict[str, Any] | None = None) -> TutorialStep:
    return TutorialStep(id="check", title="Check", actor="machine", kind=kind, description="", actions=actions, probe=probe)


def _run(step: TutorialStep, monkeypatch: pytest.MonkeyPatch, *, failing: str = "", **options: Any):
    calls: List[str] = []

    def runner(ws_url: str, action: Dict[str, Any], **_: Any) -> Dict[str, Any]:
        calls.append(action["action"])
        return {"action": action["action"], "status": "failed" if action["action"] == failing else "passed", "result": {}}

    monkeypatch.setattr(twinerd_executor, "bind_scoped_tab_session", lambda **_: _session())
    options = {"executor": "twinerd", "yes": True, **options}
    monkeypatch.setattr(cotutorial_runner, "_resolve_tutorial",
                        lambda *_, **__: Tutorial(id="t", title="T", summary="", steps=[step]))
    _, run = run_tutorial("t", tab_url=URL, cdp_runner=runner, **options)
    return run.step_results["check"], calls


CHECKS = [{"action": "navigate", "url": URL}, {"action": "assert_text", "text": "Digitname"}]


def test_read_step_runs_its_browser_checks(monkeypatch):
    result, calls = _run(_step(CHECKS), monkeypatch)
    assert result["status"] == "passed"
    assert calls == ["navigate", "assert_text"]


def test_failed_browser_check_fails_the_read_step(monkeypatch):
    result, _ = _run(_step(CHECKS), monkeypatch, failing="assert_text")
    assert result["status"] == "failed"


def test_probe_still_decides_after_passing_browser_checks(monkeypatch, tmp_path):
    probe = {"type": "file_contains", "path": str(tmp_path / "absent"), "contains": "x"}
    result, calls = _run(_step(CHECKS, probe=probe), monkeypatch)
    assert calls == ["navigate", "assert_text"]
    assert result["status"] != "passed"


@pytest.mark.parametrize("options", [{"executor": "standard"}, {"yes": False}, {"dry_run": True}])
def test_checks_that_did_not_run_are_named(monkeypatch, options):
    result, calls = _run(_step(CHECKS), monkeypatch, **options)
    assert calls == []
    assert result["status"] == "unverified"
    assert "2 browser check(s) did not run" in result["message"]


@pytest.mark.parametrize("executor", ["standard", "twinerd"])
@pytest.mark.parametrize("action", [{"action": "click", "selector": "#a"}, {"action": "kvm_type", "text": "x"},
                                    {"action": "eval", "expression": "1"}])
def test_mutating_action_in_a_read_step_is_refused(monkeypatch, executor, action):
    result, calls = _run(_step([*CHECKS, action]), monkeypatch, executor=executor)
    assert calls == []
    assert result["status"] == "failed"
    assert action["action"] in result["message"] and "'check'" in result["message"]


def test_bound_tab_is_focused_once_before_the_first_dom_action():
    events: List[str] = []

    def runner(ws_url: str, action: Dict[str, Any], **_: Any) -> Dict[str, Any]:
        events.append(action["action"])
        return {"action": action["action"], "status": "passed"}

    result = execute_twinerd_step(_step(CHECKS, kind="write"), session=_session(), cdp_runner=runner,
                                  tab_activator=lambda ws: events.append(f"focus {ws[-4:]}"))
    assert events == ["focus TAB1", "navigate", "assert_text"]
    assert result["tab_focus"] == "focused"


def test_focus_uses_bring_to_front_by_default(monkeypatch):
    sent: List[str] = []

    def session(ws_url, rpc_fn, **_):
        return rpc_fn(lambda method, params=None: sent.append(method) or {})

    monkeypatch.setattr(twinerd_executor, "_cdp_rpc_session", session)
    monkeypatch.setattr(twinerd_executor, "execute_cdp_tab_action", lambda ws, act, **_: {"action": act["action"], "status": "passed"})
    execute_twinerd_step(_step(CHECKS, kind="write"), session=_session())
    assert sent == ["Page.bringToFront"]


def test_focus_failure_is_reported_in_the_step_result():
    def refuse(ws_url: str) -> None:
        raise ConnectionError("target closed")

    result = execute_twinerd_step(_step(CHECKS, kind="write"), session=_session(), tab_activator=refuse,
                                  cdp_runner=lambda ws, act, **_: {"action": act["action"], "status": "passed"})
    assert result["status"] == "passed"
    assert result["tab_focus"] == "failed" and result["tab_focus_error"] == "target closed"
    assert "could not be brought to the front" in result["message"]
