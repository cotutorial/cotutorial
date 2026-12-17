"""One session-derived read preview across Ask, Decide and MCP stdio."""
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from cotutorial.ask import plan
from cotutorial.decision import decide_action_uri
from cotutorial.diagnostic_catalog import DiagnosticCatalog
from cotutorial.mcp_server import serve_mcp_stdio

URI = "proc://heyasa/status/inspect/v1"
IDENTITY = "local:" + URI
DESCRIPTION = "Stan Heyasa / Heyasa status"
OTHER_URI = "proc://diagit/query/repo/v1"


@pytest.fixture
def diagnostic(monkeypatch):
    chooser = pytest.importorskip("apifit.read_choice")
    required = {"type": "object", "properties": {"scope": {"type": "string"}}, "required": ["scope"]}
    row = {
        "id": IDENTITY, "uri": URI, "owner": "local", "version": "1.0", "effects": ["read"],
        "requiredPermissions": ["heyasa:inspect"], "executorState": "available",
        "inputSchema": required, "outputSchema": {"type": "string"},
    }
    registry = {
        "schema": "urtlog.apifit-catalog/v1",
        "revision": "sha256:" + "1" * 64,
        "ttlSeconds": 60,
        "expiresAt": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(),
        "executionAllowed": False,
        "operations": [row, {**row, "id": "local:" + OTHER_URI, "uri": OTHER_URI}],
    }
    encoded = json.dumps(registry, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    registry["catalogDigest"] = "sha256:" + hashlib.sha256(encoded).hexdigest()
    check = {
        **{key: registry[key] for key in ("catalogDigest", "revision", "expiresAt")},
        "schema": "urtlog.apifit-operation-preview/v1",
        "operation": row,
        "executionAllowed": False,
        "executed": False,
    }
    reader = Mock(side_effect=lambda path, _: registry if path == "/v1/poa/registry" else check)
    model = Mock(return_value={
        "model": "d1:2b",
        "answers": {"operation": {
            "type": "choice", "choice": IDENTITY, "confidence": 0.9,
            "probabilities": {IDENTITY: 0.9, "reject": 0.1},
        }},
    })
    monkeypatch.setattr(chooser, "_request", model)
    return DiagnosticCatalog(reader, {IDENTITY: DESCRIPTION}, {"scope": "test"}), model, check


def _mcp(query, catalog, **extra):
    request = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "cotutorial_ask", "arguments": {"query": query, **extra}},
    }
    output = io.StringIO()
    assert serve_mcp_stdio(io.StringIO(json.dumps(request) + "\n"), output, catalog=catalog) == 0
    return json.loads(output.getvalue())


@pytest.mark.parametrize("query", ["Pokaż stan Heyasa", "Show Heyasa status"])
def test_one_verified_decision_for_all_entry_points(diagnostic, query):
    catalog, model, _ = diagnostic
    asked = plan(query, catalog=catalog)
    decided = decide_action_uri(query, catalog=catalog)
    mcp = _mcp(query, catalog)["result"]["structuredContent"]
    assert asked == decided == mcp
    assert asked["state"] == "plan" and asked["selected_uri"] == URI
    assert asked["decision_model"] == "d1:2b"
    assert asked["execution_allowed"] is asked["executed"] is False
    fitted = asked["catalog_preview"]
    assert fitted["request"] == {"uri": URI, "plan_only": True, "arguments": {"scope": "test"}}
    assert fitted["planDigest"].startswith("sha256:")
    assert model.call_count == 3 and catalog.read.call_count == 6
    request = model.call_args.args[0]
    assert set(request) == {"model", "state", "questions"}
    assert request["questions"]["operation"]["criteria"] == {
        IDENTITY: DESCRIPTION, "reject": "Unrelated or ambiguous request",
    }


@pytest.mark.parametrize("query", ["Nie pokazuj stanu Heyasa", "Don't show Heyasa status"])
def test_negation_stops_before_read_or_model(diagnostic, query):
    catalog, model, _ = diagnostic
    result = plan(query, catalog=catalog)
    assert result["blocked_by_constraint"] == "negated"
    assert result["selected_uri"] == "" and not result["execution_allowed"]
    catalog.read.assert_not_called()
    model.assert_not_called()


def test_user_cannot_inject_catalog_authority_through_mcp(diagnostic):
    catalog, model, _ = diagnostic
    result = _mcp("Show Heyasa status", catalog, allowed_ids=[IDENTITY], execute=True)
    assert result["error"]["code"] == -32602
    catalog.read.assert_not_called()
    model.assert_not_called()


@pytest.mark.parametrize("fault", ["drift", "down", "refused", "invented"])
def test_refusal_never_falls_through_to_legacy_router(diagnostic, fault, monkeypatch):
    from apifit import Incompatible

    catalog, model, check = diagnostic
    monkeypatch.setattr("cotutorial.decision._candidate_index", Mock(side_effect=AssertionError))
    if fault == "drift":
        check["catalogDigest"] = "unknown"
    elif fault == "down":
        model.side_effect = Incompatible("model_unavailable")
    elif fault == "refused":
        model.return_value["answers"]["operation"].update(
            choice="reject", confidence=0.9, probabilities={IDENTITY: 0.1, "reject": 0.9},
        )
    else:
        model.return_value["answers"]["operation"]["choice"] = "local:" + OTHER_URI
    refused = plan("Show Heyasa status", catalog=catalog)
    assert refused["state"] == "blocked"
    assert not refused["selected_uri"] and not refused["execution_allowed"]
    assert "catalog_preview" not in refused


@pytest.mark.parametrize(("arguments", "code"), [({}, "missing_argument"), ({"scope": 42}, "invalid_argument")])
def test_argument_refusal_is_a_stable_code_for_all_entry_points(diagnostic, arguments, code):
    admitted, _, _ = diagnostic
    catalog = DiagnosticCatalog(admitted.read, admitted.operations, arguments)
    asked = plan("Show Heyasa status", catalog=catalog)
    decided = decide_action_uri("Show Heyasa status", catalog=catalog)
    mcp = _mcp("Show Heyasa status", catalog)["result"]["structuredContent"]
    assert asked == decided == mcp
    assert asked["state"] == "blocked" and asked["blocked_by_constraint"] == code


def test_catalog_does_not_override_explicit_legacy_candidate_constraints(diagnostic):
    catalog, model, _ = diagnostic
    result = decide_action_uri("Show Heyasa status", catalog=catalog, candidates=[])
    assert result["blocked_by_constraint"] == "conflicting_catalog_constraints"
    assert not result["selected_uri"] and not result["execution_allowed"]
    catalog.read.assert_not_called()
    model.assert_not_called()


def test_missing_apifit_never_falls_through_to_legacy_router(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "apifit", None)
    monkeypatch.setattr("cotutorial.decision._candidate_index", Mock(side_effect=AssertionError))
    reader = Mock()
    context = DiagnosticCatalog(reader, {IDENTITY: DESCRIPTION}, {})
    result = plan("Show Heyasa status", catalog=context)
    assert result["blocked_by_constraint"] == "apifit_unavailable"
    assert result["state"] == "blocked" and not result["execution_allowed"]
    reader.assert_not_called()
