"""CoTutorial chat input must keep the same meaning on its scoped browser tab."""
import json

import pytest

from cotutorial.models import TutorialStep
from cotutorial.twinerd_executor import (
    BoundTabSession, TabScopeConfig, classify_read_step_actions,
    execute_twinerd_step, parse_twinerd_step_actions,
)

PROMPT = "Pokaż stan autonomii Subactor"
INPUT = {"uri": "browser://cdp/input", "payload": {"selector": ".pane-chat-in", "value": PROMPT}}
CLICK = {"uri": "browser://cdp/click", "payload": {"selector": ".pane-chat-btn.pri"}}


def step(*actions, kind="write"):
    return TutorialStep("send", "Send", "machine", kind, "Heyasa", actions=list(actions))


def run(*actions):
    session = BoundTabSession(
        scope=TabScopeConfig("https://chat.example.test/", "chat.example.test", transfer_session=False),
        display=":300", novnc_url="http://127.0.0.1:6100/", cdp_port=9200, target_id="test",
        ws_url="ws://127.0.0.1:9200/devtools/page/test",
    )
    calls = []

    def cdp(ws, action, *, bound_host, **options):
        assert ws == session.ws_url and bound_host == "chat.example.test"
        calls.append(action)
        return {"action": action["action"], "status": "passed"}

    return execute_twinerd_step(step(*actions), session=session, cdp_runner=cdp), calls


@pytest.mark.parametrize("uri", ["browser://cdp/input", "browser://cdp/page/input", "browser://cdp/page/input/"])
def test_uri_scoped_input_then_click(uri):
    action = {**INPUT, "uri": uri}
    result, calls = run(action, CLICK)
    assert result["status"] == "passed"
    assert calls == [{"action": "fill", **INPUT["payload"]}, {"action": "click", **CLICK["payload"]}]
    assert classify_read_step_actions(step(action, kind="read")) == ([], ["fill"])
    assert PROMPT not in json.dumps(result, ensure_ascii=False)
    assert INPUT["payload"] == {"selector": ".pane-chat-in", "value": PROMPT}


@pytest.mark.parametrize("payload", [
    None, [], ["unexpected"], {}, {"selector": "#chat"}, {"value": PROMPT},
    {"selector": "   ", "value": PROMPT}, {"selector": 12, "value": PROMPT},
    {"selector": "#chat", "value": None}, {"selector": "#chat", "value": [PROMPT]},
    {**INPUT["payload"], "action": "click"}, {**INPUT["payload"], "command": "other"},
    {**INPUT["payload"], "redacted": True}, {**INPUT["payload"], "lockerless": {}},
    *[{"selector": selector, "value": PROMPT} for selector in (
        "#password", "input[name=otp]", "#pw_input", "#api_key", "#API-KEY", "#hasło",
        "#private_key", "#secret", "#token", "#totp", "#2fa", "#passwd",
    )],
])
def test_invalid_or_sensitive_input_never_performs_any_action(payload):
    result, calls = run(CLICK, {**INPUT, "payload": payload})
    assert calls == [] and result["status"] == "failed"
    assert PROMPT not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("action", [
    {**INPUT, "action": "click"}, {**INPUT, "cmd": "other"},
    {**CLICK, "payload": {"action": "fill", **INPUT["payload"]}},
    {**INPUT, "uri": "browser://cdp/input?other=1"},
])
def test_conflicting_operation_cannot_override_uri(action):
    result, calls = run(CLICK, action)
    assert calls == [] and result["status"] == "failed"
    assert PROMPT not in json.dumps(result, ensure_ascii=False)


def test_alias_does_not_convert_an_unrelated_input_action():
    assert parse_twinerd_step_actions(step({"action": "input"})) == [{"action": "input"}]
    assert parse_twinerd_step_actions(step({"uri": "twinerd://input"})) == [{"action": "input"}]
    assert parse_twinerd_step_actions(step(CLICK)) == [{"action": "click", **CLICK["payload"]}]
