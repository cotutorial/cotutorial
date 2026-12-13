"""Unit tests for one-step TellMesh + url.twinerd.com browser tab session sharing and `cotutorial access`."""

from __future__ import annotations

import io
import json
import subprocess
from unittest.mock import patch

import pytest

from cotutorial.cli import main as cli_main
from cotutorial.tab_share import (
    assert_secret_free_payload,
    list_shared_tab_sessions,
    normalize_allowed_users,
    normalize_scope_uri,
    revoke_shared_tab_session,
    run_lockerless_access,
    sanitize_target_url,
    share_browser_tab_session,
    store_tab_session_in_lockerless,
)
from cotutorial.workspace_server import WorkspaceAppState, dispatch_workspace_request, render_workspace_html


def _fake_urlopen_factory(response_payload: dict, *, status: int = 200):
    captured: list[dict] = []

    class _Resp:
        def __init__(self, body_bytes: bytes, code: int) -> None:
            self._body = body_bytes
            self.status = code

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> "_Resp":
            return self

        def __exit__(self, *_args) -> None:
            return None

    def _opener(req, timeout=12.0):
        raw_body = req.data.decode("utf-8") if req.data else None
        captured.append(
            {
                "url": req.full_url,
                "method": req.get_method(),
                "headers": {k.lower(): v for k, v in req.header_items()},
                "body": json.loads(raw_body) if raw_body else None,
            }
        )
        return _Resp(json.dumps(response_payload).encode("utf-8"), status)

    return _opener, captured


def test_scope_users_and_url_validation():
    assert normalize_scope_uri("twinerd.com/heyasa/subactor-ops") == "scope://twinerd.com/heyasa/subactor-ops"
    assert (
        normalize_scope_uri("scope://twinerd.com/heyasa/subactor-ops/ws1/alice")
        == "scope://twinerd.com/heyasa/subactor-ops/ws1/alice"
    )
    with pytest.raises(ValueError):
        normalize_scope_uri("twinerd.com/only-two")
    with pytest.raises(ValueError):
        normalize_scope_uri("localhost/org/proj")

    assert normalize_allowed_users("Alice@Example.com, pa_" + "a" * 24 + " ; alice@example.com") == [
        "alice@example.com",
        "pa_" + "a" * 24,
    ]
    with pytest.raises(ValueError):
        normalize_allowed_users("*")
    with pytest.raises(ValueError):
        normalize_allowed_users(["alice@example.com", "*@example.com"])

    clean = sanitize_target_url(
        "https://front-cloudpanel.ionos.com/corevps/servers/abc/console?ionospanelid=xyz&view=vnc#frag"
    )
    assert clean == "https://front-cloudpanel.ionos.com/corevps/servers/abc/console?view=vnc"
    with pytest.raises(ValueError):
        sanitize_target_url("http://insecure.example/panel")


def test_secret_free_payload_assertion():
    assert_secret_free_payload({"title": "IONOS Console", "lockerless_ref": {"entry": "tab-session-ionos"}})
    with pytest.raises(ValueError, match="SCOPE-SECRET-001"):
        assert_secret_free_payload({"cookies": "session=xyz"})
    with pytest.raises(ValueError, match="SCOPE-SECRET-001"):
        assert_secret_free_payload({"title": "bad " + "pa_at_" + "deadbeef"})


