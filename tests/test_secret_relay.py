"""Tests for Lockerless secret relay, browser clone plan, VM clipboard seal, and TellMesh OQLLM->Codex sharing."""

from __future__ import annotations

import io
import json
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from cotutorial import cli
from cotutorial.runner import handle_jsonrpc
from cotutorial.secret_relay import (
    _decompress_mozlz4,
    build_browser_clone_plan,
    build_seal_clipboard_plan,
    build_service_share_plan,
    create_ephemeral_secret_relay,
    detect_host_browsers,
    execute_seal_clipboard,
    extract_open_browser_tabs,
    vm_inject_secret_from_share,
)
from cotutorial.workspace_server import WorkspaceAppState, assert_loopback_host, dispatch_workspace_request


def _encode_mozlz4_literal(payload: bytes) -> bytes:
    n = len(payload)
    tok = ((min(n, 15)) << 4)
    hdr = bytearray([tok])
    rem = n - 15
    while rem >= 0 and n >= 15:
        hdr.append(min(rem, 255))
        if rem < 255:
            break
        rem -= 255
    return b"mozLz40\x00" + struct.pack("<I", n) + bytes(hdr) + payload


def test_detect_host_browsers_and_clone_plan(tmp_path: Path) -> None:
    chrome_dir = tmp_path / ".config" / "google-chrome" / "Default"
    (chrome_dir / "Sessions").mkdir(parents=True)
    (chrome_dir / "Cookies").write_text("sqlite", encoding="utf-8")
    (chrome_dir / "Login Data").write_text("sqlite", encoding="utf-8")

    detected = detect_host_browsers(home=tmp_path)
    assert detected and detected[0]["browser"] == "chrome"
    assert detected[0]["has_open_tabs"] is True
    assert detected[0]["chrome_v11_keyring_warning"] is True

    plan = build_browser_clone_plan(browser="auto", vm_name="test-vm", domains=["openrouter.ai"], home=tmp_path)
    assert plan["schema"] == "cotutorial.browser-clone-plan/v1"
    assert plan["selected_browser"] == "chrome"
    cmds = " ".join(s["command"] for s in plan["steps"])
    assert "lockerless import --from chrome --only openrouter.ai" in cmds
    assert "twinerd-browser-vault snapshot chrome --account test-vm" in cmds
    assert "v11" in " ".join(plan["warnings"])


def test_ephemeral_secret_relay_never_leaks_secret(monkeypatch, capsys) -> None:
    otp_secret = "987654-VERY-SECRET-OTP"
    res = create_ephemeral_secret_relay(
        otp_secret, kind="otp", origin="https://openrouter.ai", ttl=90, target_vm="demo-vm", dry_run=True,
    )
    assert res["status"] == "dry_run"
    assert res["secret_plane"] == "lockerless"
    assert res["views"] == 1
    assert res["ttl"] == 90
    dumped = json.dumps(res)
    assert otp_secret not in dumped
    assert f"<redacted_len_{len(otp_secret)}>" in dumped

    monkeypatch.setattr("sys.stdin", io.StringIO(otp_secret + "\n"))
    rc = cli.main(
        ["twinerd", "secret-relay", "--vm", "demo-vm", "--origin", "https://openrouter.ai", "--from-stdin", "--dry-run", "--json"]
    )
    assert rc == 0
    cli_out = capsys.readouterr().out
    assert otp_secret not in cli_out
    assert "lockerless" in cli_out


