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
    assert plan["next_tool"] == {"name": "cotutorial_heyasa_status", "arguments": {}}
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
    assert "next_tool" not in result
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
    assert {t["name"] for t in tools} == {"cotutorial_ask", "cotutorial_heyasa_status", "cotutorial_heyasa_preflight"}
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
    monkeypatch.setattr(release, "_fetch", lambda path: (*routes.pop(path), {}))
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
    assert {i["endpointId"] for i in menu["searchIndex"]} == {"tutorials.ask", "heyasa.status", "heyasa.preflight"}
    for item in menu["categories"][0]["groups"][0]["items"]:
        assert ops[item["endpointId"]]["readOnly"]


@pytest.fixture
def package(tmp_path, monkeypatch):
    import hashlib
    import io
    import tarfile

    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: pytest.fail("unexpected DNS"))
    archive = tmp_path / "package.tar.gz"
    inventory = tmp_path / "registry.json"
    inventory.write_text(json.dumps({"schema": "subactor.deployment-bindings/v1", "bindings": []}))

    def make(mode="normal"):
        files = ["host.py", "heyasa-apk.service", "heyasa-apk.socket", "proxy.conf", "login.html"]
        manifest = "".join(hashlib.sha256(f.encode()).hexdigest() + "  " + f + "\n" for f in files).encode()
        with tarfile.open(archive, "w:gz") as tar:
            paths = ["SHA256SUMS", *files]
            if mode in ("extra", "link", "../outside"):
                paths.append(mode)
            if mode == "duplicate":
                paths.append("host.py")
            for name in paths:
                info = tarfile.TarInfo("private/" + name)
                if name == "link":
                    info.type, info.linkname = tarfile.SYMTYPE, "/outside"
                    tar.addfile(info)
                    continue
                raw = manifest if name == "SHA256SUMS" else name.encode()
                if mode == "file" and name == "host.py":
                    raw = b"changed"
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
        profile = {"target": release.HOST, "artifact": str(archive), "registry": str(inventory),
                   "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                   "manifestSha": hashlib.sha256(manifest).hexdigest()}
        if mode in ("manifestSha", "sha256"):
            profile[mode] = "0"*64
        (tmp_path / "heyasa2-release.json").write_text(json.dumps(profile))
        return inventory
    return make


@pytest.mark.parametrize("query", ["Sprawdź pakiet Heyasa²", "Verify Heyasa2 package"])
def test_verify_offline_scope(package, query, capsys):
    package().unlink()
    plan = rpc("cotutorial_ask", query=query)["result"]["structuredContent"]
    assert plan["selected_uri"] == release.PREFLIGHT and plan["slots"]["scope"] == "package"
    follow = plan["next_tool"]
    assert follow == {"name": "cotutorial_heyasa_preflight", "arguments": {"scope": "package"}}
    assert rpc(follow["name"], **follow["arguments"])["result"]["structuredContent"]["success"]
    assert cli.main(["ask", query, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)["observation"]["data"]
    assert data["files_verified"] == 5 and data["state"] == "package_verified"
    assert data["checks"] == {"package": "passed"} and not data["execution_allowed"]


@pytest.mark.parametrize("mode", ["manifestSha", "sha256", "duplicate", "file", "link", "../outside", "extra"])
def test_invalid_package_never_passes(package, mode, tmp_path):
    package(mode)
    result = rpc("cotutorial_heyasa_preflight", scope="package")["result"]["structuredContent"]
    assert result["data"]["state"] == "package_invalid" and not result["success"]
    assert str(tmp_path) not in json.dumps(result) and not (tmp_path / "outside").exists()


@pytest.mark.parametrize("count,expected", [(0, "missing"), (1, "site_sync_only"), (2, "ambiguous")])
def test_preflight_separates_binding_from_package(package, count, expected):
    registry = package()
    row = {"environment": "production", "target": {"domain": release.HOST},
           "connector_uri": "plesk://host/site/command/sync"}
    other = [dict(row, environment="staging"), dict(row, target={"domain": "app.heyasa.com"})]
    registry.write_text(json.dumps({"schema": "subactor.deployment-bindings/v1", "bindings": other+[row]*count}))
    result = ask.run_cli("Sprawdź pakiet i powiązanie Heyasa2", plan_only=False)
    assert result["state"] == "binding_" + expected
    assert result["observation"]["data"]["checks"] == {
        "package": "passed", "binding": expected, "personauth": "not_tested"}
    assert not result["execution_allowed"]


def test_preflight_keeps_local_paths_private(tmp_path, monkeypatch):
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path))
    assert release.preflight()["data"]["state"] == "profile_required"
    for args in ({"artifact": "file"}, {"scope": "apply"}, {"scope": None}):
        assert rpc("cotutorial_heyasa_preflight", **args)["error"]["code"] == -32602
    with pytest.raises(KeyError):
        contracts._dispatch_operation("heyasa.preflight", {})
    assert "heyasa.preflight" not in json.dumps(contracts.build_a2a_agent_card())
    monkeypatch.setattr(release, "_read_file", lambda *a: pytest.fail("unexpected file read"))
    assert ask.run_cli("Check Heyasa2 preflight", plan_only=True)["state"] == "plan"
    assert ask.run_cli("Nie sprawdzaj pakietu Heyasa2", plan_only=False)["state"] == "blocked"


def test_unavailable_login_still_checks_api_and_private_access(monkeypatch):
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: [True])
    def fetch(path):
        if path == "/":
            raise TimeoutError("login timed out")
        if path == "/api/health":
            return 200, b'{"ok":true,"private":true,"urn":"urn:heyasa:app:heyasa2"}', {}
        return 200, b"", {}
    monkeypatch.setattr(release, "_fetch", fetch)
    report = rpc("cotutorial_heyasa_status")["result"]["structuredContent"]
    assert report["error"]["code"] == "https_unavailable" and not report["success"]
    assert report["data"]["checks"] == {
        "dns": "passed", "tls": "passed", "login": "https_unavailable",
        "health": "passed", "private": "unexpected_status",
    }
    assert report["data"]["http"] == {"health": 200, "private": 200}
