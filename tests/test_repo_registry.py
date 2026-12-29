"""Dynamic workspace registry and FixOS/Hostguard NL catalog integration."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError

import pytest

from cotutorial.ask import plan
from cotutorial.diagnostic_catalog import narrow_choices
from cotutorial.repo_registry import (
    CATALOG_SCHEMA,
    MAX_OPERATIONS,
    PARTITION_SCHEMA,
    SCHEMA,
    LocalCatalogReader,
    build_diagnostic_catalog,
    build_partitioned_repo_registries,
    build_repo_registry,
    load_repo_registry,
    refresh_repo_registry,
    write_repo_registry,
)

FIXOS_DISK_ID = "semcod/fixos:proc://fixos/diagnostics/disk"
FIXOS_DISK_URI = "proc://fixos/diagnostics/disk"
HOSTGUARD_STATUS_ID = "twinerd/hostguard:proc://hostguard/probe/status/v1"
HOSTGUARD_STATUS_URI = "proc://hostguard/probe/status/v1"


def _repo(root, relative: str, *, revision: str, pyproject: bool = False, apifit: str | None = None):
    path = root / relative
    (path / ".git").mkdir(parents=True)
    (path / ".git" / "HEAD").write_text(revision + "\n", encoding="utf-8")
    if pyproject:
        (path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    if apifit is not None:
        target = path / apifit
        target.parent.mkdir(parents=True)
        target.write_text("from apifit import ask\n", encoding="utf-8")
    return path


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    _repo(
        root,
        "semcod/fixos",
        revision="1" * 40,
        pyproject=True,
        apifit="fixos/cli/ask_profile.py",
    )
    _repo(
        root,
        "semcod/diagit",
        revision="2" * 40,
        pyproject=True,
        apifit="src/diagit/ask.py",
    )
    _repo(root, "twinerd/hostguard", revision="3" * 40, pyproject=True)
    _repo(root, "uritime/urtlog", revision="4" * 40)
    return root


def _model_reply(req, chosen: str, model: str = "d1:2b"):
    criteria = req["questions"]["operation"]["criteria"]
    others = [key for key in criteria if key not in {chosen, "reject"}]
    share = 0.05 / len(others) if others else 0.0
    scores = {key: (0.9 if key == chosen else 0.05 if key == "reject" else share) for key in criteria}
    return {
        "model": model,
        "answers": {
            "operation": {
                "type": "choice",
                "choice": chosen,
                "confidence": scores[chosen],
                "probabilities": scores,
            }
        },
    }


def test_registry_discovers_repositories_and_seals_valid_apifit_catalog(workspace):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    registry = build_repo_registry([workspace], now=now, ttl_seconds=60)
    assert registry["schema"] == SCHEMA
    assert registry["roots"] == [str(workspace)]
    by_name = {entry["name"]: entry for entry in registry["repositories"]}
    assert set(by_name) == {
        "semcod/diagit",
        "semcod/fixos",
        "twinerd/hostguard",
        "uritime/urtlog",
    }
    assert by_name["semcod/fixos"]["revision"] == "1" * 40
    assert by_name["semcod/fixos"]["python"] is True
    assert by_name["semcod/fixos"]["apifit"] == "fixos/cli/ask_profile.py"
    assert by_name["semcod/diagit"]["apifit"] == "src/diagit/ask.py"
    assert by_name["twinerd/hostguard"]["apifit"] is None
    assert by_name["uritime/urtlog"]["python"] is False
    assert len(by_name["semcod/fixos"]["operations"]) == 4
    assert len(by_name["twinerd/hostguard"]["operations"]) == 3

    catalog = registry["apiFitCatalog"]
    assert catalog["schema"] == CATALOG_SCHEMA
    assert catalog["ttlSeconds"] == 60
    assert catalog["expiresAt"].endswith("+00:00")
    assert catalog["executionAllowed"] is False
    assert catalog["revision"].startswith("sha256:")
    assert len(catalog["operations"]) == 7
    assert all(row["effects"] == ["read"] for row in catalog["operations"])
    assert FIXOS_DISK_ID in registry["operationLabels"]
    assert HOSTGUARD_STATUS_ID in registry["operationLabels"]
    assert registry["operationLabels"][FIXOS_DISK_ID].startswith("FixOS: ")
    assert registry["operationLabels"][HOSTGUARD_STATUS_ID].startswith("Hostguard: ")
    assert all(
        label.startswith("FixOS: ") for key, label in registry["operationLabels"].items() if key.startswith("semcod/fixos:")
    )
    assert all(
        label.startswith("Hostguard: ") for key, label in registry["operationLabels"].items() if key.startswith("twinerd/hostguard:")
    )
    assert apifit_uribus.catalog_snapshot(catalog) == catalog


def test_poa_registry_manifest_discovers_operations_for_any_repo(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "semcod/diagit", revision="5" * 40, pyproject=True)
    manifest = root / "semcod/diagit/src/diagit/poa_registry.py"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "OPERATIONS = (\n"
        "    {'id': 'diagit.query.summary', 'uri': 'proc://diagit/query/summary', "
        "'pl': 'pokaż podsumowanie', 'en': 'show summary'},\n"
        "    {'id': 'diagit.query.findings', 'uri': 'proc://diagit/query/findings', "
        "'pl': 'pokaż problemy', 'en': 'show findings'},\n"
        ")\n",
        encoding="utf-8",
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    entry = next(row for row in registry["repositories"] if row["name"] == "semcod/diagit")
    assert entry["operations"] == [
        "semcod/diagit:proc://diagit/query/summary",
        "semcod/diagit:proc://diagit/query/findings",
    ]
    assert registry["operationLabels"]["semcod/diagit:proc://diagit/query/summary"] == (
        "Diagit: pokaż podsumowanie / show summary"
    )
    assert len(registry["apiFitCatalog"]["operations"]) == 2
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def test_static_api_registry_json_manifest_discovers_only_read_operations(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "semcod/diagit", revision="a" * 40, pyproject=True)
    manifest = root / "semcod/diagit/contracts/api-registry.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.api-registry/v1",
                "endpoints": [
                    {
                        "id": "diagit.query.summary",
                        "uri": "proc://diagit/query/summary",
                        "title": "Summary",
                        "readOnly": True,
                        "effects": ["read"],
                        "nlIntents": [
                            {"lang": "pl", "phrases": ["pokaż podsumowanie"]},
                            {"lang": "en", "phrases": ["show summary"]},
                        ],
                    },
                    {
                        "id": "diagit.query.write",
                        "uri": "proc://diagit/query/write",
                        "title": "Write",
                        "readOnly": False,
                        "effects": ["mutate"],
                    },
                    {
                        "id": "diagit.query.execute",
                        "uri": "proc://diagit/query/execute",
                        "title": "Execute",
                        "readOnly": True,
                        "effects": ["mutate"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    entry = next(row for row in registry["repositories"] if row["name"] == "semcod/diagit")
    assert entry["operations"] == ["semcod/diagit:proc://diagit/query/summary"]
    assert registry["operationLabels"]["semcod/diagit:proc://diagit/query/summary"] == (
        "Diagit: pokaż podsumowanie / show summary"
    )
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def test_fixos_canonical_operations_discover_read_ops_and_filter_mutating(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "semcod/fixos", revision="7" * 40, pyproject=True)
    registry_file = root / "semcod/fixos/fixos/poa_registry.py"
    registry_file.parent.mkdir(parents=True)
    registry_file.write_text(
        "CANONICAL_OPERATIONS = (\n"
        "    OperationSpec(operation_id='diagnostics_quick', process_uri='fixos://diagnostics/quick', "
        "title='Quick snapshot', effect='read'),\n"
        "    OperationSpec(operation_id='diagnostics_disk', process_uri='fixos://diagnostics/disk', "
        "title='Disk usage', effect='read'),\n"
        "    OperationSpec(operation_id='cleanup_auto', process_uri='fixos://cleanup/auto', "
        "title='Cleanup', effect='mutating'),\n"
        ")\n",
        encoding="utf-8",
    )
    ask_profile = root / "semcod/fixos/fixos/cli/ask_profile.py"
    ask_profile.parent.mkdir(parents=True)
    ask_profile.write_text(
        "_PHRASES = {\n"
        "    'diagnostics_quick': ('szybka diagnostyka', 'quick snapshot'),\n"
        "    'diagnostics_disk': ('pokaż miejsce na dysku', 'show disk usage'),\n"
        "}\n",
        encoding="utf-8",
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    entry = next(row for row in registry["repositories"] if row["name"] == "semcod/fixos")
    assert entry["operations"] == [
        "semcod/fixos:proc://fixos/diagnostics/quick",
        "semcod/fixos:proc://fixos/diagnostics/disk",
    ]
    assert registry["operationLabels"]["semcod/fixos:proc://fixos/diagnostics/quick"] == (
        "FixOS: szybka diagnostyka / quick snapshot"
    )
    assert len(registry["apiFitCatalog"]["operations"]) == 2
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def _python_registry(root, relative: str, source: str) -> list[str]:
    manifest = root / "heyasa/willman" / relative
    _repo(root, "heyasa/willman", revision="7" * 40, pyproject=True)
    manifest.parent.mkdir(parents=True)
    manifest.write_text(source, encoding="utf-8")
    registry = build_repo_registry([root], ttl_seconds=60)
    return [label for key, label in registry["operationLabels"].items() if key.startswith("heyasa/")]


def test_python_registry_resolves_named_constants(tmp_path):
    labels = _python_registry(
        tmp_path / "workspace", "willman/project_poa_registry.py",
        "READ_ONLY = ('pure',)\n"
        "_SELECTORS = {'issue': 'int?'}\n"
        "OPERATIONS: tuple[dict, ...] = (\n"
        "    {'uri': 'proc://w/status/v1', 'desc': 'Status', 'effects': READ_ONLY,\n"
        "     'parameters': {'scope': 'path', **_SELECTORS}},\n"
        "    {'uri': 'proc://w/doctor/v1', 'desc': 'Doctor', 'effects': READ_ONLY, **_SELECTORS},\n"
        ")\n",
    )
    assert labels == ["Willman: Status", "Willman: Doctor"]


@pytest.mark.parametrize("fields", [
    "'effects': ['campaign:create']",
    "'effects': ('pure', 'project:execute')",
    "'effects': 'pure'",
    "'effects': UNKNOWN",
    "'effects': effects_of('x')",
    "'effects': REBOUND",
    "'effect': UNKNOWN",
    "'available': UNKNOWN",
    "'destructive_hint': UNKNOWN",
    "**UNKNOWN",
    "**{'effects': ['write']}",
])
def test_python_registry_drops_operations_that_are_not_proven_reads(tmp_path, fields):
    labels = _python_registry(
        tmp_path / "workspace", "willman/poa_registry.py",
        "REBOUND = ('pure',)\n"
        "REBOUND = compute()\n"
        "OPERATIONS = (\n"
        f"    {{'uri': 'proc://w/unsafe/v1', 'desc': 'Unsafe', {fields}}},\n"
        "    {'uri': 'proc://w/safe/v1', 'desc': 'Safe', 'effects': ('pure',)},\n"
        ")\n",
    )
    assert labels == ["Willman: Safe"]


def test_api_registry_reads_a_uri_object(tmp_path):
    root = tmp_path / "workspace"
    _repo(root, "cotutorial/cotutorial", revision="6" * 40, pyproject=True)
    (root / "cotutorial/cotutorial/api-registry.json").write_text(json.dumps({
        "schema": "wellmanifest.api-registry/v1",
        "endpoints": [
            {"title": "Status", "readOnly": True, "effects": ["read"],
             "uri": {"uri": "proc://cotutorial/status/v1", "allowedRoles": ["local"]}},
            {"title": "Broken", "readOnly": True, "effects": ["read"], "uri": ["proc://x"]},
        ],
    }), encoding="utf-8")
    registry = build_repo_registry([root], ttl_seconds=60)
    assert [row["uri"] for row in registry["apiFitCatalog"]["operations"]] == ["proc://cotutorial/status/v1"]


def test_choices_prefer_the_service_named_in_the_query():
    host = {f"fixos:{index}": f"FixOS: host check {index}" for index in range(9)}
    choices = {**host, "willman:status": "Willman: campaign status"}
    assert list(narrow_choices("nothing in common", choices)) == list(host)[:8]
    assert list(narrow_choices("Willman campaign status", choices))[0] == "willman:status"
    assert len(narrow_choices("Willman campaign status", choices)) == 8


def test_diagnostic_catalog_round_robins_services_when_over_limit(tmp_path):
    pytest.importorskip("apifit.read_choice")
    root = tmp_path / "workspace"
    _repo(root, "semcod/fixos", revision="8" * 40, pyproject=True)
    _repo(root, "twinerd/hostguard", revision="9" * 40, pyproject=True)
    registry_file = root / "semcod/fixos/fixos/poa_registry.py"
    registry_file.parent.mkdir(parents=True)
    specs = ",\n".join(
        f"    OperationSpec(operation_id='op_{i}', process_uri='fixos://diagnostics/op-{i}', "
        "title='Op', effect='read')"
        for i in range(8)
    )
    registry_file.write_text(f"CANONICAL_OPERATIONS = (\n{specs},\n)\n", encoding="utf-8")
    registry = build_repo_registry([root], ttl_seconds=60)
    catalog = build_diagnostic_catalog(registry)
    assert len(catalog.operations) == 11
    choices = narrow_choices("unrelated", catalog.operations)
    assert len(choices) == 8
    assert HOSTGUARD_STATUS_ID in choices
    assert "semcod/fixos:proc://fixos/diagnostics/op-0" in choices


def test_poa_registry_manifest_overrides_hostguard_builtin(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "twinerd/hostguard", revision="6" * 40, pyproject=True)
    manifest = root / "twinerd/hostguard/hostguard/poa_registry.py"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "OPERATIONS: tuple[dict, ...] = (\n"
        "    {'id': 'hostguard.custom', 'uri': 'proc://hostguard/custom/v1', "
        "'title': 'Custom doctor', 'pl': 'sprawdź hosta', 'en': 'hostguard custom', "
        "'args': ('doctor', '--format', 'json')},\n"
        ")\n",
        encoding="utf-8",
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    entry = next(row for row in registry["repositories"] if row["name"] == "twinerd/hostguard")
    assert entry["operations"] == ["twinerd/hostguard:proc://hostguard/custom/v1"]
    assert registry["operationLabels"]["twinerd/hostguard:proc://hostguard/custom/v1"] == (
        "Hostguard: sprawdź hosta / hostguard custom"
    )
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def test_local_reader_refresh_and_digest_binding(workspace):
    old_now = datetime.now(timezone.utc) - timedelta(hours=1)
    registry = build_repo_registry([workspace], now=old_now, ttl_seconds=60)
    reader = LocalCatalogReader(registry)
    snapshot = reader("/v1/poa/registry", {"view": "apifit"})
    assert snapshot == registry["apiFitCatalog"]
    operation = next(
        row for row in snapshot["operations"] if row["id"] == FIXOS_DISK_ID
    )
    preview = reader(
        "/v1/poa/preview",
        {
            "uri": FIXOS_DISK_URI,
            "operation_id": FIXOS_DISK_ID,
            "catalog_digest": snapshot["catalogDigest"],
        },
    )
    assert preview["schema"] == "urtlog.apifit-operation-preview/v1"
    assert preview["operation"] == operation
    assert preview["executed"] is False
    assert preview["executionAllowed"] is False
    with pytest.raises(HTTPError) as refused:
        reader(
            "/v1/poa/preview",
            {
                "uri": FIXOS_DISK_URI,
                "operation_id": FIXOS_DISK_ID,
                "catalog_digest": "sha256:" + "0" * 64,
            },
        )
    assert refused.value.code == 409
    with pytest.raises(ValueError):
        reader("/v1/poa/registry", {"view": "wrong"})

    refreshed = refresh_repo_registry(registry)
    assert refreshed["apiFitCatalog"]["catalogDigest"] != registry["apiFitCatalog"]["catalogDigest"]
    pytest.importorskip("apifit.uribus").catalog_snapshot(refreshed["apiFitCatalog"])


def test_write_load_roundtrip_refreshes_expired_snapshot(workspace, tmp_path):
    old_now = datetime.now(timezone.utc) - timedelta(hours=1)
    registry = build_repo_registry([workspace], now=old_now, ttl_seconds=60)
    path = write_repo_registry(registry, tmp_path / "registry.json")
    stored = load_repo_registry(path, refresh=False)
    assert stored["repositories"] == registry["repositories"]
    refreshed = load_repo_registry(path, refresh=True)
    assert refreshed["apiFitCatalog"]["expiresAt"] != stored["apiFitCatalog"]["expiresAt"]
    pytest.importorskip("apifit.uribus").catalog_snapshot(refreshed["apiFitCatalog"])


@pytest.mark.parametrize(
    ("query", "operation_id", "uri"),
    [
        ("pokaż miejsce na dysku", FIXOS_DISK_ID, FIXOS_DISK_URI),
        ("Sprawdź stan hosta", HOSTGUARD_STATUS_ID, HOSTGUARD_STATUS_URI),
    ],
)
def test_ask_routes_fixos_and_hostguard_through_dynamic_catalog(
    workspace, monkeypatch, query, operation_id, uri
):
    chooser = pytest.importorskip("apifit.read_choice")
    registry = build_repo_registry([workspace])
    catalog = build_diagnostic_catalog(registry)
    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, operation_id)
    )
    result = plan(query, catalog=catalog)
    assert result["state"] == "plan"
    assert result["selected_uri"] == uri
    assert result["decision_source"] == "diagnostic-catalog"
    assert result["execution_allowed"] is False
    assert result["catalog_preview"]["request"]["uri"] == uri
    assert result["catalog_preview"]["executed"] is False
    assert result["catalog_preview"]["executionAllowed"] is False


def test_cli_repo_registry_and_ask_registry(workspace, tmp_path, monkeypatch, capsys):
    chooser = pytest.importorskip("apifit.read_choice")
    from cotutorial.cli import main

    output = tmp_path / "registry.json"
    assert (
        main(
            [
                "repo-registry",
                "--root",
                str(workspace),
                "--output",
                str(output),
                "--json",
            ]
        )
        == 0
    )
    summary = json.loads(capsys.readouterr().out)
    assert summary["schema"] == "cotutorial.repo-registry-result/v1"
    assert summary["repositories"] == 4
    assert summary["operations"] == 7
    assert output.is_file()

    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, HOSTGUARD_STATUS_ID)
    )
    assert (
        main(
            [
                "ask",
                "Sprawdź stan hosta",
                "--registry",
                str(output),
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "plan"
    assert payload["selected_uri"] == HOSTGUARD_STATUS_URI
    assert payload["execution_allowed"] is False
    assert payload["catalog_preview"]["request"]["plan_only"] is True

    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, FIXOS_DISK_ID)
    )
    assert (
        main(
            [
                "decide",
                "pokaż miejsce na dysku",
                "--offline",
                "--registry",
                str(output),
                "--json",
            ]
        )
        == 0
    )
    decided = json.loads(capsys.readouterr().out)
    assert decided["decision_source"] == "diagnostic-catalog"
    assert decided["selected_uri"] == FIXOS_DISK_URI
    assert decided["executed"] is False
    assert decided["execution_allowed"] is False


def test_cli_decide_uses_environment_registry_without_flag(
    workspace, tmp_path, monkeypatch, capsys
):
    chooser = pytest.importorskip("apifit.read_choice")
    from cotutorial.cli import main

    registry = build_repo_registry([workspace])
    path = write_repo_registry(registry, tmp_path / "registry.json")
    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(path))
    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, FIXOS_DISK_ID)
    )
    assert main(["decide", "pokaż miejsce na dysku", "--offline", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["decision_source"] == "diagnostic-catalog"
    assert payload["selected_uri"] == FIXOS_DISK_URI
    assert payload["execution_allowed"] is False
    assert payload["executed"] is False


def test_cli_decide_fails_closed_on_invalid_environment_registry(
    tmp_path, monkeypatch, capsys
):
    from cotutorial.cli import main

    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(tmp_path / "missing.json"))
    assert main(["decide", "pokaż miejsce na dysku", "--offline", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "blocked"
    assert payload["blocked_by_constraint"] == "invalid_repo_registry"
    assert payload["execution_allowed"] is False


def test_cli_mcp_registry_option_loads_catalog(workspace, tmp_path, monkeypatch):
    from cotutorial.cli import main
    from cotutorial.mcp_server import serve_mcp_stdio

    registry = build_repo_registry([workspace])
    path = write_repo_registry(registry, tmp_path / "registry.json")
    captured = {}

    def fake_serve(*, profile="standard", catalog=None):
        captured["profile"] = profile
        captured["catalog"] = catalog
        return 0

    monkeypatch.setattr("cotutorial.mcp_server.serve_mcp_stdio", fake_serve)
    assert main(["mcp", "--registry", str(path)]) == 0
    assert captured["profile"] == "full"
    assert FIXOS_DISK_ID in captured["catalog"].operations
    assert HOSTGUARD_STATUS_ID in captured["catalog"].operations
    assert serve_mcp_stdio is not None

    assert main(["mcp", "--registry", str(tmp_path / "missing.json")]) == 2


def test_mcp_stdio_loads_registry_from_environment(
    workspace, tmp_path, monkeypatch
):
    chooser = pytest.importorskip("apifit.read_choice")
    from cotutorial.mcp_server import serve_mcp_stdio

    registry = build_repo_registry([workspace])
    path = write_repo_registry(registry, tmp_path / "registry.json")
    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(path))
    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, HOSTGUARD_STATUS_ID)
    )
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "cotutorial_ask", "arguments": {"query": "Sprawdź stan hosta"}},
    }
    output = io.StringIO()
    assert serve_mcp_stdio(io.StringIO(json.dumps(request) + "\n"), output) == 0
    payload = json.loads(output.getvalue())["result"]["structuredContent"]
    assert payload["state"] == "plan"
    assert payload["selected_uri"] == HOSTGUARD_STATUS_URI
    assert payload["execution_allowed"] is False
    assert payload["catalog_preview"]["request"]["plan_only"] is True


def test_cli_ask_uses_environment_registry_without_flag(
    workspace, tmp_path, monkeypatch, capsys
):
    chooser = pytest.importorskip("apifit.read_choice")
    from cotutorial.cli import main

    registry = build_repo_registry([workspace])
    path = write_repo_registry(registry, tmp_path / "registry.json")
    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(path))
    monkeypatch.setattr(
        chooser, "_request", lambda req: _model_reply(req, HOSTGUARD_STATUS_ID)
    )
    assert main(["ask", "Sprawdź stan hosta", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "plan"
    assert payload["selected_uri"] == HOSTGUARD_STATUS_URI
    assert payload["decision_source"] == "diagnostic-catalog"
    assert payload["execution_allowed"] is False


def test_cli_ask_fails_closed_on_invalid_environment_registry(
    tmp_path, monkeypatch, capsys
):
    from cotutorial.cli import main

    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(tmp_path / "missing.json"))
    assert main(["ask", "pokaż miejsce na dysku", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "blocked"
    assert payload["blocked_by_constraint"] == "invalid_repo_registry"
    assert payload["execution_allowed"] is False


def test_mcp_stdio_rejects_invalid_registry_environment(tmp_path, monkeypatch):
    from cotutorial.mcp_server import serve_mcp_stdio

    monkeypatch.setenv("COTUTORIAL_REPO_REGISTRY", str(tmp_path / "missing.json"))
    output = io.StringIO()
    assert serve_mcp_stdio(io.StringIO("{}\n"), output) == 2
    assert json.loads(output.getvalue())["error"]["message"] == "invalid_repo_registry"


def test_dockuri_json_discovers_only_readonly_query_operations(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "cotutorial/demo", revision="b" * 40, pyproject=True)
    (root / "cotutorial/demo/dockuri.json").write_text(
        json.dumps(
            {
                "schema": "wellmanifest.dockuri/v1",
                "app": "demo",
                "version": "1.0.0",
                "processes": [
                    {
                        "uri": "proc://demo/plan/v1",
                        "kind": "query",
                        "effects": ["fs:read"],
                        "desc": "Plan workflow",
                    },
                    {
                        "uri": "proc://demo/verify/v1",
                        "kind": "query",
                        "effects": ["net:read", "fs:read"],
                        "desc": "Verify probes",
                    },
                    {
                        "uri": "proc://demo/analyze/v1",
                        "kind": "query",
                        "effects": ["llm:read"],
                        "desc": "Analyze via LLM",
                    },
                    {
                        "uri": "proc://demo/run/v1",
                        "kind": "command",
                        "effects": ["fs:read"],
                        "desc": "Run command",
                    },
                    {
                        "uri": "proc://demo/empty/v1",
                        "kind": "query",
                        "effects": [],
                        "desc": "No declared effects",
                    },
                    {
                        "uri": "proc://demo/destructive/v1",
                        "kind": "query",
                        "effects": ["read"],
                        "destructive_hint": True,
                        "desc": "Destructive query",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    entry = next(row for row in registry["repositories"] if row["name"] == "cotutorial/demo")
    assert entry["operations"] == [
        "cotutorial/demo:proc://demo/plan/v1",
        "cotutorial/demo:proc://demo/verify/v1",
    ]
    ops = registry["apiFitCatalog"]["operations"]
    assert [row["uri"] for row in ops] == [
        "proc://demo/plan/v1",
        "proc://demo/verify/v1",
    ]
    assert all(row["effects"] == ["read"] for row in ops)
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def test_cotutorial_contracts_api_registry_registers_readonly_operations():
    apifit_uribus = pytest.importorskip("apifit.uribus")
    repo_root = Path(__file__).resolve().parents[1]
    registry = build_repo_registry([repo_root], ttl_seconds=60)
    ops = registry["apiFitCatalog"]["operations"]
    uris = {row["uri"] for row in ops}
    assert {
        "proc://cotutorial/tutorial/ask/v1",
        "proc://cotutorial/heyasa/preflight/v1",
        "proc://cotutorial/heyasa/status/v1",
        "proc://cotutorial/dns/inspect/v1",
        "proc://cotutorial/health/query",
        "proc://cotutorial/templates/list",
        "proc://cotutorial/plans/get",
        "proc://cotutorial/twinerd/status/v1",
        "proc://cotutorial/surfaces/discover/v1",
        "proc://cotutorial/tutorial/plan/v1",
        "proc://cotutorial/tutorial/verify/v1",
        "proc://cotutorial/twinerd/clone_plan/v1",
    }.issubset(uris)
    assert "proc://cotutorial/dns/cutover/v1" not in uris
    assert "proc://cotutorial/surfaces/run/v1" not in uris
    assert "proc://cotutorial/tutorial/generate/v1" not in uris
    assert "proc://cotutorial/tutorial/analyze/v1" not in uris
    surfaces_id = next(
        row["id"] for row in ops if row["uri"] == "proc://cotutorial/surfaces/discover/v1"
    )
    expected_prefix = f"{repo_root.name[:1].upper()}{repo_root.name[1:]}"
    assert registry["operationLabels"][surfaces_id] == (
        f"{expected_prefix}: pokaż dostępne powierzchnie cotutorial / discover available cotutorial surfaces"
    )
    assert all(row["effects"] == ["read"] for row in ops)
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]


def _write_dockuri_v1(
    path: Path,
    *,
    app: str,
    operations: list[dict],
    authority: str = "catalog_only_no_execution_grant",
    grants_execution_authority: bool = False,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.dockuri/manifest/v1",
                "app": app,
                "repository": f"https://github.com/wellmanifest/{app}",
                "authority": authority,
                "grants_execution_authority": grants_execution_authority,
                "operations": operations,
            }
        ),
        encoding="utf-8",
    )


def test_dockuri_manifest_v1_discovers_operations_and_profiles_fail_closed(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    _repo(root, "wellmanifest/report", revision="1" * 40, pyproject=True)
    _repo(root, "wellmanifest/attest", revision="2" * 40, pyproject=True)
    _repo(root, "wellmanifest/unsafe-auth", revision="3" * 40, pyproject=True)
    _repo(root, "wellmanifest/unsafe-grant", revision="4" * 40, pyproject=True)
    _repo(root, "wellmanifest/symlinked", revision="5" * 40, pyproject=True)

    _write_dockuri_v1(
        root / "wellmanifest/report/operations/dockuri.json",
        app="wellmanifest-report",
        operations=[
            {
                "id": "validate_report_return_package",
                "uri": "proc://wellmanifest-report/validate-report-return-package/v1",
                "desc": "Validate a Report return bundle ZIP fail-closed.",
                "effects": ["read"],
                "tags": ["report", "return-bundle"],
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["zip_path"],
                    "properties": {"zip_path": {"type": "string"}},
                },
                "outputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["status"],
                    "properties": {"status": {"type": "string"}},
                },
            },
            {
                "id": "write_package",
                "uri": "proc://wellmanifest-report/write-package/v1",
                "desc": "Mutating write operation",
                "effects": ["write"],
                "inputSchema": {"type": "object", "properties": {}},
                "outputSchema": {"type": "object", "properties": {}},
            },
            {
                "id": "mixed_execute",
                "uri": "proc://wellmanifest-report/mixed-execute/v1",
                "desc": "Mixed read+execute operation",
                "effects": ["read", "execute"],
                "inputSchema": {"type": "object", "properties": {}},
                "outputSchema": {"type": "object", "properties": {}},
            },
            {
                "id": "destructive_read",
                "uri": "proc://wellmanifest-report/destructive-read/v1",
                "desc": "Destructive read",
                "effects": ["read"],
                "destructive_hint": True,
                "inputSchema": {"type": "object", "properties": {}},
                "outputSchema": {"type": "object", "properties": {}},
            },
            {
                "id": "external_ref_schema",
                "uri": "proc://wellmanifest-report/external-ref/v1",
                "desc": "External $ref schema",
                "effects": ["pure"],
                "inputSchema": {"$ref": "https://example.com/schema.json"},
                "outputSchema": {"type": "object", "properties": {}},
            },
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/attest/profiles/dockuri.json",
        app="wellmanifest-attest",
        operations=[
            {
                "id": "verify_soak_window",
                "uri": "proc://wellmanifest-attest/verify-soak-window/v1",
                "desc": "Verify raw soak receipts read-only.",
                "effects": ["pure"],
                "tags": ["soak", "verify"],
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
                "outputSchema": {"type": "object", "properties": {"status": {"type": "string"}}},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/unsafe-auth/operations/dockuri.json",
        app="unsafe-auth",
        authority="execution_grant",
        operations=[
            {
                "id": "bad_auth",
                "uri": "proc://unsafe-auth/bad-auth/v1",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "properties": {}},
                "outputSchema": {"type": "object", "properties": {}},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/unsafe-grant/operations/dockuri.json",
        app="unsafe-grant",
        grants_execution_authority=True,
        operations=[
            {
                "id": "bad_grant",
                "uri": "proc://unsafe-grant/bad-grant/v1",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "properties": {}},
                "outputSchema": {"type": "object", "properties": {}},
            }
        ],
    )
    symlink_dir = root / "wellmanifest/symlinked/operations"
    symlink_dir.mkdir(parents=True, exist_ok=True)
    (symlink_dir / "dockuri.json").symlink_to(root / "wellmanifest/attest/profiles/dockuri.json")

    registry = build_repo_registry([root], ttl_seconds=60)
    ops = registry["apiFitCatalog"]["operations"]
    assert [row["uri"] for row in ops] == [
        "proc://wellmanifest-attest/verify-soak-window/v1",
        "proc://wellmanifest-report/validate-report-return-package/v1",
    ]
    assert all(row["effects"] == ["read"] for row in ops)
    assert registry["apiFitCatalog"]["executionAllowed"] is False
    report_op = next(
        row for row in ops if row["uri"] == "proc://wellmanifest-report/validate-report-return-package/v1"
    )
    assert report_op["inputSchema"]["required"] == ["zip_path"]
    assert report_op["outputSchema"]["required"] == ["status"]
    assert apifit_uribus.catalog_snapshot(registry["apiFitCatalog"]) == registry["apiFitCatalog"]

    disabled = build_repo_registry([root], ttl_seconds=60, include_dockuri_v1=False)
    assert disabled["apiFitCatalog"]["operations"] == []

    enabled = build_repo_registry([root], ttl_seconds=60, include_dockuri_v1=True)
    assert len(enabled["apiFitCatalog"]["operations"]) == 2


def test_dockuri_manifest_v1_decide_action_uri_plan_and_missing_argument(tmp_path, monkeypatch):
    chooser = pytest.importorskip("apifit.read_choice")
    from cotutorial.decision import decide_action_uri

    root = tmp_path / "workspace"
    _repo(root, "wellmanifest/report", revision="a" * 40, pyproject=True)
    _write_dockuri_v1(
        root / "wellmanifest/report/operations/dockuri.json",
        app="wellmanifest-report",
        operations=[
            {
                "id": "validate_report_return_package",
                "uri": "proc://wellmanifest-report/validate-report-return-package/v1",
                "desc": "Validate a Report return bundle ZIP fail-closed.",
                "effects": ["read"],
                "tags": ["report", "return-bundle"],
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["zip_path"],
                    "properties": {"zip_path": {"type": "string"}},
                },
                "outputSchema": {"type": "object", "properties": {}},
            },
            {
                "id": "verify_return_bundle_zip",
                "uri": "proc://wellmanifest-report/verify-return-bundle-zip/v1",
                "desc": "Verify a return bundle ZIP archive budget.",
                "effects": ["read"],
                "tags": ["report", "verify"],
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["zip_path"],
                    "properties": {"zip_path": {"type": "string"}},
                },
                "outputSchema": {"type": "object", "properties": {}},
            },
        ],
    )
    registry = build_repo_registry([root], ttl_seconds=60)
    op_id = next(
        row["id"]
        for row in registry["apiFitCatalog"]["operations"]
        if row["uri"] == "proc://wellmanifest-report/validate-report-return-package/v1"
    )
    monkeypatch.setattr(chooser, "_request", lambda req: _model_reply(req, op_id))

    planned = decide_action_uri(
        "validate return package",
        use_remote=False,
        catalog=build_diagnostic_catalog(registry, arguments={"zip_path": "bundle.zip"}),
    )
    assert planned["decision_source"] == "diagnostic-catalog"
    assert planned["execution_allowed"] is False
    assert planned["state"] == "plan"
    assert planned["selected_uri"] == "proc://wellmanifest-report/validate-report-return-package/v1"
    assert planned["catalog_preview"]["executed"] is False
    assert planned["catalog_preview"]["executionAllowed"] is False

    blocked = decide_action_uri(
        "validate return package",
        use_remote=False,
        catalog=build_diagnostic_catalog(registry, arguments={}),
    )
    assert blocked["decision_source"] == "diagnostic-catalog"
    assert blocked["execution_allowed"] is False
    assert blocked["blocked_by_constraint"] == "missing_argument"


def test_dockuri_manifest_v1_pinned_report_attestation_and_standard_consumer_parity(tmp_path):
    apifit_uribus = pytest.importorskip("apifit.uribus")
    root = tmp_path / "workspace"
    for rel, rev in (
        ("wellmanifest/report", "1" * 40),
        ("wellmanifest/validation-attestation", "2" * 40),
        ("wellmanifest/poa", "3" * 40),
        ("wellmanifest/saas-lifecycle", "4" * 40),
        ("wellmanifest/legal-lifecycle", "5" * 40),
        ("wellmanifest/taskand", "6" * 40),
        ("wellmanifest/symlinked-standard", "7" * 40),
    ):
        _repo(root, rel, revision=rev, pyproject=True)

    report_uri = "proc://wellmanifest-report/validate-report-return-package/v1"
    obsolete_report_uri = "proc://wellmanifest-report/validate-return-package/v1"
    attestation_uri = "proc://wellmanifest-validation-attestation/validate-return-package/v1"

    _write_dockuri_v1(
        root / "wellmanifest/report/operations/dockuri.json",
        app="wellmanifest-report",
        operations=[
            {
                "id": "validate_report_return_package",
                "uri": report_uri,
                "desc": "Validate Report return package fail-closed.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/validation-attestation/profiles/dockuri.json",
        app="wellmanifest-validation-attestation",
        operations=[
            {
                "id": "validate_attestation_return_package",
                "uri": attestation_uri,
                "desc": "Validate Attestation return package pure.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/poa/standard/dockuri.json",
        app="wellmanifest-poa",
        operations=[
            {
                "id": "run_all",
                "uri": "proc://wellmanifest-poa/conformance/run-all/v1",
                "desc": "Run POA conformance checks.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            },
            {
                "id": "resolve_urlni_binding",
                "uri": "proc://wellmanifest-poa/urlni/resolve-binding/v1",
                "desc": "Resolve explicit URLNI binding.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            },
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/saas-lifecycle/standard/dockuri.json",
        app="wellmanifest-saas-lifecycle",
        operations=[
            {
                "id": "run_all",
                "uri": "proc://wellmanifest-saas-lifecycle/conformance/run-all/v1",
                "desc": "Run SaaS lifecycle conformance checks.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/legal-lifecycle/standard/dockuri.json",
        app="wellmanifest-legal-lifecycle",
        operations=[
            {
                "id": "run_all",
                "uri": "proc://wellmanifest-legal-lifecycle/conformance/run-all/v1",
                "desc": "Run Legal lifecycle conformance checks.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
        ],
    )
    _write_dockuri_v1(
        root / "wellmanifest/taskand/operations/dockuri.json",
        app="wellmanifest-taskand",
        operations=[
            {
                "id": "evaluate_delivery",
                "uri": "proc://wellmanifest-taskand/delivery/evaluate/v1",
                "desc": "Evaluate delivery observation read-only.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
        ],
    )
    sym_dir = root / "wellmanifest/symlinked-standard/standard"
    sym_dir.mkdir(parents=True, exist_ok=True)
    (sym_dir / "dockuri.json").symlink_to(root / "wellmanifest/poa/standard/dockuri.json")

    registry = build_repo_registry([root], ttl_seconds=60)
    catalog = registry["apiFitCatalog"]
    ops = catalog["operations"]
    uris = {row["uri"] for row in ops}
    assert len(ops) == 7
    assert uris == {
        report_uri,
        attestation_uri,
        "proc://wellmanifest-poa/conformance/run-all/v1",
        "proc://wellmanifest-poa/urlni/resolve-binding/v1",
        "proc://wellmanifest-saas-lifecycle/conformance/run-all/v1",
        "proc://wellmanifest-legal-lifecycle/conformance/run-all/v1",
        "proc://wellmanifest-taskand/delivery/evaluate/v1",
    }
    assert obsolete_report_uri not in uris
    assert catalog["executionAllowed"] is False
    assert all(row["effects"] == ["read"] for row in ops)
    assert apifit_uribus.catalog_snapshot(catalog) == catalog

    by_uri = {row["uri"]: row for row in ops}
    assert by_uri[report_uri]["owner"] == "wellmanifest/report"
    assert by_uri[attestation_uri]["owner"] == "wellmanifest/validation-attestation"

    reader = LocalCatalogReader(registry)
    for valid_uri in (report_uri, attestation_uri):
        preview = reader(
            "/v1/poa/preview",
            {
                "uri": valid_uri,
                "operation_id": by_uri[valid_uri]["id"],
                "catalog_digest": catalog["catalogDigest"],
            },
        )
        assert preview["executed"] is False
        assert preview["executionAllowed"] is False

    with pytest.raises(HTTPError) as rejected:
        reader(
            "/v1/poa/preview",
            {
                "uri": obsolete_report_uri,
                "operation_id": f"wellmanifest/report:{obsolete_report_uri}",
                "catalog_digest": catalog["catalogDigest"],
            },
        )
    assert rejected.value.code == 409


def test_partitioned_repo_registries_splits_over_cap_with_complete_uri_union(tmp_path):
    root = tmp_path / "workspace"
    for r_idx in range(4):
        rel = f"wellmanifest/pkg-{r_idx}"
        _repo(root, rel, revision=str(r_idx + 1) * 40, pyproject=True)
        ops = [
            {
                "id": f"pkg_{r_idx}_op_{o_idx:02d}",
                "uri": f"proc://wellmanifest-pkg-{r_idx}/op-{o_idx:02d}/v1",
                "desc": f"Synthetic read-only op {o_idx}.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
            for o_idx in range(20)
        ]
        _write_dockuri_v1(
            root / rel / "operations" / "dockuri.json",
            app=f"wellmanifest-pkg-{r_idx}",
            operations=ops,
        )

    fixed_now = "2026-12-29T16:50:00Z"
    with pytest.raises(ValueError, match="too many operations for ApiFit catalog"):
        build_repo_registry([root], now=fixed_now, ttl_seconds=60, include_dockuri_v1=True)

    p1 = build_partitioned_repo_registries(
        [root],
        now=fixed_now,
        ttl_seconds=60,
        include_dockuri_v1=True,
        max_operations_per_partition=MAX_OPERATIONS,
        domain_name="lifecycle-policy",
    )
    p2 = build_partitioned_repo_registries(
        [root],
        now=fixed_now,
        ttl_seconds=60,
        include_dockuri_v1=True,
        max_operations_per_partition=MAX_OPERATIONS,
        domain_name="lifecycle-policy",
    )

    assert p1["schema"] == PARTITION_SCHEMA
    assert p1["domain"] == "lifecycle-policy"
    assert p1["maxOperationsCap"] == 64
    assert p1["maxOperationsPerPartition"] == 64
    assert p1["partitionCount"] == 2
    assert [part["operationCount"] for part in p1["partitions"]] == [60, 20]
    assert p1["totalRepositories"] == 4
    assert p1["totalOperations"] == 80
    assert p1["completeUnionVerified"] is True
    assert p1["duplicateUriCount"] == 0
    assert p1["missingOperationCount"] == 0
    assert p1["unionUriDigest"] == p2["unionUriDigest"]
    assert p1["partitionDigest"] == p2["partitionDigest"]
    assert p1["executionAllowed"] is False
    assert p1["authority"] == "advisory_only"
    assert p1["autoImport"] is False
    assert p1["acceptanceGranted"] is False
    assert p1["productionGate"] == "HOLD"

    for part in p1["partitions"]:
        assert part["operationCount"] <= MAX_OPERATIONS
        reader = LocalCatalogReader(part["registry"])
        op = part["registry"]["apiFitCatalog"]["operations"][0]
        preview = reader(
            "/v1/poa/preview",
            {
                "uri": op["uri"],
                "operation_id": op["id"],
                "catalog_digest": part["catalogDigest"],
            },
        )
        assert preview["executed"] is False
        assert preview["executionAllowed"] is False


def test_partitioned_repo_registries_forbids_cap_bypass(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    for bad_cap in (MAX_OPERATIONS + 1, 0, -1, True):
        with pytest.raises(ValueError, match="max_operations_per_partition"):
            build_partitioned_repo_registries([root], max_operations_per_partition=bad_cap)


def test_partitioned_repo_registries_rejects_oversized_single_repo(tmp_path):
    root = tmp_path / "workspace"
    rel = "wellmanifest/big"
    _repo(root, rel, revision="a" * 40, pyproject=True)
    ops = [
        {
            "id": f"big_op_{idx}",
            "uri": f"proc://wellmanifest-big/op-{idx}/v1",
            "desc": "Synthetic read-only op.",
            "effects": ["read"],
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            "outputSchema": {"type": "object"},
        }
        for idx in range(5)
    ]
    _write_dockuri_v1(root / rel / "operations" / "dockuri.json", app="wellmanifest-big", operations=ops)
    with pytest.raises(ValueError, match="repository exceeds max_operations_per_partition"):
        build_partitioned_repo_registries([root], include_dockuri_v1=True, max_operations_per_partition=4)


def test_partitioned_repo_registries_rejects_duplicate_uri_across_repos(tmp_path):
    root = tmp_path / "workspace"
    shared_uri = "proc://wellmanifest-shared/dup/v1"
    for name in ("alpha", "beta"):
        rel = f"wellmanifest/{name}"
        _repo(root, rel, revision="b" * 40, pyproject=True)
        _write_dockuri_v1(
            root / rel / "operations" / "dockuri.json",
            app=f"wellmanifest-{name}",
            operations=[
                {
                    "id": f"{name}_dup",
                    "uri": shared_uri,
                    "desc": "Colliding URI.",
                    "effects": ["read"],
                    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                    "outputSchema": {"type": "object"},
                }
            ],
        )
    with pytest.raises(ValueError, match="duplicate operation uri"):
        build_partitioned_repo_registries([root], include_dockuri_v1=True, max_operations_per_partition=64)


def test_cli_repo_registry_partitioned_writes_bounded_parts_and_index(tmp_path, capsys):
    from cotutorial.cli import main

    root = tmp_path / "workspace"
    for idx in range(10):
        rel = f"wellmanifest/svc-{idx:02d}"
        _repo(root, rel, revision=f"{idx:040x}", pyproject=True)
        ops = [
            {
                "id": f"svc_{idx:02d}_op_{op_idx}",
                "uri": f"proc://wellmanifest-svc-{idx:02d}/op-{op_idx}/v1",
                "desc": "Synthetic read-only op.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
            for op_idx in range(2)
        ]
        _write_dockuri_v1(
            root / rel / "operations" / "dockuri.json",
            app=f"wellmanifest-svc-{idx:02d}",
            operations=ops,
        )

    output = tmp_path / "out" / "wellmanifest.json"
    rc = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(output),
            "--include-dockuri-v1",
            "--partitioned",
            "--max-operations-per-partition",
            "6",
            "--domain-name",
            "synthetic-domain",
            "--json",
        ]
    )
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["schema"] == "cotutorial.repo-registry-partition-result/v1"
    assert summary["domain"] == "synthetic-domain"
    assert summary["partitionCount"] == 4
    assert summary["repositories"] == 10
    assert summary["operations"] == 20
    assert summary["maxOperationsCap"] == MAX_OPERATIONS
    assert summary["maxOperationsPerPartition"] == 6
    assert summary["completeUnionVerified"] is True
    assert summary["duplicateUriCount"] == 0
    assert summary["missingOperationCount"] == 0
    assert summary["executionAllowed"] is False
    assert summary["authority"] == "advisory_only"
    assert summary["autoImport"] is False
    assert summary["acceptanceGranted"] is False
    assert summary["productionGate"] == "HOLD"
    assert Path(summary["path"]).is_file()
    assert len(summary["partitionPaths"]) == 4

    for part_path in summary["partitionPaths"]:
        part_registry = load_repo_registry(part_path, refresh=False)
        ops = part_registry["apiFitCatalog"]["operations"]
        assert 1 <= len(ops) <= 6
        reader = LocalCatalogReader(part_registry)
        op = ops[0]
        preview = reader(
            "/v1/poa/preview",
            {
                "uri": op["uri"],
                "operation_id": op["id"],
                "catalog_digest": part_registry["apiFitCatalog"]["catalogDigest"],
            },
        )
        assert preview["executed"] is False
        assert preview["executionAllowed"] is False


def test_cli_repo_registry_partitioned_rejects_cap_bypass(tmp_path, capsys):
    from cotutorial.cli import main

    root = tmp_path / "empty"
    root.mkdir()
    output = tmp_path / "out.json"
    rc = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(output),
            "--partitioned",
            "--max-operations-per-partition",
            "65",
            "--json",
        ]
    )
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"] == "registry_failed"


def test_write_partitioned_repo_registries_rejects_invalid_schema(tmp_path):
    from cotutorial.repo_registry import write_partitioned_repo_registries

    with pytest.raises(ValueError, match="invalid partitioned repo registry schema"):
        write_partitioned_repo_registries({"schema": "wrong"}, tmp_path / "idx.json")


def test_cli_repo_registry_partitioned_markdown_deterministic(tmp_path, capsys):
    from cotutorial.cli import main
    from cotutorial.repo_registry import render_partitioned_repo_registry_markdown

    root = tmp_path / "workspace"
    for idx in range(4):
        rel = f"wellmanifest/md-{idx:02d}"
        _repo(root, rel, revision=f"{idx + 10:040x}", pyproject=True)
        ops = [
            {
                "id": f"md_{idx:02d}_op_{op_idx}",
                "uri": f"proc://wellmanifest-md-{idx:02d}/op-{op_idx}/v1",
                "desc": "Synthetic read-only op.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
            for op_idx in range(2)
        ]
        _write_dockuri_v1(
            root / rel / "operations" / "dockuri.json",
            app=f"wellmanifest-md-{idx:02d}",
            operations=ops,
        )

    output = tmp_path / "out" / "md.json"
    rc = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(output),
            "--include-dockuri-v1",
            "--partitioned",
            "--max-operations-per-partition",
            "6",
            "--domain-name",
            "md-domain",
            "--markdown",
        ]
    )
    assert rc == 0
    md = capsys.readouterr().out
    assert "# Partitioned ApiFit Repo Registry" in md
    assert "## Partitions" in md
    assert "`domain`: `md-domain`" in md
    assert "`executionAllowed`: `false`" in md
    assert "`productionGate`: `HOLD`" in md
    assert output.is_file()

    # Single-pass escaping check (no double-escaped pipes).
    bundle = build_partitioned_repo_registries(
        [root],
        include_dockuri_v1=True,
        max_operations_per_partition=6,
        domain_name="md|domain\n1",
    )
    escaped = render_partitioned_repo_registry_markdown(bundle)
    assert r"`domain`: `md\|domain 1`" in escaped
    assert r"\\|" not in escaped
    assert escaped == render_partitioned_repo_registry_markdown(bundle)


def test_cli_repo_registry_markdown_requires_partitioned_and_excludes_json(tmp_path, capsys):
    from cotutorial.cli import main

    root = tmp_path / "empty"
    root.mkdir()
    output = tmp_path / "out.json"
    rc_no_part = main(["repo-registry", "--root", str(root), "--output", str(output), "--markdown"])
    assert rc_no_part == 2
    assert "--markdown requires --partitioned" in capsys.readouterr().err

    rc_both = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(output),
            "--partitioned",
            "--json",
            "--markdown",
        ]
    )
    assert rc_both == 2
    assert "--json and --markdown are mutually exclusive" in capsys.readouterr().err


def test_render_partitioned_repo_registry_markdown_rejects_invalid_schema():
    from cotutorial.repo_registry import render_partitioned_repo_registry_markdown

    with pytest.raises(ValueError, match="invalid partitioned repo registry schema"):
        render_partitioned_repo_registry_markdown({"schema": "wrong"})


def test_discovers_src_dockuri_v1_manifest_and_preserves_hold(tmp_path):
    root = tmp_path / "workspace"
    rel = "semcod/src-only-pkg"
    _repo(root, rel, revision="a" * 40, pyproject=True)
    uri = "proc://semcod-src-only-pkg/status/v1"
    _write_dockuri_v1(
        root / rel / "src" / "dockuri.json",
        app="src-only-pkg",
        operations=[
            {
                "id": "src_pkg_status",
                "uri": uri,
                "desc": "Read-only status from src/dockuri.json.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            }
        ],
    )
    registry = build_repo_registry([root], now="2026-12-29T18:05:00Z", ttl_seconds=60, include_dockuri_v1=True)
    ops = registry["apiFitCatalog"]["operations"]
    assert [op["uri"] for op in ops] == [uri]
    assert ops[0]["owner"] == rel

    bundle = build_partitioned_repo_registries(
        [root], now="2026-12-29T18:05:00Z", ttl_seconds=60, include_dockuri_v1=True, max_operations_per_partition=MAX_OPERATIONS
    )
    assert bundle["totalOperations"] == 1
    assert bundle["duplicateUriCount"] == 0
    assert bundle["productionGate"] == "HOLD"


def test_src_dockuri_v1_deduplicates_with_operations_manifest(tmp_path):
    root = tmp_path / "workspace"
    rel = "wellmanifest/dual-pkg"
    _repo(root, rel, revision="b" * 40, pyproject=True)
    shared_uri = "proc://wellmanifest-dual-pkg/shared/v1"
    src_only_uri = "proc://wellmanifest-dual-pkg/src-only/v1"
    _write_dockuri_v1(
        root / rel / "operations" / "dockuri.json",
        app="dual-pkg",
        operations=[{"id": "shared", "uri": shared_uri, "desc": "Shared.", "effects": ["read"], "inputSchema": {"type": "object"}, "outputSchema": {"type": "object"}}],
    )
    _write_dockuri_v1(
        root / rel / "src" / "dockuri.json",
        app="dual-pkg",
        operations=[
            {"id": "shared_dup", "uri": shared_uri, "desc": "Dup.", "effects": ["read"], "inputSchema": {"type": "object"}, "outputSchema": {"type": "object"}},
            {"id": "src_only", "uri": src_only_uri, "desc": "Unique.", "effects": ["read"], "inputSchema": {"type": "object"}, "outputSchema": {"type": "object"}},
        ],
    )
    registry = build_repo_registry([root], now="2026-12-29T18:05:00Z", ttl_seconds=60, include_dockuri_v1=True)
    uris = [op["uri"] for op in registry["apiFitCatalog"]["operations"]]
    assert sorted(uris) == sorted([shared_uri, src_only_uri])


def test_src_dockuri_v1_rejects_authority_grant_and_symlink(tmp_path):
    root = tmp_path / "workspace"
    bad_rel = "semcod/bad-grant"
    _repo(root, bad_rel, revision="c" * 40, pyproject=True)
    bad_path = root / bad_rel / "src" / "dockuri.json"
    bad_path.parent.mkdir(parents=True, exist_ok=True)
    bad_path.write_text(
        json.dumps(
            {
                "schema": "wellmanifest.dockuri/manifest/v1",
                "app": "bad-grant",
                "authority": "catalog_only_no_execution_grant",
                "grants_execution_authority": True,
                "operations": [{"id": "bad", "uri": "proc://semcod-bad/op/v1", "desc": "Bad.", "effects": ["read"]}],
            }
        ),
        encoding="utf-8",
    )

    sym_rel = "semcod/sym-src"
    _repo(root, sym_rel, revision="d" * 40, pyproject=True)
    target = tmp_path / "outside.json"
    _write_dockuri_v1(
        target,
        app="sym-src",
        operations=[{"id": "sym", "uri": "proc://semcod-sym/op/v1", "desc": "Sym.", "effects": ["read"], "inputSchema": {"type": "object"}, "outputSchema": {"type": "object"}}],
    )
    sym_dir = root / sym_rel / "src"
    sym_dir.mkdir(parents=True, exist_ok=True)
    (sym_dir / "dockuri.json").symlink_to(target)

    registry = build_repo_registry([root], now="2026-12-29T18:05:00Z", ttl_seconds=60, include_dockuri_v1=True)
    assert registry["apiFitCatalog"]["operations"] == []


def test_dockuri_description_preserved_in_operation_labels(tmp_path):
    root = tmp_path / "workspace"
    rel = "semcod/desc-pkg"
    _repo(root, rel, revision="e" * 40, pyproject=True)
    _write_dockuri_v1(
        root / rel / "src" / "dockuri.json",
        app="desc-pkg",
        operations=[
            {
                "id": "with_description_only",
                "uri": "proc://semcod-desc-pkg/only-description/v1",
                "description": "Reads catalog diagnostics.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            },
            {
                "id": "with_desc_and_description",
                "uri": "proc://semcod-desc-pkg/both/v1",
                "desc": "Short desc wins.",
                "description": "Fallback description.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            },
        ],
    )
    (root / rel / "dockuri.json").write_text(
        json.dumps(
            {
                "schema": "wellmanifest.dockuri/v1",
                "app": "desc-pkg",
                "processes": [
                    {
                        "uri": "proc://semcod-desc-pkg/root-query/v1",
                        "kind": "query",
                        "effects": ["read"],
                        "description": "Root dockuri query description.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    registry = build_repo_registry([root], now="2026-12-29T18:05:00Z", ttl_seconds=60, include_dockuri_v1=True)
    labels = registry["operationLabels"]
    by_uri = {op["uri"]: labels[op["id"]] for op in registry["apiFitCatalog"]["operations"]}
    assert "Reads catalog diagnostics." in by_uri["proc://semcod-desc-pkg/only-description/v1"]
    assert "Short desc wins." in by_uri["proc://semcod-desc-pkg/both/v1"]
    assert "Fallback description." not in by_uri["proc://semcod-desc-pkg/both/v1"]
    assert "Root dockuri query description." in by_uri["proc://semcod-desc-pkg/root-query/v1"]


def test_partitioned_repo_registry_output_schema_summary_all_classes(tmp_path, capsys):
    from cotutorial.cli import main
    from cotutorial.repo_registry import (
        render_partitioned_repo_registry_markdown,
        write_partitioned_repo_registries,
    )

    root = tmp_path / "workspace"
    _repo(root, "wellmanifest/svc-a", revision="a" * 40, pyproject=True)
    _write_dockuri_v1(
        root / "wellmanifest/svc-a/operations/dockuri.json",
        app="svc-a",
        operations=[
            {
                "id": "closed_obj",
                "uri": "proc://wellmanifest-svc-a/closed-obj/v1",
                "desc": "Closed object schema.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"ok": {"type": "boolean"}},
                },
            },
            {
                "id": "closed_prim",
                "uri": "proc://wellmanifest-svc-a/closed-prim/v1",
                "desc": "Closed primitive schema.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "string"},
            },
            {
                "id": "closed_union",
                "uri": "proc://wellmanifest-svc-a/closed-union/v1",
                "desc": "Closed anyOf union schema.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {
                    "anyOf": [
                        {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "integer"}}},
                        {"type": "string"},
                    ]
                },
            },
            {
                "id": "closed_array_prim",
                "uri": "proc://wellmanifest-svc-a/closed-array-prim/v1",
                "desc": "Closed array of strings.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "array", "items": {"type": "string"}},
            },
            {
                "id": "closed_array_obj",
                "uri": "proc://wellmanifest-svc-a/closed-array-obj/v1",
                "desc": "Closed array of closed objects.",
                "effects": ["pure"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"id": {"type": "string"}},
                    },
                },
            },
        ],
    )

    _repo(root, "wellmanifest/svc-b", revision="b" * 40, pyproject=True)
    _write_dockuri_v1(
        root / "wellmanifest/svc-b/operations/dockuri.json",
        app="svc-b",
        operations=[
            {
                "id": "open_obj",
                "uri": "proc://wellmanifest-svc-b/open-obj/v1",
                "desc": "Open object without additionalProperties.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object", "properties": {"k": {"type": "string"}}},
            },
            {
                "id": "open_union",
                "uri": "proc://wellmanifest-svc-b/open-union/v1",
                "desc": "Open anyOf union with one bare branch.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"anyOf": [{"type": "string"}, {"type": "object"}]},
            },
            {
                "id": "open_array_no_items",
                "uri": "proc://wellmanifest-svc-b/open-array-no-items/v1",
                "desc": "Array without items schema.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "array"},
            },
            {
                "id": "open_array_bare_items",
                "uri": "proc://wellmanifest-svc-b/open-array-bare-items/v1",
                "desc": "Array with bare object items (docs regression).",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "array", "items": {"type": "object"}},
            },
            {
                "id": "open_array_open_items",
                "uri": "proc://wellmanifest-svc-b/open-array-open-items/v1",
                "desc": "Array with open object items.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "array", "items": {"type": "object", "properties": {"k": {"type": "string"}}}},
            },
            {
                "id": "bare_obj",
                "uri": "proc://wellmanifest-svc-b/bare-obj/v1",
                "desc": "Bare object schema.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
                "outputSchema": {"type": "object"},
            },
            {
                "id": "missing_omitted",
                "uri": "proc://wellmanifest-svc-b/missing-omitted/v1",
                "desc": "Missing outputSchema.",
                "effects": ["read"],
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
            },
        ],
    )

    bundle1 = build_partitioned_repo_registries(
        [root],
        now="2026-12-29T20:00:00Z",
        include_dockuri_v1=True,
        max_operations_per_partition=7,
        domain_name="schema-audit",
    )
    bundle2 = build_partitioned_repo_registries(
        [root],
        now="2026-12-29T20:00:00Z",
        include_dockuri_v1=True,
        max_operations_per_partition=7,
        domain_name="schema-audit",
    )
    assert bundle1["partitionDigest"] == bundle2["partitionDigest"]
    assert bundle1["partitionCount"] == 2
    assert bundle1["outputSchemaSummary"] == {
        "total": 12,
        "closed": 5,
        "openObject": 2,
        "openArray": 3,
        "bareObject": 1,
        "missing": 1,
    }
    assert bundle1["partitions"][0]["outputSchemaSummary"] == {
        "total": 5,
        "closed": 5,
        "openObject": 0,
        "openArray": 0,
        "bareObject": 0,
        "missing": 0,
    }
    assert bundle1["partitions"][0]["nonClosedOperations"] == []
    assert bundle1["partitions"][1]["outputSchemaSummary"] == {
        "total": 7,
        "closed": 0,
        "openObject": 2,
        "openArray": 3,
        "bareObject": 1,
        "missing": 1,
    }
    expected_non_closed = [
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/bare-obj/v1", "uri": "proc://wellmanifest-svc-b/bare-obj/v1", "classification": "bare_object"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/missing-omitted/v1", "uri": "proc://wellmanifest-svc-b/missing-omitted/v1", "classification": "missing"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/open-array-bare-items/v1", "uri": "proc://wellmanifest-svc-b/open-array-bare-items/v1", "classification": "open_array"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/open-array-no-items/v1", "uri": "proc://wellmanifest-svc-b/open-array-no-items/v1", "classification": "open_array"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/open-array-open-items/v1", "uri": "proc://wellmanifest-svc-b/open-array-open-items/v1", "classification": "open_array"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/open-obj/v1", "uri": "proc://wellmanifest-svc-b/open-obj/v1", "classification": "open_object"},
        {"owner": "wellmanifest/svc-b", "id": "wellmanifest/svc-b:proc://wellmanifest-svc-b/open-union/v1", "uri": "proc://wellmanifest-svc-b/open-union/v1", "classification": "open_object"},
    ]
    assert bundle1["partitions"][1]["nonClosedOperations"] == expected_non_closed
    assert bundle1["nonClosedOperations"] == expected_non_closed

    written = write_partitioned_repo_registries(bundle1, tmp_path / "out" / "index.json")
    index_data = json.loads(Path(written["indexPath"]).read_text(encoding="utf-8"))
    assert index_data["outputSchemaSummary"] == bundle1["outputSchemaSummary"]
    assert index_data["nonClosedOperations"] == expected_non_closed
    assert index_data["partitions"][0]["outputSchemaSummary"] == bundle1["partitions"][0]["outputSchemaSummary"]
    assert index_data["partitions"][1]["outputSchemaSummary"] == bundle1["partitions"][1]["outputSchemaSummary"]
    assert index_data["partitions"][1]["nonClosedOperations"] == expected_non_closed

    md = render_partitioned_repo_registry_markdown(bundle1)
    assert "- `outputSchemaSummary`: closed=`5` | openObject=`2` | openArray=`3` | bareObject=`1` | missing=`1` | total=`12`" in md
    assert "## Non-Closed Output Schemas" in md
    for row in expected_non_closed:
        assert f"| `{row['owner']}` | `{row['classification']}` | `{row['uri']}` |" in md

    closed_only_bundle = build_partitioned_repo_registries(
        [root / "wellmanifest/svc-a"],
        now="2026-12-29T20:00:00Z",
        include_dockuri_v1=True,
        max_operations_per_partition=7,
        domain_name="closed-only",
    )
    assert closed_only_bundle["nonClosedOperations"] == []
    assert "## Non-Closed Output Schemas" not in render_partitioned_repo_registry_markdown(closed_only_bundle)

    out_json = tmp_path / "cli" / "idx.json"
    rc_json = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(out_json),
            "--include-dockuri-v1",
            "--partitioned",
            "--max-operations-per-partition",
            "7",
            "--domain-name",
            "schema-audit",
            "--json",
        ]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["outputSchemaSummary"] == bundle1["outputSchemaSummary"]
    assert payload["nonClosedOperationCount"] == 7
    assert payload["nonClosedOperations"] == expected_non_closed
    assert payload["executionAllowed"] is False
    assert payload["productionGate"] == "HOLD"

    rc_md = main(
        [
            "repo-registry",
            "--root",
            str(root),
            "--output",
            str(tmp_path / "cli" / "idx-md.json"),
            "--include-dockuri-v1",
            "--partitioned",
            "--max-operations-per-partition",
            "7",
            "--domain-name",
            "schema-audit",
            "--markdown",
        ]
    )
    assert rc_md == 0
    cli_md = capsys.readouterr().out
    assert "- `outputSchemaSummary`: closed=`5` | openObject=`2` | openArray=`3` | bareObject=`1` | missing=`1` | total=`12`" in cli_md
    assert "## Non-Closed Output Schemas" in cli_md

