"""Tests for unified multi-environment TUI, GUI, and VUI surface executor (ticket-135)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import pytest

from cotutorial import cli, runner
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.run_receipt import verify_run_receipt
from cotutorial.surface_executor import (
    _wrap_env_argv,
    decode_surface_action,
    discover_surfaces,
    encode_surface_action,
    redact_surface_action,
)


class _MockMcpClient:
    def __init__(self) -> None:
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append((name, dict(arguments)))
        if name == "targets_list":
            return {"data": [{"id": "default"}]}
        if name == "voice_command_dispatch":
            return {"ok": True, "dispatched": True, "utterance": arguments.get("utterance")}
        if name == "digital_twin_voice_test_run":
            return {"ok": True, "username": arguments.get("username"), "passed": True}
        return {"ok": True, "tool": name, "args": dict(arguments)}


def _mixed_tutorial() -> Tutorial:
    tui_cmd = encode_surface_action(
        "tui",
        {
            "action": "pty_run",
            "argv": [sys.executable, "-c", "val = input('PROMPT> '); print('ECHO:' + val)"],
            "inputs": ["hello-pty"],
            "expect_text": "ECHO:hello-pty",
        },
    )
    gui_cmd = encode_surface_action(
        "gui",
        {"action": "desktop_observe", "target_id": "default", "expect_text": "desktop_observe"},
    )
    vui_cmd = encode_surface_action(
        "vui",
        {"action": "assert_voice_dsl", "utterance": "pokaż stan", "expect_dsl": "view @f"},
    )
    return Tutorial(
        id="surface-mixed-demo",
        title="Mixed TUI/GUI/VUI demo",
        summary="Verify all three UI surfaces inside Co-Tutorial",
        steps=[
            TutorialStep(
                id="step-tui",
                title="Run TUI PTY step",
                actor="machine",
                kind="write",
                description="Execute interactive PTY program",
                bang_commands=[tui_cmd],
            ),
            TutorialStep(
                id="step-gui",
                title="Observe GUI step",
                actor="machine",
                kind="write",
                description="Observe GUI desktop state",
                depends_on=["step-tui"],
                bang_commands=[gui_cmd],
            ),
            TutorialStep(
                id="step-vui",
                title="Check VUI DSL step",
                actor="machine",
                kind="write",
                description="Translate VUI voice utterance into DSL",
                depends_on=["step-gui"],
                bang_commands=[vui_cmd],
            ),
        ],
    )


def test_encode_decode_and_redact_roundtrip() -> None:
    cmd = encode_surface_action("vui", {"action": "voice_dispatch", "text": "my-secret", "utterance": "open portal"})
    surf, payload = decode_surface_action(cmd) or ("", {})
    assert surf == "vui"
    assert payload["action"] == "voice_dispatch"
    assert payload["utterance"] == "open portal"

    redacted = redact_surface_action(cmd)
    assert "my-secret" not in redacted
    assert "[REDACTED]" in redacted

    compat = decode_surface_action('twinerd-action {"action":"desktop_observe"}')
    assert compat == ("gui", {"action": "desktop_observe"})


def test_discover_surfaces_reports_observation_only_authority() -> None:
    info = discover_surfaces()
    assert info["schema"] == "cotutorial.surface-capabilities/v1"
    assert info["authority"] == "observation_only_no_execution_grant"
    assert info["grants_execution_authority"] is False
    assert info["surfaces"]["tui"]["available"] is True
    assert "pty" in info["surfaces"]["tui"]["backends"]


def test_wrap_env_argv_validates_docker_and_ssh_fail_closed() -> None:
    assert _wrap_env_argv(["tmux", "capture-pane", "-p"], "local", None) == ["tmux", "capture-pane", "-p"]
    assert _wrap_env_argv(["tmux", "capture-pane", "-p"], "docker", "c1_web") == [
        "docker", "exec", "-i", "c1_web", "tmux", "capture-pane", "-p",
    ]
    assert _wrap_env_argv(["pytest", "-q"], "ssh", "ops@host-1.local") == [
        "ssh", "-o", "BatchMode=yes", "--", "ops@host-1.local", "pytest -q",
    ]
    with pytest.raises(ValueError):
        _wrap_env_argv(["ls"], "docker", "")
    with pytest.raises(ValueError):
        _wrap_env_argv(["ls"], "docker", "bad;rm -rf /")
    with pytest.raises(ValueError):
        _wrap_env_argv(["ls"], "ssh", "-oProxyCommand=bad")


def test_surface_filter_blocks_cross_surface_action_fail_closed(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = _mixed_tutorial()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    # Requires --yes first
    _, paused = runner.run_tutorial("surface-mixed-demo", executor="surface", surface="tui", yes=False)
    assert paused.overall_status != "completed"
    assert paused.step_results["step-tui"]["status"] == "awaiting_human"
    assert "--yes" in paused.step_results["step-tui"]["message"]

    # Enforcing --surface tui allows step-tui (real PTY!), then fails closed on step-gui
    _, run = runner.run_tutorial(
        "surface-mixed-demo",
        executor="surface",
        surface="tui",
        yes=True,
        surface_mcp_client=_MockMcpClient(),
    )
    assert run.step_results["step-tui"]["status"] == "passed"
    assert "ECHO:hello-pty" in run.step_results["step-tui"]["actions"][0]["screen_text"]
    assert run.step_results["step-gui"]["status"] == "failed"
    assert "Surface mismatch" in run.step_results["step-gui"]["message"]


def test_mixed_tui_gui_vui_run_and_receipt_verification(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = _mixed_tutorial()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    mock_mcp = _MockMcpClient()

    def _fake_runner(argv: Sequence[str], timeout: float) -> Tuple[int, str, str]:
        assert argv[:2] == ["willmux", "dsl"]
        return 0, 'view @f ?"stan"\n', ""

    receipt_path = tmp_path / "surface-receipt.json"
    _, run = runner.run_tutorial(
        "surface-mixed-demo",
        executor="surface",
        surface="auto",
        env="local",
        yes=True,
        receipt_out=str(receipt_path),
        surface_mcp_client=mock_mcp,
        surface_runner=_fake_runner,
    )
    assert run.overall_status == "completed"
    assert run.step_results["step-tui"]["actions"][0]["backend"] == "pty"
    assert run.step_results["step-gui"]["actions"][0]["backend"] == "twinerd_mcp"
    assert run.step_results["step-vui"]["actions"][0]["backend"] == "willmux_dsl"
    assert mock_mcp.calls == [("targets_list", {}), ("desktop_observe", {"target_id": "default"})]

    verified = verify_run_receipt(str(receipt_path))
    assert verified["ok"] is True
    assert verified["digestMatches"] is True


def test_gui_willmux_and_vui_twinerd_environments(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = Tutorial(
        id="cross-env",
        title="Cross env",
        summary="Test Kasm GUI + Twinerd VUI",
        steps=[
            TutorialStep(
                id="kasm-gui",
                title="Kasm workspace",
                actor="machine",
                kind="write",
                description="Create Kasm workspace",
                actions=[{"cmd": encode_surface_action("gui", {"action": "kasm_workspace_create", "name": "demo"})}],
            ),
            TutorialStep(
                id="twinerd-vui",
                title="Twinerd voice dispatch",
                actor="machine",
                kind="write",
                description="Dispatch voice command",
                depends_on=["kasm-gui"],
                actions=[{"cmd": encode_surface_action("vui", {"action": "voice_dispatch", "utterance": "otwórz terminal"})}],
            ),
        ],
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    mock_mcp = _MockMcpClient()
    _, run = runner.run_tutorial(
        "cross-env",
        executor="surface",
        env="twinerd",
        env_target="default",
        yes=True,
        surface_mcp_client=mock_mcp,
    )
    assert run.overall_status == "completed"
    assert [name for name, _ in mock_mcp.calls] == ["kasm_workspace_create", "targets_list", "voice_command_dispatch"]
    assert mock_mcp.calls[2][1]["target_id"] == "default"


def test_cli_surfaces_command_outputs_json(capsys) -> None:
    rc = cli.main(["surfaces", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "cotutorial.surface-capabilities/v1" in out


def test_per_action_env_and_env_target_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = Tutorial(
        id="per-action-env-target",
        title="Per-action env target override",
        summary="Verify env and env_target override per action",
        steps=[
            TutorialStep(
                id="docker-tmux",
                title="Capture docker tmux pane",
                actor="machine",
                kind="write",
                description="Run tmux capture inside named container",
                actions=[
                    {
                        "cmd": encode_surface_action(
                            "tui",
                            {
                                "action": "tmux_capture",
                                "env": "docker",
                                "env_target": "c1_web",
                                "expect_text": "pane-ok",
                            },
                        )
                    }
                ],
            )
        ],
    )
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)
    seen_argvs: List[List[str]] = []

    def _fake_runner(argv: Sequence[str], timeout: float) -> Tuple[int, str, str]:
        seen_argvs.append(list(argv))
        return 0, "pane-ok\n", ""

    _, run = runner.run_tutorial(
        "per-action-env-target",
        executor="surface",
        env="local",
        yes=True,
        surface_runner=_fake_runner,
    )
    assert run.overall_status == "completed"
    assert seen_argvs == [["docker", "exec", "-i", "c1_web", "tmux", "capture-pane", "-p"]]


def test_mcp_contract_exposes_and_dispatches_surface_tools(monkeypatch, tmp_path: Path) -> None:
    import json
    from cotutorial.oqllm_bridge import get_template

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))

    listed = runner.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert listed is not None
    tool_names = {t["name"] for t in listed["result"]["tools"]}
    assert {"cotutorial_surfaces", "cotutorial_surface_run"} <= tool_names

    disc = runner.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "cotutorial_surfaces", "arguments": {"env": "all"}}}
    )
    assert disc is not None
    disc_res = disc["result"]
    assert disc_res["_meta"]["uri"] == "proc://cotutorial/surfaces/discover/v1"
    disc_payload = json.loads(disc_res["content"][0]["text"])
    assert disc_payload["schema"] == "cotutorial.surface-capabilities/v1"
    assert disc_payload["grants_execution_authority"] is False

    tut = _mixed_tutorial()
    monkeypatch.setattr(runner, "_resolve_tutorial", lambda *a, **k: tut)

    # Without yes=True, cotutorial_surface_run fails closed on mutating steps
    paused_resp = runner.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "cotutorial_surface_run", "arguments": {"target": "surface-mixed-demo", "yes": False}},
        }
    )
    assert paused_resp is not None
    paused_payload = json.loads(paused_resp["result"]["content"][0]["text"])
    assert paused_payload["run"]["step_results"]["step-tui"]["status"] == "awaiting_human"

    tpl = get_template("multi-surface-tui-gui-vui")
    assert tpl is not None
    assert [s["id"] for s in tpl["steps"]] == ["step-tui", "step-gui", "step-vui"]


def test_uribus_dispatch_and_contracts_support_tui_gui_vui_uris() -> None:
    import re
    from cotutorial.contracts import build_gbnf_grammar, build_tutorial_json_schema
    from cotutorial.uribus_runtime import dispatch_uri_action

    schema_obj = build_tutorial_json_schema()
    uri_re = schema_obj["properties"]["steps"]["items"]["properties"]["actions"]["items"]["properties"]["uri"]["pattern"]
    for sample_uri in ("tui://local/pty_run", "gui://twinerd/windows_list", "vui://local/assert_voice_dsl"):
        assert re.match(uri_re, sample_uri) is not None

    gbnf = build_gbnf_grammar()
    assert '"tui://"' in gbnf and '"gui://"' in gbnf and '"vui://"' in gbnf

    disc = dispatch_uri_action({"uri": "proc://cotutorial/surfaces/discover/v1"})
    assert disc["status"] == "passed"
    assert disc["result"]["schema"] == "cotutorial.surface-capabilities/v1"
    assert disc["result"]["grants_execution_authority"] is False

    planned_tui = dispatch_uri_action(
        {"uri": "tui://local/pty_run", "payload": {"argv": [sys.executable, "-c", "print('OK')"]}},
        yes=False,
    )
    assert planned_tui["status"] == "planned"
    assert planned_tui["result"] == {"surface": "tui", "env": "local", "action": "pty_run"}

    planned_gui = dispatch_uri_action({"uri": "gui://twinerd/windows_list"}, yes=False)
    assert planned_gui["status"] == "planned"
    planned_vui = dispatch_uri_action({"uri": "vui://local/assert_voice_dsl"}, yes=False)
    assert planned_vui["status"] == "planned"

    live_tui = dispatch_uri_action(
        {
            "uri": "tui://local/pty_run",
            "payload": {
                "argv": [sys.executable, "-c", "val = input('PROMPT> '); print('URI:' + val)"],
                "inputs": ["uribus-pty"],
                "expect_text": "URI:uribus-pty",
            },
        },
        yes=True,
    )
    assert live_tui["status"] == "passed"
    assert "URI:uribus-pty" in live_tui["result"]["actions"][0]["screen_text"]
