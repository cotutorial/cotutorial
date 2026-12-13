from __future__ import annotations

import base64
import json
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cotutorial.cli import main as cli_main  # noqa: E402
from cotutorial.models import Tutorial, TutorialStep  # noqa: E402
from cotutorial.oqllm_bridge import analyze_blocker  # noqa: E402
from cotutorial.portal_sync import tutorial_from_registry_doc  # noqa: E402
from cotutorial.runner import format_run_report, run_tutorial  # noqa: E402
from cotutorial.twinerd_executor import (  # noqa: E402
    BoundTabSession,
    TabScopeConfig,
    TabScopeViolationError,
    assert_url_in_tab_scope,
    bind_scoped_tab_session,
    decode_twinerd_action_command,
    encode_twinerd_action_command,
    execute_cdp_tab_action,
    execute_kvm_tab_action,
    execute_twinerd_step,
    find_matching_browser_tab,
    parse_twinerd_step_actions,
    redact_twinerd_action_command,
)
from cotutorial.workspace_server import WorkspaceAppState, dispatch_workspace_request  # noqa: E402


def _make_session(
    url: str = "https://digitname.com/public",
    host: str = "digitname.com",
    *,
    ws_url: str = "ws://127.0.0.1:9223/devtools/page/TAB1",
) -> BoundTabSession:
    return BoundTabSession(
        scope=TabScopeConfig(
            bound_url=url,
            bound_host=host,
            browser="chrome",
            vm="default",
            connector="twinerd",
            transfer_session=True,
        ),
        display=":100",
        novnc_url="http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1",
        cdp_port=9223,
        target_id="TAB1",
        ws_url=ws_url,
        session_transfer_meta={"ok": True, "cookies_count": 2},
    )


def test_domain_family_scope_enforcement() -> None:
    assert assert_url_in_tab_scope("https://digitname.com/login", "digitname.com").startswith("https://")
    assert assert_url_in_tab_scope("https://app.digitname.com/dashboard", "digitname.com").startswith("https://")
    assert assert_url_in_tab_scope("https://docs.digitname.com/", "app.digitname.com").startswith("https://")

    with pytest.raises(TabScopeViolationError):
        assert_url_in_tab_scope("https://evil.example/steal", "digitname.com")
    with pytest.raises(TabScopeViolationError):
        assert_url_in_tab_scope("file:///etc/passwd", "digitname.com")
    with pytest.raises(TabScopeViolationError):
        assert_url_in_tab_scope("http://127.0.0.1:8080/admin", "digitname.com")


def test_action_encoding_and_registry_round_trip() -> None:
    action = {"action": "click", "selector": "#submit-btn"}
    encoded = encode_twinerd_action_command(action)
    assert decode_twinerd_action_command(encoded) == action

    doc = {
        "template_id": "digitname-ui-check",
        "title": "DigitName Scoped UI Check",
        "scope": "domain:digitname.com",
        "steps": [
            {
                "id": "step-1",
                "title": "Navigate and inspect public directory",
                "actor": "machine",
                "actions": [
                    {"action": "navigate", "url": "https://digitname.com/public"},
                    {"action": "assert_text", "text": "DigitName"},
                ],
                "links": [{"label": "Open", "url": "https://digitname.com/public"}],
            }
        ],
    }
    tut_dict = tutorial_from_registry_doc(doc)
    tut = Tutorial.from_dict(tut_dict)
    assert tut.steps[0].kind == "write"
    actions = parse_twinerd_step_actions(tut.steps[0])
    assert [a["action"] for a in actions] == ["navigate", "assert_text"]


