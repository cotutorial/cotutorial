"""Qualification tests for Atlas r6.49/r6.50 read-only DRAFT scenarios."""

from __future__ import annotations

from cotutorial import contracts, runner
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template

_COMPOSITION_GAPS = (
    "discover_registry",
    "offer_revisions",
    "validate_dag",
    "oql_time_ranges",
    "policy_dsl_restrictions",
    "urifront_projection",
    "handoff_readback",
)
_URIEXCHANGE_GAPS = (
    "read_manifest",
    "match_scope",
    "verify_sha_budgets",
    "record_receipt",
    "bounded_readback",
    "compare_proposals",
    "report_gaps",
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


def _check_draft_scenario(
    template_id: str,
    expected_step_ids: list[str],
    expected_gap_keys: tuple[str, ...],
    expected_boundary_code: str,
) -> None:
    tpl = get_template(template_id)
    assert tpl is not None
    _assert_schema_valid(tpl)

    tut = Tutorial.from_dict(tpl)
    assert len(tut.steps) == 8
    assert tut.plan_hash == Tutorial.from_dict(tpl).plan_hash

    _, waves = runner.plan_tutorial(template_id)
    wave_of = {entry["id"]: entry["wave"] for entry in waves}
    assert [wave_of[sid] for sid in expected_step_ids] == list(range(len(expected_step_ids)))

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

    machine_steps = tpl["steps"][:7]
    assert len(machine_steps) == len(expected_gap_keys)
    for step, key in zip(machine_steps, expected_gap_keys, strict=True):
        assert step["actor"] == "machine"
        assert step["kind"] == "read"
        probe = step["probe"]
        assert probe["type"] == "needs_probe"
        assert probe["reason"].startswith("GAP:")
        assert key in probe["reason"]
        result = runner.execute_read_probe(probe)
        assert result["status"] == "failed"
        assert result["needs_human"] is True

    final_step = tpl["steps"][7]
    assert final_step["actor"] == "human"
    assert final_step["kind"] == "manual"
    assert final_step["requires_grant"] is True
    assert final_step["boundary_code"] == expected_boundary_code


def test_service_composition_draft_scenario_contract_and_gaps() -> None:
    _check_draft_scenario(
        "service-composition-draft",
        [
            "step-1-discover-registry",
            "step-2-offer-revisions",
            "step-3-validate-dag",
            "step-4-oql-time-ranges",
            "step-5-policy-dsl-restrictions",
            "step-6-urifront-projection",
            "step-7-handoff-readback",
            "step-8-human-confirms-revision",
        ],
        _COMPOSITION_GAPS,
        "service_composition_revision_confirmation",
    )


def test_uriexchange_bridge_draft_scenario_contract_and_gaps() -> None:
    _check_draft_scenario(
        "uriexchange-bridge-draft",
        [
            "step-1-read-manifest",
            "step-2-match-scope",
            "step-3-verify-sha-budgets",
            "step-4-record-receipt",
            "step-5-bounded-readback",
            "step-6-compare-proposals",
            "step-7-report-gaps",
            "step-8-human-owner-review",
        ],
        _URIEXCHANGE_GAPS,
        "uriexchange_owner_review",
    )
