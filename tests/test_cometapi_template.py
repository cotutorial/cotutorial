"""CometAPI signup/API-key template is discoverable and structurally valid (ticket-043)."""

from __future__ import annotations

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template, load_builtin_templates


def test_cometapi_template_is_discoverable():
    templates = load_builtin_templates()
    ids = [item["id"] for item in templates]
    assert "cometapi-signup-api-key" in ids
    assert len(ids) == len(set(ids))
    assert get_template("cometapi-signup-api-key") is not None


def test_cometapi_template_validates_and_uses_human_boundaries():
    doc = get_template("cometapi-signup-api-key")
    assert doc is not None
    tutorial = Tutorial.from_dict(doc)
    waves = tutorial.validate()
    assert waves

    steps = {step.id: step for step in tutorial.steps}
    raw_steps = {step["id"]: step for step in doc["steps"]}
    assert steps["step-1-open-cometapi"].actor == "human"
    assert raw_steps["step-2-provide-email-code"]["security_input_kind"] == "otp"
    assert raw_steps["step-3-create-and-seal-api-key"]["security_input_kind"] == "api_key"
    assert any("lockerless put" in command for command in steps["step-3-create-and-seal-api-key"].bang_commands)
    assert steps["step-4-verify-gateway"].probe["type"] == "oqllm_ready"
