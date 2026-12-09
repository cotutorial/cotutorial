"""Per-device OQLLM binding: Lockerless entry check, scoped service token, vault POST, cleanup (no network)."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from cotutorial import oqllm_bind as ob

FAKE_KEY = "k-test"
SVC = "lk_svc_" + "a1b2c3d4e5f6a7b8c9d0e1f2"


def _runner(entry_present: bool = True, fields: list[str] | None = None):
    calls: list[list[str]] = []

    def run(argv):
        calls.append(list(argv))
        if argv[1] == "list":
            secrets = [{"name": ob.device_entry("jetson-867e"), "fields": fields if fields is not None else ["token"]}] if entry_present else [{"name": "other", "fields": ["token"]}]
            return 0, json.dumps({"ok": True, "secrets": secrets})
        if argv[1] == "token":
            return 0, json.dumps({"ok": True, "token": SVC, "id": 21})
        if argv[1] == "tokens":
            return 0, json.dumps({"tokens": [
                {"id": 8, "label": "oqllm-tellmesh-oqllm-jetson-867e"},
                {"id": 21, "label": "oqllm-tellmesh-oqllm-jetson-867e"},
                {"id": 9, "label": "oqllm-tellmesh-oqllm-cli"},
            ]})
        if argv[1] == "revoke-token":
            return 0, json.dumps({"ok": True})
        return 1, ""

    return run, calls


def test_connect_url_is_device_mode_and_never_returns_to_oqllm() -> None:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(ob.device_connect_url("jetson-867e")).query)
    assert q["device"] == ["jetson-867e"] and q["scope"] == ["control"] and q["ttl"] == ["24h"]
    assert q["target_mode"] == ["device"] and q["save_to"] == ["lockerless"]
    assert q["lockerless_entry"] == ["tellmesh-oqllm-jetson-867e"] and q["grant_pregrant"] == ["1"]
    assert "return_to" not in q and "portal" not in q
    with pytest.raises(ValueError):
        ob.device_connect_url("../etc")


def test_missing_entry_returns_the_link_and_creates_no_token() -> None:
    run, calls = _runner(entry_present=False)
    result = ob.bind_device("jetson-867e", api_key=FAKE_KEY, runner=run, fetch=lambda *a: (_ for _ in ()).throw(AssertionError("no request expected")))
    assert result["state"] == "entry_missing" and result["connect_url"].startswith("https://tellmesh.com/login/connect.html?")
    assert [c[1] for c in calls] == ["list"]
    assert ob.bind_device("jetson-867e", api_key=FAKE_KEY, runner=_runner(fields=["password"])[0], fetch=lambda *a: (500, ""))["state"] == "entry_missing"


def test_bind_registers_the_per_device_purpose_and_revokes_older_tokens() -> None:
    run, calls = _runner()
    sent: list[dict] = []

    def fetch(method, url, headers, body, timeout):
        assert method == "POST" and url == "https://api.example/v1/mesh/?action=vault" and headers["X-API-Key"] == FAKE_KEY
        sent.append(json.loads(body))
        return 200, json.dumps({"ok": True, "binding": {"purpose": "tellmesh_cli.jetson-867e", "entry_name": "tellmesh-oqllm-jetson-867e", "field_name": "token", "token_prefix": "lk_svc_a1b2c3"}, "lease_verified": True})

    result = ob.bind_device("jetson-867e", api_base="https://api.example", api_key=FAKE_KEY, runner=run, fetch=fetch)
    assert result["state"] == "bound" and result["lease_verified"] is True and result["revoked_old_tokens"] == [8]
    assert sent[0]["purpose"] == "tellmesh_cli.jetson-867e" and sent[0]["entry_name"] == "tellmesh-oqllm-jetson-867e" and sent[0]["verify"] is True
    assert ["lockerless", "token", "--label", "oqllm-tellmesh-oqllm-jetson-867e", "--entries", "tellmesh-oqllm-jetson-867e", "--days", "90"] in calls
    assert ["lockerless", "revoke-token", "--id", "8"] in calls and ["lockerless", "revoke-token", "--id", "21"] not in calls
    assert ["lockerless", "revoke-token", "--id", "9"] not in calls  # another entry's token is never touched
    assert SVC not in json.dumps(result)  # the service token is never returned


def test_rejected_binding_revokes_the_token_that_never_reached_oqllm() -> None:
    run, calls = _runner()
    result = ob.bind_device("jetson-867e", api_key=FAKE_KEY, runner=run, fetch=lambda *a: (502, json.dumps({"message": "Lockerless lease failed (HTTP 403)."})))
    assert result["state"] == "error" and "403" in result["reason"]
    assert ["lockerless", "revoke-token", "--id", "21"] in calls
    assert SVC not in json.dumps(result)


def test_invalid_device_ids_are_rejected_before_any_effect() -> None:
    run, calls = _runner()
    for bad in ("", "Jetson 1", "../x", "a" * 41):
        with pytest.raises(ValueError):
            ob.bind_device(bad, api_key=FAKE_KEY, runner=run)
    assert calls == []
