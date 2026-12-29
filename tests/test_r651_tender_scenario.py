"""Qualification tests for Atlas r6.51 read-only fabless-tender-design-draft scenario."""

from __future__ import annotations

from cotutorial import contracts, runner
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template

_TENDER_GAPS = (
    "tender_intake",
    "dsllm_requirements",
    "geography_mode",
    "policy_dsl_gates",
    "urifront_confirmation_form",
    "confidential_shortlist",
    "engagement_kpi_capture",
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


def test_fabless_tender_design_draft_scenario_contract_and_gaps() -> None:
    tpl = get_template("fabless-tender-design-draft")
    assert tpl is not None
    _assert_schema_valid(tpl)

    tut = Tutorial.from_dict(tpl)
    assert len(tut.steps) == 8
    assert tut.plan_hash == Tutorial.from_dict(tpl).plan_hash

    _, waves = runner.plan_tutorial("fabless-tender-design-draft")
    wave_of = {entry["id"]: entry["wave"] for entry in waves}
    ordered = [
        "step-1-tender-intake",
        "step-2-dsllm-requirements",
        "step-3-geography-mode",
        "step-4-policy-dsl-gates",
        "step-5-urifront-confirmation-form",
        "step-6-confidential-shortlist",
        "step-7-engagement-kpi-capture",
        "step-8-human-owner-review",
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

    machine_steps = tpl["steps"][:7]
    for step, key in zip(machine_steps, _TENDER_GAPS, strict=True):
        assert step["actor"] == "machine"
        assert step["kind"] == "read"
        probe = step["probe"]
        assert probe["type"] == "needs_probe"
        assert probe["reason"].startswith("GAP:")
        assert key in probe["reason"]
        result = runner.execute_read_probe(probe)
        assert result["status"] == "failed"
        assert result["needs_human"] is True

    human = tpl["steps"][7]
    assert human["actor"] == "human"
    assert human["kind"] == "manual"
    assert human["requires_grant"] is True
    assert human["boundary_code"] == "fabless_tender_owner_review"
