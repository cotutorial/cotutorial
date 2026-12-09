"""Form-only cotutorial human input: operator supplies OTP/code without entering the VM (ticket-038)."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

from cotutorial.workspace_server import (
    WorkspaceAppState,
    create_workspace_server,
    dispatch_workspace_request,
    render_human_input_html,
    store_human_input,
)


def test_form_only_html_has_no_vnc_and_shows_vault_metadata():
    doc = render_human_input_html(
        csrf_token="csrf-test",
        title="CometAPI email code",
        vault_name="cometapi-email-code",
        origin="https://www.cometapi.com",
        field="token",
        kind="otp",
    )
    assert "<iframe" not in doc.lower()
    assert "CometAPI email code" in doc
    assert "cometapi-email-code" in doc
    assert "https://www.cometapi.com" in doc
    assert "Send to Lockerless" in doc


def test_form_only_server_serves_form_and_accepts_human_input():
    srv = create_workspace_server(
        port=0,
        form_only=True,
        form_title="CometAPI email code",
        vault_name="cometapi-email-code",
        vault_origin="https://www.cometapi.com",
        vault_field="token",
        form_kind="otp",
    )
    state: WorkspaceAppState = srv.workspace_state
    try:
        code, ctype, raw = dispatch_workspace_request(state, "GET", "/")
        assert code == 200 and ctype.startswith("text/html")
        assert b"<iframe" not in raw.lower()
        assert b"cometapi-email-code" in raw

        with patch("cotutorial.workspace_server.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            body = {
                "secret_value": "123456",
                "name": "cometapi-email-code",
                "origin": "https://www.cometapi.com",
                "field": "token",
            }
            code, ctype, raw = dispatch_workspace_request(state, "POST", "/local/human-input", body, state.csrf_token)
        assert code == 200, raw
        payload = json.loads(raw)
        assert payload["ok"] is True and payload["name"] == "cometapi-email-code"
        assert "123456" not in raw.decode()
        cmd = run.call_args.args[0]
        assert cmd[:3] == [cmd[0], "put", "--name"]
        assert "--value-stdin" in cmd
        assert run.call_args.kwargs["input"].strip() == "123456"
    finally:
        srv.server_close()


def test_form_only_requires_csrf_and_valid_origin():
    state = WorkspaceAppState(
        form_only=True, vault_name="cometapi-email-code", vault_origin="https://www.cometapi.com"
    )
    code, _, _ = dispatch_workspace_request(state, "POST", "/local/human-input", {"secret_value": "1"}, "")
    assert code == 403
    code, _, raw = dispatch_workspace_request(
        state, "POST", "/local/human-input",
        {"secret_value": "1", "origin": "http://evil.example"}, state.csrf_token,
    )
    assert code == 400
    assert b"invalid_request" in raw


def test_store_human_input_never_echoes_secret():
    with patch("cotutorial.workspace_server.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        res = store_human_input(
            name="cometapi-email-code", origin="https://www.cometapi.com",
            field="token", secret_value="987654",
        )
    assert res["ok"] is True and res["stored"] is True
    assert "987654" not in json.dumps(res)
