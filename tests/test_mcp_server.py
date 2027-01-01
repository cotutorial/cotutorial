"""Tests for the fail-closed JSON-RPC 2.0 Co-Tutorial MCP stdio server (PLF-009)."""

from __future__ import annotations

import io
import json

from cotutorial import mcp_server


def test_initialize_ping_and_notification():
    init = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["protocolVersion"] == mcp_server.MCP_PROTOCOL_VERSION
    assert init["result"]["serverInfo"]["name"] == "cotutorial"

    assert mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}


def test_tools_list_exposes_expected_tools():
    resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert resp is not None
    names = {tool["name"] for tool in resp["result"]["tools"]}
    assert {"registry_search", "task_plan", "surfaces_discover", "ecosystem_status", "markdown_plan"} <= names


def test_tools_call_markdown_plan(tmp_path):
    doc = tmp_path / "cotutorial.md"
    doc.write_text(
        "# Single-file runbook\n\n```json\n"
        + json.dumps({
            "schema": "cotutorial.tutorial/v1",
            "id": "single-file-demo",
            "title": "Demo",
            "steps": [{"id": "s1", "title": "Probe", "actor": "machine", "kind": "read"}],
        })
        + "\n```\n",
        encoding="utf-8",
    )
    resp = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "markdown_plan", "arguments": {"path": str(doc)}}}
    )
    assert resp is not None
    assert resp["result"]["isError"] is False
    sc = resp["result"]["structuredContent"]
    assert sc["ok"] is True
    assert sc["execution_authorized"] is False
    assert sc["tutorial"]["id"] == "single-file-demo"
    assert sc["waves"] == [{"wave": 0, "id": "s1", "actor": "machine", "next_state": "ready_machine"}]

    bad = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 21, "method": "tools/call", "params": {"name": "markdown_plan", "arguments": {"path": str(tmp_path / "README.md")}}}
    )
    assert bad is not None and bad["error"]["code"] == -32602


def test_tools_call_registry_search_and_task_plan():
    all_procs = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "registry_search", "arguments": {}}}
    )
    assert all_procs is not None
    assert all_procs["result"]["isError"] is False
    assert all_procs["result"]["structuredContent"]["count"] >= 14

    filtered = mcp_server.handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "registry_search", "arguments": {"query": "surfaces/discover"}},
        }
    )
    assert filtered is not None
    assert filtered["result"]["structuredContent"]["count"] == 1

    normal_plan = mcp_server.handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "task_plan",
                "arguments": {"description": "Check API endpoint status"},
            },
        }
    )
    assert normal_plan is not None
    assert normal_plan["result"]["structuredContent"]["human_gate_required"] is False

    captcha_plan = mcp_server.handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "task_plan",
                "arguments": {"description": "Solve login challenge", "has_captcha": True},
            },
        }
    )
    assert captcha_plan is not None
    assert captcha_plan["result"]["structuredContent"]["human_gate_required"] is True


def test_tools_call_surfaces_and_ecosystem_status(monkeypatch):
    monkeypatch.setattr(mcp_server, "discover_surfaces", lambda env="all", target="default": {"ok": True, "env": env, "target": target, "backends": []})
    monkeypatch.setattr(mcp_server, "discover_ecosystem_status", lambda: {"schema": "cotutorial.ecosystem-status/v1", "ok": True})

    surf = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "surfaces_discover", "arguments": {"env": "headless-ci"}}}
    )
    assert surf is not None and surf["result"]["structuredContent"]["env"] == "headless-ci"

    eco = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "ecosystem_status", "arguments": {}}}
    )
    assert eco is not None and eco["result"]["structuredContent"]["schema"] == "cotutorial.ecosystem-status/v1"


def test_full_profile_exposes_markdown_plan(tmp_path):
    listed = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 30, "method": "tools/list"},
        profile="full",
    )
    assert listed is not None
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert "markdown_plan" in names

    doc = tmp_path / "cotutorial.md"
    doc.write_text(
        "# Single-file runbook\n\n```json\n"
        + json.dumps({
            "schema": "cotutorial.tutorial/v1",
            "id": "full-profile-demo",
            "title": "Demo",
            "steps": [{"id": "s1", "title": "Probe", "actor": "machine", "kind": "read"}],
        })
        + "\n```\n",
        encoding="utf-8",
    )
    called = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 31, "method": "tools/call", "params": {"name": "markdown_plan", "arguments": {"path": str(doc)}}},
        profile="full",
    )
    assert called is not None
    assert called["result"]["isError"] is False
    sc = called["result"]["structuredContent"]
    assert sc["ok"] is True
    assert sc["execution_authorized"] is False
    assert sc["tutorial"]["id"] == "full-profile-demo"

    bad = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 32, "method": "tools/call", "params": {"name": "markdown_plan", "arguments": {"path": str(tmp_path / "README.md")}}},
        profile="full",
    )
    assert bad is not None and bad["error"]["code"] == -32602



def test_fail_closed_errors_and_stdio_loop():
    unknown = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "nonexistent_tool", "arguments": {}}}
    )
    assert unknown is not None and unknown["error"]["code"] == -32601

    missing_desc = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "task_plan", "arguments": {}}}
    )
    assert missing_desc is not None and missing_desc["error"]["code"] == -32602

    stdin = io.StringIO("{not valid json\n" + json.dumps({"jsonrpc": "2.0", "id": 12, "method": "ping"}) + "\n")
    stdout = io.StringIO()
    assert mcp_server.serve_mcp_stdio(stdin=stdin, stdout=stdout) == 0
    lines = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["id"] == 12 and lines[1]["result"] == {}
