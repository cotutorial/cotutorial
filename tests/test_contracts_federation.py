"""Tests for SSOT federated nl-api contract, CONF-04 parity, CONF-11 secret-plane guards, A2A, MCP, GBNF, and Lockerless bridge."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import patch

from cotutorial import cli
from cotutorial.auth import call_lockerless_operation, list_lockerless_metadata
from cotutorial.contracts import (
    COTUTORIAL_OPERATIONS,
    build_a2a_agent_card,
    build_api_registry,
    build_gbnf_grammar,
    build_mcp_tools,
    build_tutorial_json_schema,
    classify_secret_plane_policy,
    handle_a2a_jsonrpc,
    parse_contract_dsl,
)
from cotutorial.runner import handle_jsonrpc


def test_ssot_surface_parity_and_secret_plane_policy() -> None:
    reg = build_api_registry(federated=True)
    assert reg["schema"] == "wellmanifest.api-registry/v1"
    assert reg["nl_api_schema"] == "wellmanifest.nl-api-llm/api-manifest/v1"
    assert reg["services"] == ["cotutorial", "lockerless"]
    assert len(reg["operations"]) == len(COTUTORIAL_OPERATIONS)

    mcp_names = {t["name"] for t in build_mcp_tools(include_lockerless=False)}
    contract_mcp_names = {op["mcp"] for op in COTUTORIAL_OPERATIONS if op.get("mcp")}
    assert mcp_names == contract_mcp_names

    card = build_a2a_agent_card("https://api.cotutorial.com")
    assert card["protocolVersion"] == "0.3.0"
    assert card["url"] == "https://api.cotutorial.com/a2a"
    skill_ids = {s["id"] for s in card["skills"]}
    assert {"tutorials", "twinerd", "runs", "secrets", "lockerless-relay"} <= skill_ids

    gbnf = build_gbnf_grammar(federated=True)
    assert "proc://cotutorial/tutorial/generate/v1" in gbnf
    assert "proc://lockerless/leases/issue" in gbnf
    assert "clone-browser" in gbnf

    t_schema = build_tutorial_json_schema()
    assert t_schema["title"] == "cotutorial.tutorial/v1"
    assert "steps" in t_schema["required"]

    lk_by_id = {op["id"]: op for op in reg["lockerless_operations"]}
    assert lk_by_id["secret.put"]["secret_plane"]["bus_policy"] == "refuse_ephemeral_guard"
    assert lk_by_id["share.open"]["secret_plane"]["bus_policy"] == "refuse_ephemeral_guard"
    assert lk_by_id["lease.issue"]["secret_plane"]["bus_policy"] == "ephemeral_secret"
    assert lk_by_id["share.create"]["secret_plane"]["bus_policy"] == "ephemeral_secret"
    assert lk_by_id["secret.list"]["secret_plane"]["bus_policy"] == "audited"
    assert classify_secret_plane_policy({"id": "custom", "args": [], "reveals": False})["ephemeral"] is False


def test_a2a_jsonrpc_and_mcp_metadata_dispatch() -> None:
    parsed = parse_contract_dsl('tutorials.plan target="github-app-install-lockerless"')
    assert parsed == ("tutorials.plan", {"target": "github-app-install-lockerless"})

    ok_text = handle_a2a_jsonrpc({
        "jsonrpc": "2.0",
        "id": "a1",
        "method": "message/send",
        "params": {"message": {"parts": [{"kind": "text", "text": "templates.list"}]}},
    })
    d1 = ok_text["result"]["parts"][0]["data"]
    assert d1["operation"] == "templates.list"
    assert d1["state"] == "completed"
    assert len(d1["result"]["templates"]) >= 5

    human_plan = handle_a2a_jsonrpc({
        "jsonrpc": "2.0",
        "id": "a2",
        "method": "message/send",
        "params": {"message": {"parts": [{"kind": "data", "data": {"operation": "tutorials.plan", "arguments": {"target": "github-app-install-lockerless"}}}]}},
    })
    d2 = human_plan["result"]["parts"][0]["data"]
    assert d2["state"] == "input-required"
    assert d2["input_required"] is True
    assert d2["bang_links"]

    sample_redacted_input = "sample " + "ghp_" + "1234567890abcdefghij"
    sec_reject = handle_a2a_jsonrpc({
        "jsonrpc": "2.0",
        "id": "a3",
        "method": "message/send",
        "params": {"message": {"parts": [{"kind": "text", "text": sample_redacted_input}]}},
    })
    assert sec_reject["error"]["data"]["error"] == "secret_plane_violation"

    unknown = handle_a2a_jsonrpc({
        "jsonrpc": "2.0",
        "id": "a4",
        "method": "message/send",
        "params": {"message": {"parts": [{"kind": "data", "data": {"operation": "nonexistent.op", "arguments": {}}}]}},
    })
    assert unknown["error"]["code"] == -32601

    mcp_res = handle_jsonrpc({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "cotutorial_federated_catalog", "arguments": {}}})
    assert mcp_res is not None
    assert mcp_res["result"]["_meta"]["uri"] == "proc://cotutorial/catalog/federated"
    cat_payload = json.loads(mcp_res["result"]["content"][0]["text"])
    assert cat_payload["services"] == ["cotutorial", "lockerless"]


def test_lockerless_bridge_py_rest_fallback_and_uribus_guard(tmp_path: Path, monkeypatch) -> None:
    fake_home = tmp_path / "home"
    cfg_dir = fake_home / ".config" / "lockerless"
    cfg_dir.mkdir(parents=True)
    lk_placeholder = "lk_svc_" + "placeholder"
    (cfg_dir / "credentials.json").write_text(json.dumps({"base": "https://lockerless.com", "token": lk_placeholder}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))

    # Tier 1: lockerless-py client
    class _FakeClient:
        def __init__(self, base_url=None, auth_credential=None) -> None:
            self.base_url = base_url
            self.auth_credential = auth_credential

        def call(self, op_id: str, **_kwargs):
            if op_id == "secret.list":
                return {"secrets": [{"name": "openrouter", "fields": ["api_key"], "origins": ["https://openrouter.ai"]}]}
            return {"ok": True, "op": op_id}

    lk_pkg = types.ModuleType("lockerless")
    lk_client_mod = types.ModuleType("lockerless.client")
    lk_client_mod.Client = _FakeClient  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "lockerless", lk_pkg)
    monkeypatch.setitem(sys.modules, "lockerless.client", lk_client_mod)

    meta_py = list_lockerless_metadata()
    assert meta_py["available"] is True
    assert meta_py["source"] == "lockerless-py"
    assert meta_py["entries"][0]["name"] == "openrouter"

    # CONF-11 refusal on uribus for secret.put
    refused = call_lockerless_operation("secret.put", {"name": "x", "value": "secret"}, via="uribus")
    assert refused["ok"] is False
    assert refused["error"] == "not_on_bus"
    assert refused["status"] == 405

    # Tier 3: REST fallback uses /api/v1/secrets (not stale /api/secrets)
    monkeypatch.setitem(sys.modules, "lockerless.client", None)  # type: ignore[arg-type]
    monkeypatch.setattr("cotutorial.auth.subprocess.run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError("no php")))
    seen_urls: list[str] = []

    class _FakeResp:
        def read(self) -> bytes:
            return json.dumps({"secrets": [{"name": "willman", "fields": ["private_key"], "origin": "https://github.com"}]}).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def _fake_urlopen(req, timeout=8):
        seen_urls.append(req.full_url)
        return _FakeResp()

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        meta_rest = list_lockerless_metadata()
    assert meta_rest["available"] is True
    assert meta_rest["source"] == "lockerless-rest"
    assert seen_urls == ["https://lockerless.com/api/v1/secrets"]


def test_cli_catalog_new_formats(capsys) -> None:
    for fmt in ("a2a", "mcp", "json-schema", "federated", "gbnf"):
        assert cli.main(["catalog", "--format", fmt]) == 0
        out = capsys.readouterr().out
        if fmt == "gbnf":
            assert "proc://lockerless/leases/issue" in out
        else:
            parsed = json.loads(out)
            assert isinstance(parsed, dict)


def test_mcp_and_a2a_decide_parity() -> None:
    listed = handle_jsonrpc({"jsonrpc": "2.0", "id": "m0", "method": "tools/list"})
    assert listed is not None
    tool_names = {t["name"] for t in listed["result"]["tools"]}
    assert "cotutorial_decide" in tool_names

    ok_mcp = handle_jsonrpc({
        "jsonrpc": "2.0",
        "id": "m1",
        "method": "tools/call",
        "params": {"name": "cotutorial_decide", "arguments": {"query": "pokaz wpisy w lockerless"}},
    })
    assert ok_mcp is not None
    ok_payload = json.loads(ok_mcp["result"]["content"][0]["text"])
    assert ok_payload["selected_uri"] == "proc://lockerless/secrets/list"
    assert ok_payload["decision"]["status"] == "proposed"
    assert ok_payload["execution_allowed"] is ok_payload["decision"]["execution_allowed"] is False

    neg_mcp = handle_jsonrpc({
        "jsonrpc": "2.0",
        "id": "m2",
        "method": "tools/call",
        "params": {"name": "cotutorial_decide", "arguments": {"query": "nie usuwaj sekretow w lockerless"}},
    })
    assert neg_mcp is not None
    neg_payload = json.loads(neg_mcp["result"]["content"][0]["text"])
    assert neg_payload["decision"]["status"] == "blocked"
    assert neg_payload["execution_allowed"] is neg_payload["decision"]["execution_allowed"] is False
    assert neg_payload["blocked_by_constraint"] == "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"

    a2a_dec = handle_a2a_jsonrpc({
        "jsonrpc": "2.0",
        "id": "a_dec",
        "method": "message/send",
        "params": {"message": {"parts": [{"kind": "text", "text": "decide pokaz wpisy w lockerless"}]}},
    })
    d_res = a2a_dec["result"]["parts"][0]["data"]
    assert d_res["operation"] == "decide.route"
    assert d_res["result"]["selected_uri"] == "proc://lockerless/secrets/list"
    assert d_res["result"]["decision"] == ok_payload["decision"]
    assert d_res["result"]["execution_allowed"] is False

