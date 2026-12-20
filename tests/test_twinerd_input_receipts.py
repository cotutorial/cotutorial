"""Match the Twinerd RPC reply against the keyboard input sent to that target."""
import json

import pytest

from cotutorial.models import TutorialStep
from cotutorial.surface_executor import encode_surface_action, execute_surface_step

TEXT = "Cześć ąćź 123"
TYPE = {"action": "text_insert", "text": TEXT}
RETURN = {"action": "keyboard_press", "key": "Return"}


def reply(tool, message):
    # Both the raw MCP result and the views returned by TwinerdMcpClient.call_tool.
    return {
        "tool": tool, "data": message, "texts": [message], "images": [], "isError": False,
        "structuredContent": {"result": message}, "content": [{"type": "text", "text": message}],
    }


class Client:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def call_tool(self, name, args):
        self.calls.append((name, dict(args)))
        if name == "targets_list":
            return {"data": [{"target_id": "lab", "display": ":300"}]}
        return next(self.responses)


def run(client, *actions, surface="gui"):
    step = TutorialStep("send", "Send text", "machine", "write", "",
                        bang_commands=[encode_surface_action(surface, a) for a in actions])
    return execute_surface_step(step, env="twinerd", env_target="lab", mcp_client=client)


@pytest.mark.parametrize("surface", ["gui", "tui"])
def test_real_unicode_input_and_key_receipts_advance_one_step_each(surface):
    client = Client(reply("text_insert", "Inserted text (13 chars)"),
                    reply("keyboard_press", "Pressed key 'Return'"))
    typing = TYPE if surface == "gui" else {**TYPE, "action": "terminal_type"}
    result = run(client, typing, RETURN, surface=surface)
    assert result["status"] == "passed"
    assert client.calls == [
        ("targets_list", {}), ("text_insert", {"target_id": "lab", "text": TEXT}),
        ("targets_list", {}), ("keyboard_press", {"target_id": "lab", "key": "Return"}),
    ]
    assert [a["outcome"] for a in result["actions"]] == ["success", "success"]
    assert TEXT not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("surface", ["gui", "tui"])
def test_explicit_legacy_combo_is_sent_as_a_key(surface):
    client = Client(reply("keyboard_press", "Pressed key 'ctrl+u'"))
    result = run(client, {"action": "keyboard_press", "combo": "ctrl+u"}, surface=surface)
    assert result["status"] == "passed"
    assert client.calls[-1] == ("keyboard_press", {"target_id": "lab", "key": "ctrl+u"})


@pytest.mark.parametrize("fields", [{}, {"key": ""}, {"key": " "}, {"combo": False},
                                     {"key": "Escape", "combo": "Return"}])
@pytest.mark.parametrize("surface", ["gui", "tui"])
def test_missing_or_conflicting_key_never_sends_return(fields, surface):
    client = Client(reply("keyboard_press", "Pressed key 'Return'"))
    result = run(client, {"action": "keyboard_press", **fields}, surface=surface)
    assert result["status"] == "failed"
    assert all(name != "keyboard_press" for name, _ in client.calls)


@pytest.mark.parametrize("message", [
    "Inserted text (12 chars)", "Inserted text (18 chars)", "Inserted text (13 chars) ignored",
    "Pressed key 'Return'", "INSERTED TEXT (13 CHARS)", "Inserted text (13 chars)\nfailed",
])
def test_unconfirmed_text_stops_before_enter(message):
    client = Client(reply("text_insert", message))
    result = run(client, TYPE, RETURN)
    assert result["status"] == "failed" and len(client.calls) == 2


@pytest.mark.parametrize("change", [
    {"isError": True}, {"isError": 0}, {"error": "failed"}, {"status": "denied"},
    {"tool": "keyboard_press"}, {"content": []}, {"texts": ["private-value"]}, {"data": "private-value"},
    {"structuredContent": {"result": "Inserted text (13 chars)", "ok": False}},
    {"content": [{"type": "text", "text": "Inserted text (13 chars)"}, {"type": "text", "text": "denied"}]},
    {"images": [{"data": "private-value"}]}, {"other": "unknown"},
])
def test_ambiguous_or_contradictory_evidence_cannot_authorize_enter(change):
    client = Client({**reply("text_insert", "Inserted text (13 chars)"), **change})
    result = run(client, TYPE, RETURN)
    assert result["status"] == "failed" and len(client.calls) == 2
    assert "private-value" not in json.dumps(result)


def test_wrong_key_response_and_bare_strings_are_not_success():
    for evidence in (reply("keyboard_press", "Pressed key 'Escape'"),
                     {"data": "Pressed key 'Return'", "isError": False}, "Pressed key 'Return'"):
        result = run(Client(evidence), RETURN)
        assert result["status"] == "failed"


def test_input_acknowledgement_is_not_a_postcondition():
    client = Client(reply("text_insert", "Inserted text (13 chars)"))
    result = run(client, {**TYPE, "expect_text": "new receipt"}, RETURN)
    assert result["actions"][0]["outcome"] == "expectation_failed"
    assert len(client.calls) == 2


@pytest.mark.parametrize("name", ["terminal_typ", "keyboard_pres", "unknown", "tmux_capture"])
def test_unrecognized_twinerd_terminal_action_cannot_turn_into_input(name):
    client = Client(reply("text_insert", "Inserted text (13 chars)"),
                    reply("keyboard_press", "Pressed key 'Return'"))
    result = run(client, {**TYPE, "action": name}, RETURN, surface="tui")
    assert result["status"] == "failed"
    assert not client.calls
    assert TEXT not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("surface", ["gui", "tui"])
@pytest.mark.parametrize("text", ["", None, 123, ["private-value"], {"key": "Return"}])
def test_missing_or_malformed_text_is_not_dispatched(surface, text):
    client = Client({"data": {"ok": True}}, {"data": {"ok": True}})
    result = run(client, {**TYPE, "text": text}, RETURN, surface=surface)
    assert result["status"] == "failed"
    assert all(name == "targets_list" for name, _ in client.calls)
    assert "private-value" not in json.dumps(result)