def test_store_tab_session_in_lockerless_uses_stdin_and_redacts_output():
    bundle = {
        "cookies": [{"name": "JSESSIONID", "value": "TOP_SECRET_COOKIE_VAL", "domain": ".ionos.com", "path": "/"}],
        "cookie_hosts": [".ionos.com"],
        "session_storage": {"https://front-cloudpanel.ionos.com": {"navState": "SECRET_NAV"}},
        "fallback_panel_url": None,
    }
    calls: list[dict] = []

    def _runner(cmd, **kwargs):
        calls.append({"cmd": cmd, "input": kwargs.get("input")})
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":true}\n', stderr="")

    with patch("cotutorial.tab_share._extract_firefox_session_bundle", return_value=bundle):
        res = store_tab_session_in_lockerless(
            "https://front-cloudpanel.ionos.com/corevps/servers/abc/console",
            browser="firefox",
            subprocess_runner=_runner,
        )

    assert res["stored"] is True
    assert res["cookies_count"] == 1
    assert res["storage_origins"] == ["https://front-cloudpanel.ionos.com"]
    assert res["lockerless_ref"] == {
        "entry": "tab-session-front-cloudpanel.ionos.com",
        "origin": "https://front-cloudpanel.ionos.com",
        "field": "session_bundle",
    }
    serialized = json.dumps(res)
    assert "TOP_SECRET_COOKIE_VAL" not in serialized
    assert "SECRET_NAV" not in serialized
    assert calls[0]["cmd"][1:3] == ["put", "--name"]
    assert "--value-stdin" in calls[0]["cmd"]
    assert "TOP_SECRET_COOKIE_VAL" in str(calls[0]["input"])


def test_share_browser_tab_session_dry_run_and_live_create():
    snap = {
        "tabs": [
            {
                "browser": "firefox",
                "title": "IONOS Remotekonsole",
                "url": "https://front-cloudpanel.ionos.com/corevps/servers/abc/console?token=LEAK",
            }
        ],
        "browsers": [{"browser": "firefox", "tab_count": 1}],
        "tabs_by_browser": {"firefox": []},
    }
    bundle = {
        "cookies": [{"name": "sid", "value": "RAW_COOKIE_NEVER_TELLMESH", "domain": ".ionos.com", "path": "/"}],
        "cookie_hosts": [".ionos.com"],
        "session_storage": {},
        "fallback_panel_url": None,
    }
    live_disp = {"display": ":100", "novnc_url": "http://127.0.0.1:32869/vnc.html?autoconnect=true&resize=scale"}
    mock_bearer = "mock-op-" + "b" * 16

    with (
        patch("cotutorial.tab_share.list_recent_browser_tabs", return_value=snap),
        patch("cotutorial.tab_share._extract_firefox_session_bundle", return_value=bundle),
        patch("cotutorial.tab_share.resolve_live_twinerd_display", return_value=live_disp),
        patch("cotutorial.tab_share._resolve_tab_sessions_auth", return_value=("https://tellmesh.com", mock_bearer, "tom@example.com")),
    ):
        dry = share_browser_tab_session(
            scope="twinerd.com/heyasa/subactor-ops",
            allowed_users="alice@example.com",
            dry_run=True,
        )
        assert dry["status"] == "dry_run"
        assert dry["target_url"] == "https://front-cloudpanel.ionos.com/corevps/servers/abc/console"
        assert dry["tellmesh_payload"]["twinerd_ref"]["display"] == ":100"
        assert dry["tellmesh_payload"]["lockerless_ref"]["entry"] == "tab-session-front-cloudpanel.ionos.com"
        assert "RAW_COOKIE_NEVER_TELLMESH" not in json.dumps(dry)

        opener, reqs = _fake_urlopen_factory(
            {
                "ok": True,
                "item": {
                    "share_id": "tbs_0123456789abcdef01234567",
                    "url_twinerd": "https://url.twinerd.com/s/tbs_0123456789abcdef01234567",
                    "twinerd_portal_url": "https://twinerd.com/portal/?tab=sessions&share=tbs_0123456789abcdef01234567",
                    "scope_uri": "scope://twinerd.com/heyasa/subactor-ops",
                    "allowed_users": ["alice@example.com"],
                },
            }
        )

        def _lk_runner(cmd, **_kwargs):
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":true}\n', stderr="")

        live = share_browser_tab_session(
            scope="twinerd.com/heyasa/subactor-ops",
            allowed_users=["alice@example.com"],
            access_level="interactive",
            subprocess_runner=_lk_runner,
            opener=opener,
        )

    assert live["status"] == "shared"
    assert live["url_twinerd"] == "https://url.twinerd.com/s/tbs_0123456789abcdef01234567"
    assert reqs[0]["headers"]["x-tellmesh-tab-sessions"] == "1"
    assert reqs[0]["headers"]["x-tellmesh-acting-user"] == "tom@example.com"
    assert "RAW_COOKIE_NEVER_TELLMESH" not in json.dumps(reqs[0]["body"])