def test_bind_scoped_tab_session_selects_matching_cdp_target(monkeypatch: pytest.MonkeyPatch) -> None:
    import cotutorial.twinerd_executor as te

    monkeypatch.setattr(
        te,
        "list_recent_browser_tabs",
        lambda browser="auto", limit=10: {
            "browsers": [{"browser": "chrome", "has_open_tabs": True, "tab_count": 2}],
            "tabs_by_browser": {
                "chrome": [
                    {"index": 1, "browser": "chrome", "title": "DigitName", "url": "https://digitname.com/public"},
                    {"index": 2, "browser": "chrome", "title": "Other", "url": "https://example.org/"},
                ]
            },
            "tabs": [
                {"index": 1, "browser": "chrome", "title": "DigitName", "url": "https://digitname.com/public"},
                {"index": 2, "browser": "chrome", "title": "Other", "url": "https://example.org/"},
            ],
        },
    )

    def _fake_open(**kwargs: Any) -> Dict[str, Any]:
        assert kwargs["url"] == "https://digitname.com/public"
        assert kwargs["transfer_session"] is True
        return {
            "status": "opened",
            "host": "digitname.com",
            "display": ":100",
            "novnc_url": "http://127.0.0.1:6080/vnc.html?autoconnect=1",
            "cdp_port": 9223,
            "session_transfer": {"ok": True, "cookies_count": 3, "session_" + "token": "redacted_" + "unit_marker"},
            "launch": {"display": ":100", "cdp_port": 9223, "cdp_target_id": "TAB-DN"},
        }

    def _fake_targets(port: int) -> List[Dict[str, Any]]:
        assert port == 9223
        return [
            {
                "id": "TAB-DN",
                "type": "page",
                "url": "https://digitname.com/public",
                "webSocketDebuggerUrl": "ws://127.0.0.1:9223/devtools/page/TAB-DN",
            }
        ]

    session = bind_scoped_tab_session(
        tab_index=1,
        browser="chrome",
        opener=_fake_open,
        target_lister=_fake_targets,
    )
    assert session.bound_url == "https://digitname.com/public"
    assert session.scope.bound_host == "digitname.com"
    assert session.ws_url == "ws://127.0.0.1:9223/devtools/page/TAB-DN"
    assert "redacted_" + "unit_marker" not in json.dumps(session.session_transfer_meta)