def test_seal_clipboard_and_share_service_plans(capsys) -> None:
    seal = build_seal_clipboard_plan(vault_name="openrouter", origin="https://openrouter.ai", vm_name="demo-vm")
    assert seal["secret_plane"] == "lockerless"
    assert "--value-stdin" in seal["seal_command"]
    assert "xclip -i -selection clipboard" in seal["seal_command"]

    share = build_service_share_plan(service="oqllm", target_agent="codex", secret_name="openrouter", vm_name="demo-vm")
    assert share["secret_plane"]["provider"] == "lockerless"
    assert share["infrastructure_plane"]["provider"] == "tellmesh"
    assert "oqllm setup codex" in share["agent_binding"]["commands"]
    assert "group=oqllm" in share["infrastructure_plane"]["oqllm_connect_url"]

    assert cli.main(["twinerd", "clone-browser", "--vm", "demo-vm", "--domains", "github.com", "--json"]) == 0
    assert "github.com" in capsys.readouterr().out
    assert cli.main(["twinerd", "seal-clipboard", "--name", "openrouter", "--origin", "https://openrouter.ai", "--json"]) == 0
    assert "openrouter" in capsys.readouterr().out
    assert cli.main(["twinerd", "share-service", "--service", "oqllm", "--target", "codex", "--json"]) == 0
    assert "tellmesh" in capsys.readouterr().out

    mcp_list = handle_jsonrpc({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
    names = {t["name"] for t in mcp_list["result"]["tools"]}
    assert {"cotutorial_twinerd_clone_plan", "cotutorial_twinerd_share_plan"} <= names


def test_mozlz4_firefox_and_chrome_tab_extraction_sanitizes_secrets(tmp_path: Path) -> None:
    ff_dir = tmp_path / ".mozilla" / "firefox" / "abc.default-release" / "sessionstore-backups"
    ff_dir.mkdir(parents=True)
    session_json = json.dumps(
        {
            "windows": [
                {
                    "tabs": [
                        {"index": 1, "entries": [{"url": "https://openrouter.ai/keys?token=SECRET123&tab=api"}]},
                        {"index": 1, "entries": [{"url": "https://github.com/organizations/heyasa/settings/installations"}]},
                    ]
                }
            ]
        }
    ).encode("utf-8")
    compressed = _encode_mozlz4_literal(session_json)
    assert _decompress_mozlz4(compressed) == session_json
    (ff_dir / "recovery.jsonlz4").write_bytes(compressed)

    ff_tabs = extract_open_browser_tabs("firefox", home=tmp_path)
    assert ff_tabs == [
        "https://openrouter.ai/keys?tab=api",
        "https://github.com/organizations/heyasa/settings/installations",
    ]
    assert "SECRET123" not in json.dumps(ff_tabs)

    ch_sess = tmp_path / ".config" / "google-chrome" / "Default" / "Sessions"
    ch_sess.mkdir(parents=True)
    (ch_sess / "Session_123").write_bytes(b"SNSS\x00https://console.anthropic.com/settings/keys?code=LEAK\x00")
    ch_tabs = extract_open_browser_tabs("chrome", home=tmp_path)
    assert ch_tabs == ["https://console.anthropic.com/settings/keys"]
    assert "LEAK" not in json.dumps(ch_tabs)


def test_vm_inject_and_seal_clipboard_and_workspace_server(monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("tok_dummy_123\n"))
    assert cli.main(["twinerd", "vm-inject", "--from-stdin", "--expected-origin", "https://openrouter.ai", "--dry-run", "--json"]) == 0
    dry_out = capsys.readouterr().out
    assert "tok_dummy_123" not in dry_out
    assert '"status": "dry_run"' in dry_out

    class FakeResp:
        def __init__(self, body: bytes) -> None:
            self._b = body
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False
        def read(self) -> bytes:
            return self._b

    with patch("urllib.request.urlopen", return_value=FakeResp(json.dumps({"value": "654321"}).encode("utf-8"))):
        with patch("cotutorial.secret_relay._cdp_insert_text", side_effect=PermissionError("origin_mismatch")):
            with pytest.raises(PermissionError, match="origin_mismatch"):
                vm_inject_secret_from_share("tok1", expected_origin="https://openrouter.ai", inject_mode="cdp_then_clipboard")

    with patch("urllib.request.urlopen", return_value=FakeResp(json.dumps({"value": "654321"}).encode("utf-8"))):
        with patch("cotutorial.secret_relay._cdp_insert_text", side_effect=RuntimeError("no cdp")), \
             patch("shutil.which", return_value="/usr/bin/xclip"), \
             patch("subprocess.run") as m_run, \
             patch("subprocess.Popen") as m_popen:
            res = vm_inject_secret_from_share("tok2", inject_mode="cdp_then_clipboard")
            assert res["injected"] is True and res["method"] == "clipboard"
            assert "654321" not in json.dumps(res)
            assert m_run.called and m_popen.called

    calls: list[list[str]] = []
    def fake_run(cmd, **_kw):
        calls.append(cmd)
        if "-o" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="sk-or-secret-key", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("shutil.which", side_effect=lambda x: f"/usr/bin/{x}"), patch("subprocess.run", side_effect=fake_run):
        seal_res = execute_seal_clipboard("openrouter", "https://openrouter.ai")
        assert seal_res["ok"] is True and seal_res["clipboard_wiped"] is True
        assert "sk-or-secret-key" not in json.dumps(seal_res)
        assert any("put" in c and "--value-stdin" in c for c in calls)
        assert calls[-1][1:] == ["-i", "-selection", "clipboard"]

    with pytest.raises(ValueError, match="loopback"):
        assert_loopback_host("0.0.0.0")

    state = WorkspaceAppState(vm_name="test-vm", csrf_token="csrf123")
    st_code, _, html_bytes = dispatch_workspace_request(state, "GET", "/")
    assert st_code == 200 and b"csrf123" in html_bytes

    st_forbidden, _, _ = dispatch_workspace_request(state, "POST", "/local/chat", {"message": "hi"}, csrf_header="wrong")
    assert st_forbidden == 403

    st_bad, _, bad_raw = dispatch_workspace_request(state, "POST", "/local/chat", {"password": "leak"}, csrf_header="csrf123")
    assert st_bad == 400 and b"secret_plane_violation" in bad_raw

    st_chat, _, chat_raw = dispatch_workspace_request(state, "POST", "/local/chat", {"message": "potrzebny kod 2FA z telefonu"}, csrf_header="csrf123")
    assert st_chat == 200 and json.loads(chat_raw)["requires_security_input"] is True

    st_rel, _, rel_raw = dispatch_workspace_request(state, "POST", "/local/secret-relay", {"secret_value": "998877", "dry_run": True}, csrf_header="csrf123")
    assert st_rel == 200 and b"998877" not in rel_raw

    assert cli.main(["twinerd", "workspace", "--port", "0", "--check", "--json"]) == 0
    ws_out = json.loads(capsys.readouterr().out)
    assert ws_out["url"].startswith("http://127.0.0.1:")


def test_auto_browser_ranking_loopback_discovery_and_plan_url(tmp_path: Path) -> None:
    from cotutorial.runner import plan_tutorial
    from cotutorial.twinerd_bridge import _probe_loopback_novnc_ports

    # Create empty Firefox + Chrome with live tabs/logins; auto must prefer Chrome!
    (tmp_path / ".mozilla" / "firefox").mkdir(parents=True)
    ch = tmp_path / ".config" / "google-chrome" / "Default"
    (ch / "Sessions").mkdir(parents=True)
    (ch / "Cookies").write_text("sqlite", encoding="utf-8")
    (ch / "Login Data").write_text("sqlite", encoding="utf-8")
    plan = build_browser_clone_plan(browser="auto", vm_name="dev-onboarding", home=tmp_path)
    assert plan["selected_browser"] == "chrome"

    class _OkResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False

    with patch("urllib.request.urlopen", return_value=_OkResp()):
        found = _probe_loopback_novnc_ports((56791,))
        assert len(found) == 1 and found[0].novnc_url.startswith("http://127.0.0.1:56791")

    tut, waves = plan_tutorial("https://user.cotutorial.com/?tab=plan&template=vm-browser-clone-api-key-to-codex#plan")
    assert tut.id == "vm-browser-clone-api-key-to-codex" and len(waves) == 5