def test_list_and_revoke_tab_sessions():
    mock_bearer = "mock-op-" + "c" * 16
    opener_list, reqs_list = _fake_urlopen_factory({"ok": True, "items": [{"share_id": "tbs_0123456789abcdef"}]})
    opener_rev, reqs_rev = _fake_urlopen_factory({"ok": True, "item": {"share_id": "tbs_0123456789abcdef", "status": "revoked"}})
    with patch("cotutorial.tab_share._resolve_tab_sessions_auth", return_value=("https://tellmesh.com", mock_bearer, "tom@example.com")):
        res_l = list_shared_tab_sessions(scope="twinerd.com/heyasa/subactor-ops", opener=opener_list)
        res_r = revoke_shared_tab_session("tbs_0123456789abcdef", opener=opener_rev)
    assert res_l["status"] == "ok" and "action=list" in reqs_list[0]["url"]
    assert res_r["status"] == "revoked" and reqs_rev[0]["body"] == {"share_id": "tbs_0123456789abcdef"}


def test_cli_share_tab_dry_run_and_access_alias(capsys):
    mock_bearer = "mock-op-" + "d" * 16
    with (
        patch("cotutorial.tab_share._extract_firefox_session_bundle", return_value={"cookies": [], "cookie_hosts": [], "session_storage": {}, "fallback_panel_url": None}),
        patch("cotutorial.tab_share.resolve_live_twinerd_display", return_value={"display": ":100"}),
        patch("cotutorial.tab_share._resolve_tab_sessions_auth", return_value=("https://tellmesh.com", mock_bearer, "")),
    ):
        rc = cli_main(
            [
                "twinerd",
                "share-tab",
                "--url",
                "https://front-cloudpanel.ionos.com/corevps/servers/abc/console",
                "--scope",
                "twinerd.com/heyasa/subactor-ops",
                "--users",
                "alice@example.com",
                "--no-store-session",
                "--dry-run",
                "--json",
            ]
        )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "dry_run"

    def _runner(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout='{"entries":[]}\n', stderr="")

    with patch("cotutorial.tab_share.shutil.which", return_value="/usr/local/bin/lockerless"):
        acc = run_lockerless_access(["subactor", "--json"], subprocess_runner=_runner)
    assert acc["returncode"] == 0 and "entries" in acc["stdout"]

    with patch("cotutorial.cli.run_lockerless_access", return_value={"status": "ok", "returncode": 0, "stdout": "| # | Name |\n", "stderr": ""}) as m_acc:
        rc2 = cli_main(["access", "subactor", "--markdown"])
    assert rc2 == 0
    m_acc.assert_called_once_with(["subactor", "--markdown"])


def test_workspace_share_tab_endpoint_and_html():
    doc = render_workspace_html(csrf_token="csrf-tok", vm_name="default", novnc_url="http://127.0.0.1:32869/vnc.html")
    assert "shareSelectedTab()" in doc
    assert "/local/share-tab" in doc or "share-scope" in doc

    state = WorkspaceAppState(vm_name="default", novnc_url="http://127.0.0.1:32869/vnc.html?autoconnect=true")
    code_unauth, _, _ = dispatch_workspace_request(state, "POST", "/local/share-tab", {}, "")
    assert code_unauth == 403

    with patch(
        "cotutorial.workspace_server.share_browser_tab_session",
        return_value={
            "schema": "cotutorial.tab-share/v1",
            "status": "shared",
            "share_id": "tbs_0123456789abcdef01234567",
            "url_twinerd": "https://url.twinerd.com/s/tbs_0123456789abcdef01234567",
        },
    ):
        code_ok, _, raw = dispatch_workspace_request(
            state,
            "POST",
            "/local/share-tab",
            {
                "url": "https://front-cloudpanel.ionos.com/corevps/servers/abc/console",
                "scope": "twinerd.com/heyasa/subactor-ops",
                "allowed_users": "alice@example.com",
            },
            state.csrf_token,
        )
    assert code_ok == 200
    assert json.loads(raw)["url_twinerd"] == "https://url.twinerd.com/s/tbs_0123456789abcdef01234567"
