"""Qualification tests for wheel-packaged catalog help and Atlas r6.48 DRAFT scenarios."""

from __future__ import annotations

import json
import shutil
from importlib import metadata as importlib_metadata
from pathlib import Path

import pytest

from cotutorial import catalog_help, contracts, runner
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template

ROOT = Path(__file__).resolve().parents[1]

_CONVERSATION_GAPS = (
    "scope_authorization",
    "read_events",
    "validate_protocol",
    "join_tickets",
    "project_atlas",
    "export_report",
)
_FABLESS_INSURANCE_GAPS = (
    "eligibility",
    "quote",
    "compare",
    "disclose",
    "partner_handoff",
    "readback",
    "aftercare",
)


def _assert_schema_valid(tpl: dict) -> None:
    try:
        from jsonschema import Draft202012Validator
    except ModuleNotFoundError as exc:
        if exc.name != "jsonschema":
            raise
        return
    schema = contracts.build_tutorial_json_schema()
    Draft202012Validator.check_schema(schema)
    assert list(Draft202012Validator(schema).iter_errors(tpl)) == []


def test_packaged_api_registry_matches_contracts_copy() -> None:
    src = ROOT / "contracts" / "api-registry.json"
    packaged = ROOT / "src" / "cotutorial" / "data" / "api-registry.json"
    assert packaged.is_file()
    assert packaged.read_bytes() == src.read_bytes()


def test_catalog_help_wheel_fallback_matches_source_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected_doc = catalog_help.build_help()
    expected_json = catalog_help.render_help("help-json")
    expected_md = catalog_help.render_help("help-md")

    fake_pkg = tmp_path / "site-packages" / "cotutorial"
    fake_data = fake_pkg / "data"
    fake_data.mkdir(parents=True)
    shutil.copyfile(ROOT / "contracts" / "api-registry.json", fake_data / "api-registry.json")

    monkeypatch.setattr(catalog_help, "__file__", str(fake_pkg / "catalog_help.py"))
    monkeypatch.setattr(importlib_metadata, "version", lambda pkg: expected_doc["packageVersion"])

    assert catalog_help.build_help() == expected_doc
    assert catalog_help.render_help("help-json") == expected_json
    assert catalog_help.render_help("help-md") == expected_md

    (fake_data / "api-registry.json").unlink()
    with pytest.raises(ValueError, match="catalog help requires"):
        catalog_help.build_help()


def test_conversation_readback_scenario_contract_and_gaps() -> None:
    tpl = get_template("conversation-readback")
    assert tpl is not None
    _assert_schema_valid(tpl)

    tut = Tutorial.from_dict(tpl)
    assert len(tut.steps) == 7
    assert tut.plan_hash == Tutorial.from_dict(tpl).plan_hash

    _, waves = runner.plan_tutorial("conversation-readback")
    wave_of = {entry["id"]: entry["wave"] for entry in waves}
    ordered = [
        "step-1-scope",
        "step-2-read-events",
        "step-3-validate-protocol",
        "step-4-join-tickets",
        "step-5-project-atlas",
        "step-6-export-report",
        "step-7-human-reviews-projection",
    ]
    assert [wave_of[sid] for sid in ordered] == list(range(len(ordered)))

    federated = contracts.build_api_registry(federated=True)
    federated_ops = {op["uri"]: op for op in federated["operations"]}
    seen_uris: list[str] = []
    for step in tpl["steps"]:
        assert step["kind"] != "write"
        assert not step.get("bang_commands")
        for action in step.get("actions") or []:
            seen_uris.append(action["uri"])
            assert action["uri"] in federated_ops
            assert federated_ops[action["uri"]]["mutating"] is False
    assert seen_uris == ["proc://cotutorial/catalog/federated"]

    machine_steps = tpl["steps"][:6]
    for step in machine_steps:
        assert step["actor"] == "machine"
        assert step["kind"] == "read"
        probe = step["probe"]
        assert probe["type"] == "needs_probe"
        result = runner.execute_read_probe(probe)
        assert result["status"] == "failed"
        assert result["needs_human"] is True

    combined_gaps = "\n".join(step["probe"]["reason"] for step in machine_steps)
    for binding in _CONVERSATION_GAPS:
        assert f"GAP: {binding}" in combined_gaps

    human = tpl["steps"][6]
    assert human["actor"] == "human"
    assert human["kind"] == "manual"
    assert human["requires_grant"] is True
    assert human["boundary_code"] == "conversation_readback_export_review"