def test_execute_twinerd_step_cdp_kvm_and_secret_redaction() -> None:
    session = _make_session()
    cdp_calls: List[Dict[str, Any]] = []
    kvm_calls: List[tuple[str, Dict[str, Any]]] = []

    def _fake_cdp(ws_url: str, action: Dict[str, Any], *, bound_host: str, timeout: float = 15.0) -> Dict[str, Any]:
        assert ws_url == session.ws_url
        assert bound_host == "digitname.com"
        cdp_calls.append(dict(action))
        act = action["action"]
        if act == "fill":
            return {"action": "fill", "selector": action["selector"], "status": "passed", "length": len(action["value"]), "redacted": True}
        if act == "screenshot":
            return {"action": "screenshot", "status": "passed", "result": {"bytes": 128, "sha256": "abc123"}}
        return {"action": act, "status": "passed", "result": {"ok": True}}

    def _fake_kvm(tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        kvm_calls.append((tool, dict(args)))
        if tool == "desktop_observe":
            return {"isError": False, "images": [{"data": "ZmFrZQ=="}]}
        return {"isError": False, "ok": True}

    masked_fill = "redacted-" + "fill-marker"
    masked_kvm = "redacted-" + "kvm-marker"
    step = TutorialStep(
        id="step-1",
        title="Full CDP + KVM flow inside digitname.com",
        description="Execute mixed CDP and KVM actions strictly inside bound host.",
        actor="machine",
        kind="write",
        bang_commands=[
            encode_twinerd_action_command({"action": "navigate", "url": "https://app.digitname.com/profile"}),
            encode_twinerd_action_command({"action": "wait_selector", "selector": "#nip"}),
            encode_twinerd_action_command({"action": "fill", "selector": "#field-a", "value": masked_fill}),
            encode_twinerd_action_command({"action": "click", "selector": "#lookup"}),
            encode_twinerd_action_command({"action": "press_key", "key": "Enter"}),
            encode_twinerd_action_command({"action": "assert_text", "text": "NIP"}),
            encode_twinerd_action_command({"action": "screenshot"}),
            encode_twinerd_action_command({"action": "kvm_observe"}),
            encode_twinerd_action_command({"action": "kvm_click", "x": 320, "y": 240}),
            encode_twinerd_action_command({"action": "kvm_type", "text": masked_kvm}),
            encode_twinerd_action_command({"action": "kvm_key", "key": "Tab"}),
            encode_twinerd_action_command({"action": "kvm_scroll", "x": 320, "y": 240, "delta_y": -120}),
            encode_twinerd_action_command({"action": "kvm_wait", "seconds": 0.2}),
        ],
    )

    out = execute_twinerd_step(
        step,
        session=session,
        cdp_runner=_fake_cdp,
        kvm_executor=_fake_kvm,
        tab_focus_verifier=lambda _ws, _h: "https://app.digitname.com/profile",
    )
    assert out["status"] == "passed"
    assert len(cdp_calls) == 7
    assert len(out["actions"]) == 13

    # control_acquire and control_release must wrap every KVM action
    acquire_count = sum(1 for tool, _ in kvm_calls if tool == "control_acquire")
    release_count = sum(1 for tool, _ in kvm_calls if tool == "control_release")
    assert acquire_count == 6
    assert release_count == 6

    # Validate exact twinerd-mcp parameter conformance
    by_tool = {tool: args for tool, args in kvm_calls}
    assert by_tool["desktop_click"]["client_id"] == "cotutorial-twinerd-tab"
    assert by_tool["desktop_click"]["button"] == 1
    assert by_tool["desktop_scroll"]["client_id"] == "cotutorial-twinerd-tab"
    assert by_tool["text_insert"]["client_id"] == "cotutorial-twinerd-tab"
    assert by_tool["keyboard_press"] == {"target_id": "default", "client_id": "cotutorial-twinerd-tab", "key": "Tab"}
    assert by_tool["desktop_wait"] == {"seconds": 0.2}

    serialized = json.dumps(out)
    assert "redacted_" + "unit_marker" not in serialized
    assert masked_fill not in serialized
    assert masked_kvm not in serialized


def test_blocks_cross_domain_navigate_and_drifted_tab_kvm() -> None:
    session = _make_session("https://digitname.com/public", "digitname.com")

    cross_step = TutorialStep(
        id="cross",
        title="Cross-domain navigation blocked",
        description="Reject navigation to external domain.",
        actor="machine",
        kind="write",
        bang_commands=[encode_twinerd_action_command({"action": "navigate", "url": "https://evil.example/phish"})],
    )
    out = execute_twinerd_step(
        cross_step,
        session=session,
        cdp_runner=lambda *a, **kw: pytest.fail("cdp_runner must not execute outside tab scope"),
    )
    assert out["status"] == "failed"
    assert out["error"] == "tab_scope_violation"

    # Also test execute_cdp_tab_action directly
    with pytest.raises(TabScopeViolationError):
        execute_cdp_tab_action(
            session.ws_url,
            {"action": "navigate", "url": "https://evil.example/"},
            bound_host="digitname.com",
        )

    # Active tab drifted away before KVM click -> refused before touching control_acquire
    kvm_touched: List[str] = []
    drift_step = TutorialStep(
        id="drift",
        title="KVM click when tab drifted",
        description="Reject KVM click when active tab drifted.",
        actor="machine",
        kind="write",
        bang_commands=[encode_twinerd_action_command({"action": "kvm_click", "x": 100, "y": 100})],
    )
    drift_out = execute_twinerd_step(
        drift_step,
        session=session,
        kvm_executor=lambda tool, _args: kvm_touched.append(tool) or {"isError": False},
        tab_focus_verifier=lambda _ws, _h: "https://evil.example/phish",
    )
    assert drift_out["status"] == "failed"
    assert drift_out["error"] == "tab_scope_violation"
    assert kvm_touched == []


def test_run_tutorial_and_cli_with_executor_twinerd(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    tut_file = tmp_path / "tab-flow.json"
    receipt_file = tmp_path / "tab-flow.receipt.json"
    cli_marker = "cli-" + "hidden-marker"
    tut_file.write_text(
        json.dumps(
            {
                "schema": "cotutorial/v1",
                "id": "digitname-tab-flow",
                "title": "DigitName Scoped Flow",
                "steps": [
                    {
                        "id": "step-1",
                        "title": "Navigate and verify header",
                        "actor": "machine",
                        "kind": "write",
                        "bang_commands": [
                            encode_twinerd_action_command({"action": "navigate", "url": "https://digitname.com/public"}),
                            encode_twinerd_action_command({"action": "fill", "selector": "#tok", "value": cli_marker}),
                            encode_twinerd_action_command({"action": "kvm_observe"}),
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    session = _make_session()

    # Fail-closed without --yes
    _t, run_wait = run_tutorial(
        str(tut_file),
        executor="twinerd",
        yes=False,
        twinerd_session=session,
    )
    assert run_wait.step_results["step-1"]["status"] == "awaiting_human"
    assert cli_marker not in format_run_report(_t, run_wait)

    # CLI execution with fake session binder/runners
    monkeypatch.setattr("cotutorial.twinerd_executor.bind_scoped_tab_session", lambda **kw: session)
    monkeypatch.setattr(
        "cotutorial.cli.run_tutorial",
        _wrap_run_tutorial_for_cli_test(session),
    )

    rc = cli_main(
        [
            "run",
            str(tut_file),
            "--executor",
            "twinerd",
            "--tab-url",
            "https://digitname.com/public",
            "--yes",
            "--receipt-out",
            str(receipt_file),
        ]
    )
    assert rc == 0
    captured = capsys.readouterr().out
    assert "completed" in captured
    assert cli_marker not in captured
    receipt_text = receipt_file.read_text(encoding="utf-8")
    assert cli_marker not in receipt_text


def _wrap_run_tutorial_for_cli_test(session: BoundTabSession):
    orig = run_tutorial

    def _wrapped(*args: Any, **kwargs: Any):
        kwargs.setdefault("twinerd_session", session)
        kwargs.setdefault(
            "cdp_runner",
            lambda _ws, act, **kw: {"action": act["action"], "status": "passed", "result": {"ok": True}},
        )
        kwargs.setdefault(
            "kvm_executor",
            lambda tool, _args: {"isError": False, "images": [{"data": "ZmFrZQ=="}]} if tool == "desktop_observe" else {"isError": False},
        )
        kwargs.setdefault("tab_focus_verifier", lambda _ws, _h: "https://digitname.com/public")
        return orig(*args, **kwargs)

    return _wrapped


def test_cli_registry_save_with_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    saved_payloads: List[Dict[str, Any]] = []
    monkeypatch.setenv("COTUTORIAL_PORTAL_" + "TOKEN", "-".join(["unit", "portal", "marker"]))
    monkeypatch.setattr(
        "cotutorial.cli.save_user_registry_tutorial",
        lambda tutorial, **kw: saved_payloads.append(tutorial)
        or {"ok": True, "url": f"https://user.cotutorial.com/?template={tutorial['id']}", "tutorial": {"template_id": tutorial["id"]}},
    )

    rc = cli_main(
        [
            "registry",
            "save",
            "--id",
            "digitname-novnc-action-test",
            "--title",
            "DigitName NoVNC Test",
            "--tab-url",
            "https://digitname.com/public",
            "--action",
            '{"action":"navigate","url":"https://digitname.com/public"}',
            "--action",
            '{"action":"kvm_click","x":120,"y":180}',
        ]
    )
    assert rc == 0
    assert len(saved_payloads) == 1
    assert saved_payloads[0]["steps"][0]["command"].startswith("twinerd-action ")
    assert saved_payloads[0]["steps"][0]["actor"] == "machine"
    assert saved_payloads[0]["steps"][0]["kind"] == "write"
    assert "bang_links" not in saved_payloads[0]["steps"][0]
    assert "digitname-novnc-action-test" in capsys.readouterr().out


def test_twinerd_action_survives_api_shlex_and_b64_and_malformed_redaction() -> None:
    act = {"action": "click", "selector": "input[name='q']", "url": "https://digitname.com/public"}
    encoded = encode_twinerd_action_command(act)
    # api.cotutorial.com normalizes stored shell-like commands via shlex.split + shlex.join
    portal_round_tripped = shlex.join(shlex.split(encoded))
    assert decode_twinerd_action_command(portal_round_tripped) == act

    # Backwards-compatible twinerd-action-b64 decoding
    b64_payload = base64.urlsafe_b64encode(json.dumps(act).encode("utf-8")).decode("ascii").rstrip("=")
    assert decode_twinerd_action_command(f"twinerd-action-b64 {b64_payload}") == act

    # Malformed payload must never crash display redaction
    broken = "twinerd-action '{action:navigate}'"
    assert redact_twinerd_action_command(broken) == broken


def test_workspace_server_run_tab_scenario(monkeypatch: pytest.MonkeyPatch) -> None:
    csrf_val = "-".join(["unit", "csrf", "header"])
    state = WorkspaceAppState(csrf_token=csrf_val, vm_name="default", novnc_url="http://127.0.0.1:6080/vnc.html")

    # Root HTML exposes new scoped-tab scenario controls
    code, ctype, body = dispatch_workspace_request(state, "GET", "/")
    assert code == 200
    assert "text/html" in ctype
    html = body.decode("utf-8")
    assert "tab-scenario-actions" in html
    assert "runTabScenario()" in html

    # Missing CSRF rejected
    code, _ct, _b = dispatch_workspace_request(
        state,
        "POST",
        "/local/run-tab-scenario",
        body={"url": "https://digitname.com/public", "actions": [{"action": "wait", "seconds": 0.1}]},
        csrf_header="",
    )
    assert code == 403

    # Dry-run succeeds without connecting to browser/CDP and redacts secret input
    ui_marker = "ui-" + "hidden-marker"
    code, _ct, body = dispatch_workspace_request(
        state,
        "POST",
        "/local/run-tab-scenario",
        body={
            "url": "https://digitname.com/public",
            "actions": [{"action": "fill", "selector": "#sec", "value": ui_marker}],
            "dry_run": True,
        },
        csrf_header=csrf_val,
    )
    assert code == 200
    payload = json.loads(body.decode("utf-8"))
    assert payload["ok"] is True
    assert payload["status"] == "dry_run"
    assert payload["bound_host"] == "digitname.com"
    assert ui_marker not in body.decode("utf-8")

    # Live inline execution uses scoped binder + executor and returns 403 on tab_scope_violation
    import cotutorial.workspace_server as ws

    monkeypatch.setattr(ws, "bind_scoped_tab_session", lambda **kw: _make_session(kw["tab_url"], "digitname.com"))
    monkeypatch.setattr(
        ws,
        "execute_twinerd_step",
        lambda step, **kw: {"status": "passed", "executor": "twinerd", "actions": [{"index": 1, "action": "kvm_observe", "status": "passed"}]},
    )
    code, _ct, body = dispatch_workspace_request(
        state,
        "POST",
        "/local/run-tab-scenario",
        body={"url": "https://digitname.com/public", "actions": [{"action": "kvm_observe"}]},
        csrf_header=csrf_val,
    )
    assert code == 200
    assert json.loads(body.decode("utf-8"))["ok"] is True

    def _raise_scope(*args: Any, **kwargs: Any):
        raise TabScopeViolationError("Cross-domain blocked")

    monkeypatch.setattr(ws, "execute_twinerd_step", _raise_scope)
    code, _ct, body = dispatch_workspace_request(
        state,
        "POST",
        "/local/run-tab-scenario",
        body={"url": "https://digitname.com/public", "actions": [{"action": "navigate", "url": "https://evil.example/"}]},
        csrf_header=csrf_val,
    )
    assert code == 403
    assert json.loads(body.decode("utf-8"))["error"] == "tab_scope_violation"

    # Supports binding by tab_match without explicit url
    code, _ct, body = dispatch_workspace_request(
        state,
        "POST",
        "/local/run-tab-scenario",
        body={"tab_match": "digitname.com", "actions": [{"action": "wait", "seconds": 0.1}], "dry_run": True},
        csrf_header=csrf_val,
    )
    assert code == 200
    assert json.loads(body.decode("utf-8"))["status"] == "dry_run"


def test_tab_match_binding_and_twinerd_tabs_cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    snapshot = {
        "tabs": [
            {"index": 1, "browser": "firefox", "url": "https://chatgpt.com/c/123?tab=foo", "domain": "chatgpt.com", "title": "Chat"},
            {"index": 2, "browser": "firefox", "url": "https://digitname.com/public", "domain": "digitname.com", "title": "Digitname Katalog"},
        ]
    }
    hit = find_matching_browser_tab(snapshot, "digitname")
    assert hit["index"] == 2
    assert hit["url"] == "https://digitname.com/public"

    with pytest.raises(ValueError, match="Available hosts: chatgpt.com, digitname.com"):
        find_matching_browser_tab(snapshot, "nonexistent.example")

    import cotutorial.twinerd_executor as te

    monkeypatch.setattr(te, "list_recent_browser_tabs", lambda browser="auto", limit=30: snapshot)
    session = bind_scoped_tab_session(
        tab_match="digitname",
        browser="firefox",
        opener=lambda **kw: {
            "display": ":100",
            "novnc_url": "http://127.0.0.1:6080/vnc.html",
            "launch": {"cdp_port": 9224},
            "session_transfer": {"ok": True, "target_id": "TAB-MATCH"},
        },
        target_lister=lambda _port: [
            {"id": "TAB-MATCH", "type": "page", "url": "https://digitname.com/public", "webSocketDebuggerUrl": "ws://127.0.0.1:9224/devtools/page/TAB-MATCH"}
        ],
    )
    assert session.bound_url == "https://digitname.com/public"

    import cotutorial.secret_relay as sr

    monkeypatch.setattr(sr, "list_recent_browser_tabs", lambda browser="all", limit=10: snapshot)
    rc = cli_main(["twinerd", "tabs", "--browser", "firefox", "--match", "digitname", "--json"])
    assert rc == 0
    out_obj = json.loads(capsys.readouterr().out)
    assert out_obj["count"] == 1
    assert out_obj["tabs"][0]["domain"] == "digitname.com"


def test_domain_bound_lockerless_fill_kvm_type_and_blocker_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _make_session("https://digitname.com/public", "digitname.com")
    leased_val = "leased-" + "input-marker"
    seen_cdp: List[str] = []
    seen_kvm: List[str] = []

    def _fake_leaser(*, name: str, origin: str, field: str) -> str:
        assert name == "digitname-account"
        assert origin.startswith("https://digitname.com")
        assert field == "api_" + "key"
        return leased_val

    res_fill = execute_cdp_tab_action(
        session.ws_url,
        {"action": "fill", "selector": "#tok", "lockerless": {"name": "digitname-account", "origin": "https://digitname.com", "field": "api_" + "key"}},
        bound_host="digitname.com",
        cdp_runner=lambda _ws, act, **kw: seen_cdp.append(str(act.get("value"))) or {"action": "fill", "status": "passed", "result": {"found": True, "value_length": len(act["value"]), "redacted": True}},
        lockerless_leaser=_fake_leaser,
    )
    assert seen_cdp == [leased_val]
    assert res_fill["result"]["source"] == "lockerless"
    assert leased_val not in json.dumps(res_fill)

    res_kvm = execute_kvm_tab_action(
        {"action": "kvm_type", "lockerless": {"name": "digitname-account", "origin": "https://app.digitname.com", "field": "api_" + "key"}},
        session=session,
        kvm_executor=lambda tool, args: (seen_kvm.append(str(args.get("text"))) if tool == "text_insert" else None) or {"isError": False},
        tab_focus_verifier=lambda _ws, _h: "https://digitname.com/public",
        lockerless_leaser=lambda **kw: leased_val,
    )
    assert seen_kvm == [leased_val]
    assert res_kvm["result"]["source"] == "lockerless"
    assert leased_val not in json.dumps(res_kvm)

    # Cross-domain Lockerless origin MUST be blocked BEFORE calling lockerless_leaser
    leaser_called: List[str] = []
    with pytest.raises(TabScopeViolationError):
        execute_cdp_tab_action(
            session.ws_url,
            {"action": "fill", "selector": "#tok", "lockerless": {"name": "other", "origin": "https://evil.example"}},
            bound_host="digitname.com",
            lockerless_leaser=lambda **kw: leaser_called.append(kw["origin"]) or "x",
        )
    assert leaser_called == []

    # Rich CDP actions (select, check, assert_url, assert_text failure excerpt)
    step = TutorialStep(
        id="step-fail",
        title="Verify rich actions & diagnostic failure",
        description="Check assert_text excerpt formatting",
        actor="machine",
        kind="write",
        bang_commands=[
            encode_twinerd_action_command({"action": "select", "selector": "#pub-kind", "value": "company"}),
            encode_twinerd_action_command({"action": "check", "selector": "#pub-has-loc", "checked": True}),
            encode_twinerd_action_command({"action": "assert_url", "contains": "/public"}),
            encode_twinerd_action_command({"action": "assert_text", "contains": "DigitName", "ignore_case": False}),
        ],
    )
    out = execute_twinerd_step(
        step,
        session=session,
        cdp_runner=lambda _ws, act, **kw: (
            {"action": "assert_text", "status": "failed", "result": {"found": True, "matched": False, "title": "digitname.com", "excerpt": "Publiczny katalog firm"}}
            if act["action"] == "assert_text"
            else {"action": act["action"], "status": "passed", "result": {"ok": True}}
        ),
    )
    assert out["status"] == "failed"
    assert "Publiczny katalog firm" in out["message"]

    # analyze_blocker must ignore empty/None root_cause from OQLLM and fall back cleanly
    tut = Tutorial(id="t1", title="Test", summary="S", steps=[step])
    monkeypatch.setattr("cotutorial.oqllm_bridge._chat_completion_json", lambda *a, **k: {"root_cause": None, "next_actor": None})
    diag = analyze_blocker(tut, "step-fail", {"message": out["message"]}, base_url="http://127.0.0.1:9999")
    assert diag["source"] == "deterministic-fallback"
    assert "Publiczny katalog firm" in str(diag["root_cause"])


def test_cli_run_cdp_port_default_zero_for_twinerd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tut_file = tmp_path / "tab-flow-cdp.json"
    tut_file.write_text(
        json.dumps(
            {
                "schema": "cotutorial/v1",
                "id": "cdp-port-check",
                "title": "Check default cdp_port forwarding",
                "steps": [
                    {
                        "id": "step-1",
                        "title": "Observe",
                        "actor": "machine",
                        "kind": "write",
                        "description": "Wait briefly",
                        "bang_commands": [encode_twinerd_action_command({"action": "wait", "seconds": 0.1})],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    seen_kwargs: Dict[str, Any] = {}
    session = _make_session()
    tut_obj = Tutorial.from_dict(json.loads(tut_file.read_text(encoding="utf-8")))

    def _fake_run(target: str, **kwargs: Any):
        seen_kwargs.update(kwargs)
        from cotutorial.models import TutorialRun

        return tut_obj, TutorialRun(
            run_id="run_cdp_test",
            tutorial_id=tut_obj.id,
            plan_hash=tut_obj.plan_hash,
            overall_status="completed",
            step_results={"step-1": {"status": "passed"}},
            waves=[],
        )

    monkeypatch.setattr("cotutorial.cli.run_tutorial", _fake_run)
    rc = cli_main(["run", str(tut_file), "--executor", "twinerd", "--tab-match", "digitname", "--yes"])
    assert rc == 0
    assert seen_kwargs["cdp_port"] == 0
    assert seen_kwargs["tab_match"] == "digitname"


def test_bind_allows_empty_pending_preferred_target_and_blocks_external() -> None:
    session = bind_scoped_tab_session(
        tab_url="https://digitname.com/public",
        opener=lambda **kw: {
            "display": ":98",
            "novnc_url": "http://127.0.0.1:6080/vnc.html",
            "launch": {"cdp_port": 9233},
            "session_transfer": {"ok": True, "target_id": "PENDING-TAB"},
        },
        target_lister=lambda _port: [
            {"id": "PENDING-TAB", "type": "page", "url": "", "webSocketDebuggerUrl": "ws://127.0.0.1:9233/devtools/page/PENDING-TAB"}
        ],
    )
    assert session.target_id == "PENDING-TAB"

    with pytest.raises(TabScopeViolationError):
        bind_scoped_tab_session(
            tab_url="https://digitname.com/public",
            opener=lambda **kw: {
                "display": ":98",
                "novnc_url": "http://127.0.0.1:6080/vnc.html",
                "launch": {"cdp_port": 9233},
                "session_transfer": {"ok": True, "target_id": "BAD-TAB"},
            },
            target_lister=lambda _port: [
                {"id": "BAD-TAB", "type": "page", "url": "https://evil.example/", "webSocketDebuggerUrl": "ws://127.0.0.1:9233/devtools/page/BAD-TAB"}
            ],
        )

    # KVM tool error texts must surface cleanly in step diagnostics
    err_step = TutorialStep(
        id="kvm-err",
        title="KVM error surfaced",
        description="Check MCP error propagation",
        actor="machine",
        kind="write",
        bang_commands=[encode_twinerd_action_command({"action": "kvm_scroll", "x": 10, "y": 20})],
    )
    sess = _make_session("https://digitname.com/public", "digitname.com")
    err_out = execute_twinerd_step(
        err_step,
        session=sess,
        kvm_executor=lambda tool, _args: {"isError": True, "texts": ["Control lock held"]} if tool == "desktop_scroll" else {"isError": False},
        tab_focus_verifier=lambda _ws, _h: "https://digitname.com/public",
    )
    assert err_out["status"] == "failed"
    assert "Control lock held" in err_out["message"]


