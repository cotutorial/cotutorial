"""Contract regression coverage for CoTutorial's read-only catalog planning."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import sys
from unittest.mock import Mock, call
from urllib.error import HTTPError

import pytest

from cotutorial.catalog_preview import CatalogPreviewError, plan_catalog_operation

URI = "proc://heyasa/status/inspect/v1"
OPERATION_ID = "oqllm/proxy:" + URI
OTHER_ID = "oqllm/proxy:proc://diagit/query/repo/v1"


def _digest(document):
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "sha256:" + sha256(encoded).hexdigest()


def _seal(snapshot):
    keys = ("catalogDigest", "planDigest")
    return _digest({key: value for key, value in snapshot.items() if key not in keys})


@pytest.fixture
def snapshot():
    pytest.importorskip("apifit.uribus")
    operation = {
        "id": OPERATION_ID,
        "uri": URI,
        "owner": "oqllm/proxy",
        "version": "1.0",
        "effects": ["read"],
        "requiredPermissions": ["status:read"],
        "executorState": "available",
        "inputSchema": {"type": "object", "properties": {"scope": {"type": "string"}},
                        "required": ["scope"], "additionalProperties": False},
        "outputSchema": {"type": "string"},
    }
    other = {**operation, "id": OTHER_ID, "uri": OTHER_ID.removeprefix("oqllm/proxy:")}
    doc = {
        "schema": "urtlog.apifit-catalog/v1",
        "revision": "sha256:" + "a" * 64,
        "expiresAt": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(),
        "ttlSeconds": 60,
        "executionAllowed": False,
        "operations": [operation, other],
    }
    return {**doc, "catalogDigest": _seal(doc)}


@pytest.fixture
def confirmation(snapshot):
    return {
        "schema": "urtlog.apifit-operation-preview/v1",
        **{key: snapshot[key] for key in ("catalogDigest", "revision", "expiresAt")},
        "operation": deepcopy(snapshot["operations"][0]),
        "executed": False,
        "executionAllowed": False,
    }


def _preview(read, choose, arguments=None, allowed_ids=frozenset({OPERATION_ID})):
    return plan_catalog_operation(
        read=read, choose=choose, allowed_ids=allowed_ids,
        arguments={"scope": "repo"} if arguments is None else arguments,
    )


def test_confirmed_plan_is_bound_to_the_actual_read(snapshot, confirmation):
    read = Mock(side_effect=[snapshot, confirmation, snapshot, confirmation])
    choose = Mock(return_value=OPERATION_ID)
    plan = _preview(read, choose)
    assert choose.call_args == call((OPERATION_ID,))
    assert read.call_args_list == [
        call("/v1/poa/registry", {"view": "apifit"}),
        call("/v1/poa/preview", {
            "uri": URI, "operation_id": OPERATION_ID, "catalog_digest": snapshot["catalogDigest"],
        }),
    ]
    assert plan["request"] == {"uri": URI, "arguments": {"scope": "repo"}, "plan_only": True}
    assert plan["operationId"] == OPERATION_ID
    assert plan["observation"]["catalogDigest"] == snapshot["catalogDigest"]
    assert plan["executed"] is plan["executionAllowed"] is False
    assert plan["planDigest"] == _seal(plan)
    assert _preview(read, choose, {"scope": "host"})["planDigest"] != plan["planDigest"]


@pytest.mark.parametrize(("choice", "reason"), [
    (OTHER_ID, "choice_not_allowed"),
    (URI, "choice_not_allowed"),
    ({"id": OPERATION_ID, "execute": True}, "choice_not_allowed"),
    (None, "chooser_refused"),
])
def test_chooser_cannot_expand_authority(snapshot, choice, reason):
    read = Mock(return_value=snapshot)
    with pytest.raises(CatalogPreviewError, match=reason):
        _preview(read, Mock(return_value=choice))
    assert read.call_count == 1


@pytest.mark.parametrize("kind", ["expired", "modified", "unavailable", "removed", "changed_permission"])
def test_discovery_change_is_denied_before_choosing(snapshot, kind):
    if kind == "expired":
        snapshot["expiresAt"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    elif kind == "removed":
        snapshot["operations"].pop(0)
    elif kind == "unavailable":
        snapshot["operations"][0]["executorState"] = "unavailable"
    elif kind == "changed_permission":
        snapshot["operations"][0]["requiredPermissions"] = ["other:permission"]
    else:
        snapshot["operations"][0]["version"] = "2.0"
    if kind not in {"modified", "changed_permission"}:
        snapshot["catalogDigest"] = _seal(snapshot)
    choose = Mock()
    with pytest.raises(CatalogPreviewError) as refused:
        _preview(Mock(return_value=snapshot), choose)
    assert refused.value.code == {
        "removed": "no_allowed_operation", "unavailable": "unavailable_executor",
    }.get(kind, "catalog_changed")
    choose.assert_not_called()


@pytest.mark.parametrize(("key", "value"), [
    ("catalogDigest", "sha256:" + "b" * 64),
    ("operation", {"id": OTHER_ID}),
    ("revision", "sha256:" + "b" * 64),
    ("executed", 0),
    ("executionAllowed", True),
])
def test_confirmation_must_match_discovery(snapshot, confirmation, key, value):
    read = Mock(side_effect=[snapshot, {**confirmation, key: value}])
    with pytest.raises(CatalogPreviewError, match="^catalog_changed$"):
        _preview(read, Mock(return_value=OPERATION_ID))


@pytest.mark.parametrize(("arguments", "code"), [
    ({"scope": 42}, "invalid_argument"),
    ({"scope": "repo", "execute": True}, "invalid_argument"),
    ([], "invalid_argument"),
    ({}, "missing_argument"),
])
def test_api_schema_is_required_before_confirmation(snapshot, arguments, code):
    read = Mock(return_value=snapshot)
    with pytest.raises(CatalogPreviewError) as refused:
        _preview(read, Mock(return_value=OPERATION_ID), arguments)
    assert refused.value.code == str(refused.value) == code
    assert read.call_count == 1


def test_undeclared_argument_is_invalid_even_when_the_schema_is_open(snapshot):
    del snapshot["operations"][0]["inputSchema"]["additionalProperties"]
    snapshot["catalogDigest"] = _seal(snapshot)
    with pytest.raises(CatalogPreviewError) as refused:
        _preview(Mock(return_value=snapshot), Mock(return_value=OPERATION_ID), {"scope": "repo", "other": 1})
    assert refused.value.code == "invalid_argument"


@pytest.mark.parametrize(("status", "code"), [(409, "catalog_changed"), (503, "catalog_read_failed")])
def test_confirmation_http_status_keeps_a_stable_code(snapshot, status, code):
    error = HTTPError("http://127.0.0.1/v1/poa/preview", status, "private detail", None, None)
    with pytest.raises(CatalogPreviewError) as refused:
        _preview(Mock(side_effect=[snapshot, error]), Mock(return_value=OPERATION_ID))
    assert refused.value.code == code


def test_runtime_problems_do_not_fall_back_to_execution(snapshot):
    read = Mock(return_value=snapshot)
    with pytest.raises(CatalogPreviewError, match="chooser_unavailable"):
        _preview(read, Mock(side_effect=TimeoutError))
    assert read.call_count == 1

    read = Mock(side_effect=[snapshot, OSError("permission lost")])
    with pytest.raises(CatalogPreviewError, match="catalog_read_failed"):
        _preview(read, Mock(return_value=OPERATION_ID))


def test_missing_apifit_fails_before_catalog_io(monkeypatch):
    monkeypatch.setitem(sys.modules, "apifit", None)
    read = Mock()
    with pytest.raises(CatalogPreviewError, match="apifit_unavailable"):
        _preview(read, Mock())
    read.assert_not_called()