def test_fabless_insurance_checkout_draft_contract_and_gaps() -> None:
    tpl = get_template("fabless-insurance-checkout-draft")
    assert tpl is not None
    _assert_schema_valid(tpl)

    tut = Tutorial.from_dict(tpl)
    assert len(tut.steps) == 8
    assert tut.plan_hash == Tutorial.from_dict(tpl).plan_hash

    _, waves = runner.plan_tutorial("fabless-insurance-checkout-draft")
    wave_of = {entry["id"]: entry["wave"] for entry in waves}
    ordered = [
        "step-1-eligibility",
        "step-2-quote",
        "step-3-compare",
        "step-4-disclose",
        "step-5-customer-decision",
        "step-6-partner-handoff",
        "step-7-readback",
        "step-8-aftercare",
    ]
    assert [wave_of[sid] for sid in ordered] == list(range(len(ordered)))

    federated = contracts.build_api_registry(federated=True)
    federated_ops = {op["uri"]: op for op in federated["operations"]}
    seen_uris: list[str] = []
    machine_reasons: list[str] = []
    for step in tpl["steps"]:
        assert step["kind"] != "write"
        assert not step.get("bang_commands")
        for action in step.get("actions") or []:
            seen_uris.append(action["uri"])
            assert action["uri"] in federated_ops
            assert federated_ops[action["uri"]]["mutating"] is False
        if step["actor"] == "machine":
            assert step["kind"] == "read"
            probe = step["probe"]
            assert probe["type"] == "needs_probe"
            result = runner.execute_read_probe(probe)
            assert result["status"] == "failed"
            assert result["needs_human"] is True
            machine_reasons.append(probe["reason"])
    assert seen_uris == ["proc://cotutorial/catalog/federated"]

    combined_gaps = "\n".join(machine_reasons)
    for binding in _FABLESS_INSURANCE_GAPS:
        assert f"GAP: {binding}" in combined_gaps

    human = tpl["steps"][4]
    assert human["id"] == "step-5-customer-decision"
    assert human["actor"] == "human"
    assert human["kind"] == "manual"
    assert human["requires_grant"] is True
    assert human["boundary_code"] == "fabless_insurance_customer_choice"
    assert "onDeclined: continue_uninsured_order" in human["description"]


def test_conversation_readback_supports_three_urn_and_metadata_only_runtime_ref() -> None:
    meta = {
        "uri": "proc://cotutorial/catalog/federated",
        "inputs_urn": "urn:atlas:conversation:input:v1",
        "logic_urn": "urn:atlas:conversation:logic:v1",
        "outputs_urn": "urn:atlas:conversation:output:v1",
        "runtimeRef": {
            "id": "cotutorial-registry",
            "version": "0.12.0",
            "mode": "metadata-only",
        },
    }
    step = {
        "id": "step-1-scope",
        "title": "Confirm authorized scope",
        "actor": "machine",
        "kind": "read",
        **meta,
    }
    doc = {
        "schema": "cotutorial.tutorial/v1",
        "id": "conversation-readback-urn-check",
        "title": "Conversation Readback URN Metadata Check",
        "steps": [step],
    }

    tut = Tutorial.from_dict(doc, require_urn_metadata=True)
    exported = tut.to_dict()["steps"][0]
    for key, value in meta.items():
        assert exported[key] == value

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
