"""Builtin Twinerd + Lockerless website-login template contract."""

from __future__ import annotations

import json

import pytest

from cotutorial.models import Tutorial
from cotutorial.ops_bridge import render_tutorial_vars
from cotutorial.oqllm_bridge import get_template, select_best_template
from cotutorial.twinerd_executor import (
    BoundTabSession,
    TabScopeConfig,
    execute_twinerd_step,
    parse_twinerd_step_actions,
)

TEMPLATE_ID = "twinerd-lockerless-site-login"
ORIGIN = "https://panel.example.com"
VARS = {
    "origin": ORIGIN,
    "lockerless_entry": "panel-example",
    "username_selector": "#user",
    "password_selector": "#pass",
    "submit_selector": "button[type=submit]",
    "username_field": "username",
    "password_field": "password",
    "expected_url_contains": "/dashboard",
    "expected_text_contains": "Dashboard",
}


def _rendered_tutorial() -> Tutorial:
    template = get_template(TEMPLATE_ID)
    assert template is not None
    return render_tutorial_vars(Tutorial.from_dict(template), VARS)


def test_template_is_builtin_and_renders_all_placeholders():
    tut = _rendered_tutorial()
    assert tut.id == TEMPLATE_ID
    assert "{{" not in json.dumps(tut.to_dict(), ensure_ascii=False)
    assert tut.validate()


def test_template_is_selected_for_site_login_queries():
    chosen, score = select_best_template("zaloguj się do panelu przez twinerd z lockerless")
    assert chosen["id"] == TEMPLATE_ID
    assert score > 0


def test_rendered_actions_keep_lockerless_specs_and_scope():
    tut = _rendered_tutorial()
    by_id = {step.id: step for step in tut.steps}
    open_actions = parse_twinerd_step_actions(by_id["step-2-open-login-page"])
    assert open_actions[0] == {"action": "navigate", "url": ORIGIN, "wait_seconds": 1.0}
    fill_actions = parse_twinerd_step_actions(by_id["step-3-fill-lockerless-credentials"])
    assert [a["action"] for a in fill_actions] == ["fill", "fill"]
    for action, field in zip(fill_actions, ("username", "password")):
        assert action["lockerless"] == {
            "name": "panel-example",
            "origin": ORIGIN,
            "field": field,
        }
        assert "value" not in action


def test_fill_leases_secret_in_memory_and_never_echoes_it():
    tut = _rendered_tutorial()
    step = next(s for s in tut.steps if s.id == "step-3-fill-lockerless-credentials")
    seen: list[dict] = []

    def fake_cdp(ws_url, action, *, bound_host, timeout):
        seen.append(dict(action))
        return {
            "action": "fill",
            "status": "passed",
            "result": {"found": True, "value_length": len(action.get("value", "")), "redacted": True},
        }

    leases: list[dict] = []

    def fake_leaser(*, name, origin, field):
        leases.append({"name": name, "origin": origin, "field": field})
        return "s3cret-value"

    session = BoundTabSession(
        scope=TabScopeConfig(bound_url=f"{ORIGIN}/login", bound_host="panel.example.com"),
        display=":98",
        novnc_url="http://127.0.0.1:6098/vnc.html",
        cdp_port=9224,
        target_id="tab-1",
        ws_url="ws://127.0.0.1:9224/devtools/page/tab-1",
    )
    result = execute_twinerd_step(
        step,
        session=session,
        cdp_runner=fake_cdp,
        lockerless_leaser=fake_leaser,
    )
    assert result["status"] == "passed"
    assert [lease["field"] for lease in leases] == ["username", "password"]
    assert [a.get("value") for a in seen] == ["s3cret-value", "s3cret-value"]
    assert all(a.get("_source_lockerless") is True for a in seen)
    assert "s3cret-value" not in json.dumps(result, ensure_ascii=False)


def test_credential_origin_must_match_bound_tab():
    template = get_template(TEMPLATE_ID)
    assert template is not None
    tut = render_tutorial_vars(
        Tutorial.from_dict(template),
        {**VARS, "origin": "https://attacker.test"},
    )
    step = next(s for s in tut.steps if s.id == "step-3-fill-lockerless-credentials")
    session = BoundTabSession(
        scope=TabScopeConfig(bound_url=f"{ORIGIN}/login", bound_host="panel.example.com"),
        display=":98",
        novnc_url="http://127.0.0.1:6098/vnc.html",
        cdp_port=9224,
        target_id="tab-1",
        ws_url="ws://127.0.0.1:9224/devtools/page/tab-1",
    )
    result = execute_twinerd_step(
        step,
        session=session,
        cdp_runner=lambda *a, **k: pytest.fail("off-domain credential fill must not run"),
        lockerless_leaser=lambda **k: pytest.fail("off-domain lease must not run"),
    )
    assert result["status"] == "failed"
    assert result["error"] in {"tab_scope_violation", "TabScopeViolationError"}


def test_subpath_login_url_keeps_lockerless_origin_bare():
    template = get_template(TEMPLATE_ID)
    assert template is not None
    login_url = f"{ORIGIN}/myaccount/login/"
    tut = render_tutorial_vars(
        Tutorial.from_dict(template),
        {**VARS, "login_url": login_url},
    )
    by_id = {step.id: step for step in tut.steps}
    open_actions = parse_twinerd_step_actions(by_id["step-2-open-login-page"])
    assert open_actions[0] == {"action": "navigate", "url": login_url, "wait_seconds": 1.0}
    fill_actions = parse_twinerd_step_actions(by_id["step-3-fill-lockerless-credentials"])
    assert [a["lockerless"]["origin"] for a in fill_actions] == [ORIGIN, ORIGIN]


def test_double_quoted_css_selectors_are_json_escaped():
    template = get_template(TEMPLATE_ID)
    assert template is not None
    user_sel = 'input[name="LoginUserName"]'
    pass_sel = 'input[name="LoginPassword"]'
    submit_sel = 'button[data-testid="submit-login"]'
    tut = render_tutorial_vars(
        Tutorial.from_dict(template),
        {
            **VARS,
            "username_selector": user_sel,
            "password_selector": pass_sel,
            "submit_selector": submit_sel,
        },
    )
    by_id = {step.id: step for step in tut.steps}
    open_actions = parse_twinerd_step_actions(by_id["step-2-open-login-page"])
    assert open_actions[1]["selector"] == user_sel
    fill_actions = parse_twinerd_step_actions(by_id["step-3-fill-lockerless-credentials"])
    assert [a["selector"] for a in fill_actions] == [user_sel, pass_sel]
    submit_actions = parse_twinerd_step_actions(by_id["step-4-submit-and-verify"])
    assert submit_actions[0]["selector"] == submit_sel
