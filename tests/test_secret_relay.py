"""Tests for Lockerless secret relay, browser clone plan, VM clipboard seal, and TellMesh OQLLM->Codex sharing."""

from __future__ import annotations

import io
import json
from pathlib import Path

from cotutorial import cli
from cotutorial.runner import handle_jsonrpc
from cotutorial.secret_relay import (
    build_browser_clone_plan,
    build_seal_clipboard_plan,
    build_service_share_plan,
    create_ephemeral_secret_relay,
    detect_host_browsers,
)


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
