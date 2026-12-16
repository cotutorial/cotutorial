"""Reproducible, offline regressions for CLI, NL and the local MCP profile."""
import json
import ssl

import pytest

from cotutorial import ask, cli, contracts, heyasa_publish as release, mcp_server, oqllm_bridge


def rpc(tool, **args):
    return mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": tool, "arguments": args}}, profile="local")


@pytest.mark.parametrize("query", [
    "Sprawdź publikację Heyasa2 na apk.heyasa.com, DNS, certyfikat TLS, stronę i logowanie PersonAuth",
    "Sprawdź wdrożenie Heyasa²", "Check Heyasa2 deployment", "Verify https://apk.heyasa.com/",
])
def test_same_inert_plan(query, monkeypatch, capsys):
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr(oqllm_bridge, "resolve_oqllm_token", lambda: pytest.fail("credential"))
    assert cli.main(["ask", query, "--plan", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    result = rpc("cotutorial_ask", query=query)["result"]
    assert result["structuredContent"] == plan == json.loads(result["content"][0]["text"])
    assert plan["matched_template"] == release.TEMPLATE
    assert plan["decision"]["selected_uri"] == release.URI
    assert plan["decision"]["execution_allowed"] is plan["execution_allowed"] is False
    assert plan["steps"] == ["health", "public-checks", "session"]


@pytest.mark.parametrize("query,state", [
    ("opublikuj nowe heyasa2 pod adresem apk.heyasa.com", "blocked"),
    ("Nie sprawdzaj Heyasa2", "blocked"), ("check and deploy Heyasa2", "blocked"),
    ("Check apk.heyasa.com.attacker.invalid", "clarify"),
    ("sprawdź heyasa2 na app.heyasa.com", "clarify"), ("heyasa2", "clarify"),
])
def test_no_fallthrough(query, state, monkeypatch):
    monkeypatch.setattr(ask, "inspect_release", lambda: pytest.fail("unexpected inspection"))
    result = ask.run_cli(query, plan_only=False)
    assert result["state"] == state and not result["execution_allowed"]
    assert "selected_uri" not in result["decision"]
    assert result["selected_uri"] == "" and result["slots"] == {}


def test_publish_handoff_has_no_authority():
    out = ask.plan("opublikuj nowe heyasa2 pod adresem apk.heyasa.com")
    assert out["handoff"]["host"] == release.HOST
    assert out["handoff"]["preserve"] == "app.heyasa.com"
    assert out["decision"]["reason"] == "deployment_requires_controller"
    assert "handoff" not in ask.plan("Nie publikuj Heyasa2")


def test_other_plans_offline_and_candidate_boundary(monkeypatch):
    monkeypatch.setattr(oqllm_bridge, "resolve_oqllm_token", lambda: pytest.fail("credential"))
    assert not ask.plan("clone browser chrome")["execution_allowed"]
    assert release.release_plan("check heyasa2", [])["decision"]["status"] == "unsupported"


def test_local_tool_boundary():
    response = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 0, "method": "tools/list"}, profile="local")
    tools = response["result"]["tools"]
    assert {t["name"] for t in tools} == {"cotutorial_ask", "cotutorial_heyasa_status"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert rpc("cotutorial_run")["error"]["code"] == -32601
    assert rpc("cotutorial_heyasa_status", url="https://example.org")["error"]["code"] == -32602
    for args in ({"query": ""}, {"query": None}, {"query": "x"*4097}, {"query": "x", "run": True}):
        assert rpc("cotutorial_ask", **args)["error"]["code"] == -32602
    assert mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "cotutorial_heyasa_status"}},
        profile="local") is None


@pytest.mark.parametrize("page,urn,private,ok", [
    (b"Domain Default page", "urn:heyasa:app:heyasa2", 401, False),
    (None, "urn:wrong", 401, False), (None, "urn:heyasa:app:heyasa2", 302, False),
    (None, "urn:heyasa:app:heyasa2", 200, False), (None, "urn:heyasa:app:heyasa2", 401, True),
])
def test_checks_are_independent(monkeypatch, page, urn, private, ok):
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: [True])
    routes = {
        "/": (200, page or b'Zaloguj przez PersonAuth /login.js id="start"'),
        "/api/health": (200, json.dumps({"ok": True, "private": True, "urn": urn}).encode()),
        "/private/book": (private, b"private-contents"),
    }
    monkeypatch.setattr(release, "_fetch", routes.pop)
    out = rpc("cotutorial_heyasa_status")["result"]["structuredContent"]
    assert out["success"] is ok and not routes and out["protocol"] == "mcp"
    assert out["data"]["state"] == ("public_checks_passed" if ok else "activation_pending")
    assert out["data"]["authenticated_session"] == "not_tested"
    assert "private-contents" not in json.dumps(out)


def test_tls_error(monkeypatch):
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: [True])
    def fail(path):
        raise ssl.SSLError("test")
    monkeypatch.setattr(release, "_fetch", fail)
    result = ask.run_cli("Check Heyasa2 deployment", plan_only=False)
    assert result["state"] == "tls_failed"
    assert result["observation"]["data"]["checks"]["health"] == "unknown"


def test_local_menu_references_read_only_endpoints():
    registry = contracts.build_api_registry()
    assert registry["services"][0]["id"] == "cotutorial"
    ops = {ep["id"]: ep for ep in registry["endpoints"]}
    assert len(ops) == len(registry["operations"])
    menu = contracts.build_local_menu()
    assert {i["endpointId"] for i in menu["searchIndex"]} == {"tutorials.ask", "heyasa.status"}
    for item in menu["categories"][0]["groups"][0]["items"]:
        assert ops[item["endpointId"]]["readOnly"]
