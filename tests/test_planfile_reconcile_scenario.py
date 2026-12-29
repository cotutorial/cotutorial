"""Qualification tests for the read-only Planfile Reconcile CoTutorial scenario."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial import contracts, runner
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template

ROOT = Path(__file__).resolve().parents[1]

_UNREGISTERED_BINDINGS = (
    "read_project_scope_revision",
    "read_ticket_proposals",
    "compare_three_snapshots",
    "source_diff",
    "read_evidence_gaps",
    "manifest_bundle",
    "validate_return",
)
_REGISTERED_RESOLVE_URIS = {
    "proc://cotutorial/catalog/federated",
    "proc://cotutorial/agent/context",
    "proc://cotutorial/templates/list",
}


def test_planfile_reconcile_template_schema_and_waves() -> None:
    tpl = get_template("planfile-reconcile")
    assert tpl is not None

    try:
        from jsonschema import Draft202012Validator
    except ModuleNotFoundError as exc:
        if exc.name != "jsonschema":
            raise
    else:
        schema = contracts.build_tutorial_json_schema()
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema).iter_errors(tpl))
        assert errors == []

    tut = Tutorial.from_dict(tpl)
    reloaded = Tutorial.from_dict(tpl)
    assert len(tut.steps) == 8
    assert tut.plan_hash == reloaded.plan_hash

    _, waves = runner.plan_tutorial("planfile-reconcile")
    wave_of = {entry["id"]: entry["wave"] for entry in waves}
    assert wave_of["step-5-collect-source-diffs"] < wave_of["step-7-build-and-verify-return-package"]
    assert wave_of["step-6-read-evidence-and-gaps"] < wave_of["step-7-build-and-verify-return-package"]
    assert wave_of["step-7-build-and-verify-return-package"] < wave_of["step-8-human-reviews-return-package"]
    assert wave_of["step-8-human-reviews-return-package"] == max(wave_of.values())


def test_planfile_reconcile_is_read_only_and_fail_closed() -> None:
    tpl = get_template("planfile-reconcile")
    assert tpl is not None

    steps = tpl["steps"]
    assert len(steps) == 8
    for step in steps:
        assert step["kind"] != "write"
        assert not step.get("bang_commands")

    machine_steps = steps[:7]
    for step in machine_steps:
        assert step["actor"] == "machine"
        assert step["kind"] == "read"
        probe = step.get("probe")
        assert isinstance(probe, dict)
        assert probe["type"] == "needs_probe"
        result = runner.execute_read_probe(probe)
        assert result["status"] == "failed"
        assert result["needs_human"] is True

    human_step = steps[7]
    assert human_step["id"] == "step-8-human-reviews-return-package"
    assert human_step["actor"] == "human"
    assert human_step["kind"] == "manual"
    assert human_step["requires_grant"] is True
    assert human_step["boundary_code"] == "planfile_reconcile_return_review"

    gap_reasons = [
        step["probe"]["reason"]
        for step in machine_steps
        if step["probe"]["reason"].startswith("GAP:")
    ]
    combined = "\n".join(gap_reasons)
    for binding in _UNREGISTERED_BINDINGS:
        assert binding in combined, f"missing explicit GAP entry for {binding}"


def test_planfile_reconcile_registry_resolution_only_uses_registered_read_only_uris() -> None:
    tpl = get_template("planfile-reconcile")
    assert tpl is not None

    federated = contracts.build_api_registry(federated=True)
    federated_ops = {op["uri"]: op for op in federated["operations"]}
    dockuri = json.loads((ROOT / "dockuri.json").read_text(encoding="utf-8"))
    dockuri_procs = {proc["uri"]: proc for proc in dockuri["processes"]}

    seen_uris: list[str] = []
    for step in tpl["steps"]:
        for action in step.get("actions") or []:
            uri = action["uri"]
            seen_uris.append(uri)
            assert uri in federated_ops, f"unregistered action URI: {uri}"
            assert federated_ops[uri]["mutating"] is False

    assert seen_uris == ["proc://cotutorial/catalog/federated"]

    all_registered = set(federated_ops) | set(dockuri_procs)
    logical_candidates = {
        "resolve_registry": [
            uri for uri in sorted(_REGISTERED_RESOLVE_URIS) if uri in all_registered
        ],
        **{
            binding: [
                uri
                for uri in sorted(all_registered)
                if binding in uri or binding.replace("_", "/") in uri
            ]
            for binding in _UNREGISTERED_BINDINGS
        },
    }
    assert set(logical_candidates["resolve_registry"]) == _REGISTERED_RESOLVE_URIS
    for binding in _UNREGISTERED_BINDINGS:
        assert logical_candidates[binding] == [], f"unexpected native URI for {binding}"


def test_planfile_reconcile_step_supports_three_urn_and_metadata_only_runtime_ref() -> None:
    meta = {
        "uri": "proc://cotutorial/catalog/federated",
        "inputs_urn": "urn:cotutorial:schema:planfile-reconcile-registry-in:1.0.0",
        "logic_urn": "urn:cotutorial:logic:planfile-reconcile-registry:1.0.0",
        "outputs_urn": "urn:cotutorial:schema:planfile-reconcile-registry-out:1.0.0",
        "runtimeRef": {
            "id": "cotutorial-registry",
            "version": "0.12.0",
            "mode": "metadata-only",
        },
    }
    step = {
        "id": "step-1-resolve-registry",
        "title": "Resolve live CoTutorial Registry",
        "actor": "machine",
        "kind": "read",
        **meta,
    }
    doc = {
        "schema": "cotutorial.tutorial/v1",
        "id": "planfile-reconcile-urn-check",
        "title": "Planfile Reconcile URN Metadata Check",
        "steps": [step],
    }

    tut = Tutorial.from_dict(doc, require_urn_metadata=True)
    exported_step = tut.to_dict()["steps"][0]
    for key, value in meta.items():
        assert exported_step[key] == value

    bad_mode = {
        **doc,
        "steps": [{**step, "runtimeRef": {**meta["runtimeRef"], "mode": "exec"}}],
    }
    with pytest.raises(ValueError, match="mode 'exec' is forbidden"):
        Tutorial.from_dict(bad_mode, require_urn_metadata=True)

    bad_exec = {
        **doc,
        "steps": [{**step, "runtimeRef": {**meta["runtimeRef"], "execution_allowed": True}}],
    }
    with pytest.raises(ValueError, match="execution_allowed=true"):
        Tutorial.from_dict(bad_exec, require_urn_metadata=True)
