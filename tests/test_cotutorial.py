"""Comprehensive tests for cotutorial v0.2.0 (Rust .so ABI, Cython .so, PersonAuth, OQLLM Vision/KVM, Twinerd noVNC, TellMesh, MCP, CLI)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from cotutorial import (
    abi_version,
    cli,
    match_intent,
    redact_secrets,
    sha256_canonical,
    validate_dag,
    verify_native_artifacts,
)
from cotutorial.auth import (
    build_tellmesh_twinerd_connect_url,
    derive_principal,
    poll_device_token,
    start_device_flow,
    verify_grant_receipt,
    verify_twinerd_grant,
)
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import generate_tutorial, plan_kvm_demo_actions
from cotutorial.runner import handle_jsonrpc, run_tutorial
from cotutorial.twinerd_bridge import (
    discover_twinerd_targets,
    render_browser_guide_html,
    run_twinerd_demo,
    run_twinerd_guide,
)


def _make_receipt(uri_pattern: str, effects: list[str], secret: bytes = b"test-secret") -> str:
    payload = {"schema": "tellmesh.grant-receipt/v1", "uri_pattern": uri_pattern, "effects": effects, "expires_at": 4102444800}
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret, b64.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"tmrcpt1.{b64}.{sig}"


class FakeTwinerdMcp:
    def __init__(self, with_image: bool = True) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.with_image = with_image

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        args = dict(arguments or {})
        self.calls.append((name, args))
        if name == "twinerd_health":
            return {"tool": name, "data": {"status": "healthy", "environment": {"kasm_available": True}}}
        if name == "targets_list":
            return {"tool": name, "data": {"target_id": "default", "display": ":101", "novnc_url": "http://127.0.0.1:56791/vnc.html?autoconnect=true", "resolution": "1024x768"}}
        if name == "desktop_observe":
            imgs = [{"data": base64.b64encode(b"PNGDATA").decode("ascii"), "mimeType": "image/png"}] if self.with_image else []
            return {"tool": name, "data": None, "images": imgs}
        if name == "kasm_workspace_create":
            return {"tool": name, "data": {"session_id": "kasm-1", "novnc_url": "http://127.0.0.1:56791/vnc.html"}}
        return {"tool": name, "data": {"ok": True}, "isError": False}


def test_rust_kernel_abi_hash_redact_dag_and_intent() -> None:
    assert abi_version() == 1
    assert sha256_canonical(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

    redacted = redact_secrets(
        "auth oqllm_live_1234567890abcdef and gho_1234567890abcdefghij "
        "-----BEGIN PRIVATE KEY-----\nSECRET\n-----END PRIVATE KEY-----"
    )
    assert "[REDACTED:OQLLM_KEY]" in redacted
    assert "[REDACTED:GITHUB_TOKEN]" in redacted
    assert "[REDACTED:PEM]" in redacted
    assert "SECRET" not in redacted

    waves = validate_dag([
        {"id": "s1", "actor": "machine", "status": "passed", "depends_on": []},
        {"id": "s2", "actor": "human", "status": "pending", "depends_on": ["s1"]},
        {"id": "s3", "actor": "machine", "status": "pending", "depends_on": ["s2"]},
    ])
    assert [w["id"] for w in waves] == ["s1", "s2", "s3"]
    assert waves[1]["next_state"] == "awaiting_human"

    with pytest.raises(ValueError, match="cyclic"):
        validate_dag([
            {"id": "a", "actor": "machine", "status": "pending", "depends_on": ["b"]},
            {"id": "b", "actor": "machine", "status": "pending", "depends_on": ["a"]},
        ])

    idx, score = match_intent(
        "pokaz tutorial w vm novnc przez twinerd i kvm",
        ["github-app-install-lockerless", "twinerd-novnc-ai-guided-demo twinerd novnc kvm vm pokaz browser"],
    )
    assert idx == 1 and score >= 0.3


def test_tellmesh_and_twinerd_grant_verification() -> None:
    tok = _make_receipt("proc://cotutorial/*", ["exec"])
    assert verify_grant_receipt(tok, required_uri="proc://cotutorial/step/1/v1", required_effect="exec", hmac_secret="test-secret")["schema"] == "tellmesh.grant-receipt/v1"

    tw_tok = _make_receipt("proc://device/default/twinerd/*", ["exec"])
    assert verify_twinerd_grant(tw_tok, device_id="default", kvm_uri="kvm://host/input/command/click", hmac_secret="test-secret")["uri_pattern"] == "proc://device/default/twinerd/*"

    assert "group=twinerd" in build_tellmesh_twinerd_connect_url()
    with pytest.raises(ValueError, match="HMAC"):
        verify_grant_receipt(tok, hmac_secret="wrong-secret")


def test_personauth_device_flow_and_audience_binding(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path / "cfg"))
    assert derive_principal("https://personauth.com", "sub1") == "pa:" + hashlib.sha256(b"https://personauth.com\x00sub1").hexdigest()
    with patch("cotutorial.auth._http_form") as mock_form, patch("cotutorial.auth._http_get_json") as mock_get:
        mock_form.side_effect = [
            (200, {"device_code": "dev1", "user_code": "ABCD-EFGH", "verification_uri": "https://personauth.com/device", "interval": 1, "expires_in": 60}),
            (200, {"access_token": "example-access-token", "scope": "openid email"}),
        ]
        mock_get.return_value = (200, {"sub": "pa_u_1", "email": "dev@cotutorial.com", "email_verified": True, "client_id": "cotutorial-cli"})
        flow = start_device_flow()
        assert flow["user_code"] == "ABCD-EFGH"
        info = poll_device_token("dev1", interval=1, expires_in=30)
        assert info["email"] == "dev@cotutorial.com"


def test_hybrid_runner_and_oqllm_vision_kvm_demo(tmp_path: Path, monkeypatch) -> None:
    from cotutorial import twinerd_bridge

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("TWINERD_SESSION_REGISTRY_DIR", str(tmp_path / "twinerd-sessions"))
    monkeypatch.delenv("COTUTORIAL_NOVNC_URL", raising=False)
    monkeypatch.setattr(twinerd_bridge, "_probe_loopback_novnc_ports", lambda **kw: [])
    tut = generate_tutorial("twinerd-novnc-ai-guided-demo", template_id="twinerd-novnc-ai-guided-demo", use_llm=False)

    fake = FakeTwinerdMcp()
    status = discover_twinerd_targets(oqllm_token="", mcp_client=fake)
    assert status["available"] and status["targets"][0]["novnc_url"].startswith("http://127.0.0.1:56791")

    html_out = render_browser_guide_html(tut, current_step_index=0, novnc_url=status["targets"][0]["novnc_url"])
    assert tut.id in html_out and "Twinerd VM noVNC Embedded Browser" in html_out and "56791" in html_out

    guide_res = run_twinerd_guide(tut, mcp_client=fake, use_kasm=True)
    assert guide_res["osd_sent"] and guide_res["browser_launched"] and guide_res["kasm_staged"]
    assert Path(guide_res["guide_html_path"]).is_file()

    # Test OQLLM Vision planning with mocked /v1/vision/analyze & secret redaction
    with patch("cotutorial.oqllm_bridge.analyze_screen_vision") as mock_vis:
        mock_vis.return_value = {
            "actions": [
                {"description": "Open docs in VM", "kvm_uri": "kvm://host/cdp/page/command/navigate", "mcp_tool": "app_launch", "parameters": {"command": "xdg-open https://docs.cotutorial.com"}, "human_only": False}
            ]
        }
        acts = plan_kvm_demo_actions(tut.steps[0], screenshot_b64="UE5H", api_key="example-placeholder-key")
        assert acts[0].kvm_uri == "kvm://host/cdp/page/command/navigate"

    # Human-only step MUST be human_only=True
    human_acts = plan_kvm_demo_actions(tut.steps[-1], use_llm=False)
    assert human_acts[0].human_only is True

    # Preview demo (dry_run=True) never acquires input lock
    prev = run_twinerd_demo(tut, mcp_client=fake, dry_run=True, authorize_input=False, use_llm=False)
    assert prev["status"] == "preview_ready"
    assert not any(c[0] == "control_acquire" for c in fake.calls)

    # Guarded live demo acquires control, executes machine KVM steps, pauses cleanly at human step, and ALWAYS releases lock!
    monkeypatch.setenv("OQLLM_TELLMESH_RECEIPT_SECRET", "test-secret")
    grant = _make_receipt("proc://device/default/twinerd/*", ["exec"])
    live = run_twinerd_demo(tut, mcp_client=fake, connector="twinerd", grant_receipt=grant, authorize_input=True, dry_run=False, use_llm=False)
    assert live["status"] == "awaiting_human"
    assert live["paused_at_step"] == "step-4-human-preempt-complete"
    called_tools = [c[0] for c in fake.calls]
    assert "control_acquire" in called_tools and "control_release" in called_tools


def test_discover_twinerd_targets_isolation_ignores_host_registry(tmp_path: Path, monkeypatch) -> None:
    import socket
    from cotutorial import twinerd_bridge

    host_xdg = tmp_path / "host-xdg"
    empty_isolated = tmp_path / "isolated-empty"
    host_reg_dir = host_xdg / "twinerd-sessions"
    host_reg_dir.mkdir(parents=True)
    empty_isolated.mkdir(parents=True)

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(host_xdg))
    monkeypatch.setenv("TWINERD_SESSION_REGISTRY_DIR", str(empty_isolated))
    monkeypatch.delenv("COTUTORIAL_NOVNC_URL", raising=False)
    monkeypatch.setattr(twinerd_bridge, "_probe_loopback_novnc_ports", lambda **kw: [])

    baseline = discover_twinerd_targets(oqllm_token="", mcp_client=FakeTwinerdMcp())

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    try:
        port = sock.getsockname()[1]
        (host_reg_dir / "targets.json").write_text(
            json.dumps(
                {
                    "targets": {
                        "host-live": {
                            "target_id": "host-live",
                            "display": ":99",
                            "ws_port": port,
                            "novnc_url": f"http://127.0.0.1:{port}/vnc.html",
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        with_host_entry = discover_twinerd_targets(oqllm_token="", mcp_client=FakeTwinerdMcp())
    finally:
        sock.close()

    assert with_host_entry["targets"] == baseline["targets"]
    assert baseline["targets"][0]["novnc_url"].startswith("http://127.0.0.1:56791")


def test_mcp_tools_and_cli_twinerd_commands(capsys) -> None:
    tools_resp = handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {"cotutorial_twinerd_status", "cotutorial_twinerd_guide", "cotutorial_twinerd_demo", "cotutorial_generate"} <= tool_names

    assert cli.main(["--version"]) == 0
    assert "sorust:" in capsys.readouterr().out

    assert cli.main(["catalog", "--format", "poa"]) == 0
    poa = json.loads(capsys.readouterr().out)
    assert any(op["uri"] == "proc://cotutorial/twinerd/demo/v1" for op in poa["operations"])

    assert isinstance(verify_native_artifacts(), dict)
