"""OQLLM model probe: classification, one-click approval URLs and sequential probing (no network)."""

from __future__ import annotations

import json
import urllib.parse

FAKE_KEY = "k-test"

from cotutorial import oqllm_probe as op


def _resp(status: int, body: dict | str) -> tuple[int, str]:
    return status, body if isinstance(body, str) else json.dumps(body)


def test_classify_known_states() -> None:
    ok = op.classify(200, json.dumps({"choices": [{"message": {"content": " OK \n"}}]}))
    assert ok == {"state": "available", "reason": "OK"}
    emb = op.classify(200, json.dumps({"data": [{"embedding": [0.1, 0.2, 0.3]}]}), kind="embed")
    assert emb["state"] == "available" and "dim=3" in emb["reason"]
    pg = op.classify(403, json.dumps({"error": "tellmesh_pregrant_required", "device_id": "linux-711b", "operation_uri": "proc://device/linux-711b/llm/chat/v1", "request_id": "dec_1"}))
    assert pg["state"] == "needs_pregrant" and pg["request_id"] == "dec_1"
    assert op.classify(403, json.dumps({"message": "Model 'x' is not shared with your account."}))["state"] == "not_shared"
    dd = op.classify(502, json.dumps({"error": "tellmesh_dispatch_failed", "tellmesh_status": 403, "device_id": "jetson-867e"}))
    assert dd["state"] == "dispatch_denied" and dd["device_id"] == "jetson-867e" and "scope=control" in dd["reason"]
    assert pg["standing_grant_url"] is None
    pg2 = op.classify(403, json.dumps({"error": "tellmesh_pregrant_required", "standing_grant_url": "https://tellmesh.com/login/permissions.html?x=1"}))
    assert pg2["standing_grant_url"].endswith("x=1")
    assert op.classify(404, "<html>")["state"] == "endpoint_missing"
    assert op.classify(500, "")["state"] == "server_error"
    assert op.classify(None, "TimeoutError: slow")["state"] == "error"


def test_approval_urls_are_one_click_and_secret_free() -> None:
    pre = op.approval_url({"state": "needs_pregrant", "operation_uri": "proc://device/linux-711b/twinerd/llm-chat/v1"})
    parsed = urllib.parse.urlparse(pre)
    q = urllib.parse.parse_qs(parsed.query)
    assert parsed.netloc == "tellmesh.com" and parsed.path == "/login/permissions.html"
    assert q["pregrant_uri"] == ["proc://device/linux-711b/twinerd/*"]
    assert q["pregrant_principal"] == ["portal:user-oqllm-com"]

    con = op.approval_url({"state": "dispatch_denied", "device_id": "linux-711b"})
    q = urllib.parse.parse_qs(urllib.parse.urlparse(con).query)
    assert q["scope"] == ["control"] and q["ttl"] == ["24h"] and q["device"] == ["linux-711b"]
    assert q["auto_connect"] == ["1"] and q["save_to"] == ["lockerless"]
    assert "hsc_" not in con and "lk_svc_" not in con

    agy = op.approval_url({"state": "dispatch_denied", "device_id": "linux-711b"}, model="twinerd/linux-711b/agy")
    assert urllib.parse.parse_qs(urllib.parse.urlparse(agy).query)["group"] == ["twinerd"]
    # another device gets a device-mode link that keeps the token in Lockerless and never returns to OQLLM,
    # so it cannot overwrite the shared tellmesh_cli binding of the primary device
    other_dev = op.approval_url({"state": "dispatch_denied", "device_id": "jetson-867e"})
    oq = urllib.parse.parse_qs(urllib.parse.urlparse(other_dev).query)
    assert oq["device"] == ["jetson-867e"] and oq["scope"] == ["control"] and oq["target_mode"] == ["device"]
    assert oq["lockerless_entry"] == ["tellmesh-oqllm-jetson-867e"] and "return_to" not in oq and "portal" not in oq
    assert op.approval_url({"state": "needs_pregrant", "device_id": "jetson-867e", "operation_uri": "proc://device/jetson-867e/llm/chat/v1"}).startswith("https://tellmesh.com/login/permissions.html?")
    relay = "https://tellmesh.com/login/permissions.html?pregrant_uri=proc%3A%2F%2Fdevice%2Flinux-711b%2Ftwinerd%2F%2A&pregrant_principal=cli%3Acli_0a1b2c3d&pregrant_kind=device&pregrant_effect=read&pregrant_ttl=86400"
    assert op.approval_url({"state": "needs_pregrant", "device_id": "linux-711b", "standing_grant_url": relay}) == relay
    # a link pointing anywhere else is ignored in favour of the locally built one
    other = op.approval_url({"state": "needs_pregrant", "device_id": "linux-711b", "standing_grant_url": "https://evil.example/x"})
    assert other.startswith("https://tellmesh.com/login/permissions.html?")
    assert op.approval_url({"state": "not_shared", "device_id": "ssh-minis"}) == ""
    assert op.approval_url({"state": "available"}) == ""


def test_probe_models_is_sequential_and_reports_cold_and_warm(monkeypatch) -> None:
    monkeypatch.setenv("OQLLM_API_KEY", FAKE_KEY)
    calls: list[str] = []

    def fetch(method, url, headers, body, timeout):
        assert headers["X-API-Key"] == FAKE_KEY
        if url.endswith("/v1/models"):
            return _resp(200, {"data": [
                {"id": "poa/v1", "owned_by": "heyasa"},
                {"id": "d1:3b", "owned_by": "tellmesh:linux-711b"},
                {"id": "nomic-embed-text:latest", "owned_by": "tellmesh:linux-711b"},
            ]})
        model = json.loads(body)["model"]
        calls.append(f"{url.rsplit('/', 1)[-1]}:{model}")
        if model == "poa/v1":
            return _resp(200, {"choices": [{"message": {"content": "OK"}}]})
        if model == "d1:3b":
            return _resp(403, {"error": "tellmesh_pregrant_required", "device_id": "linux-711b", "operation_uri": "proc://device/linux-711b/llm/chat/v1"})
        return _resp(404, "<html>")

    rows = op.probe_models(api_base="https://api.example", fetch=fetch)
    by_model = {r["model"]: r for r in rows}
    assert by_model["poa/v1"]["state"] == "available" and by_model["poa/v1"]["warm_sec"] is not None
    assert by_model["d1:3b"]["state"] == "needs_pregrant" and by_model["d1:3b"]["warm_sec"] is None
    assert by_model["d1:3b"]["approve_url"].startswith("https://tellmesh.com/login/permissions.html?")
    assert by_model["nomic-embed-text:latest"]["state"] == "endpoint_missing"
    # an available model is called twice (cold, warm); a blocked one only once; embeddings use /v1/embeddings
    assert calls == ["completions:poa/v1", "completions:poa/v1", "completions:d1:3b", "embeddings:nomic-embed-text:latest"]

    table = op.format_table(rows)
    assert "poa/v1" in table and "tak" in table and "[needs_pregrant]" in table
    assert any(line.startswith("!https://tellmesh.com/login/permissions.html") for line in table.splitlines())


def test_device_filter_and_report_only_exit_code(monkeypatch, capsys) -> None:
    def fetch(method, url, headers, body, timeout):
        if url.endswith("/v1/models"):
            return _resp(200, {"data": [{"id": "poa/v1", "owned_by": "heyasa"}, {"id": "bielik:latest", "owned_by": "tellmesh:jetson-867e"}]})
        return _resp(502, {"error": "tellmesh_dispatch_failed", "tellmesh_status": 403, "device_id": "jetson-867e"})

    monkeypatch.setenv("OQLLM_API_KEY", FAKE_KEY)
    rows = op.probe_models(device="jetson-867e", api_base="https://api.example", fetch=fetch)
    assert [r["model"] for r in rows] == ["bielik:latest"]
    assert rows[0]["state"] == "dispatch_denied" and "lockerless_entry=tellmesh-oqllm-jetson-867e" in rows[0]["approve_url"]
    assert "oqllm_bind --device jetson-867e" in rows[0]["reason"]

    monkeypatch.setattr(op, "probe_models", lambda *a, **k: rows)
    assert op.main(["--report-only"]) == 0
    assert op.main([]) == 2
    capsys.readouterr()


def test_slow_and_device_error_are_classified() -> None:
    slow = op.classify(504, json.dumps({"error": "tellmesh_timeout", "command_id": "cmd_1", "device_id": "linux-711b"}))
    assert slow["state"] == "slow" and slow["command_id"] == "cmd_1"
    dev = op.classify(502, json.dumps({"error": "tellmesh_device_error", "command_id": "cmd_2", "detail": "proc_call x failed: rc=1 TimeoutError: timed out"}))
    assert dev["state"] == "device_error" and "TimeoutError" in dev["reason"] and dev["command_id"] == "cmd_2"


def test_probe_resumes_a_slow_command_by_id_without_resending_it_as_new(monkeypatch) -> None:
    monkeypatch.setenv("OQLLM_API_KEY", FAKE_KEY)
    bodies: list[dict] = []
    pending = {"left": 2}

    def fetch(method, url, headers, body, timeout):
        if url.endswith("/v1/models"):
            return _resp(200, {"data": [{"id": "nvidia-coding:9b", "owned_by": "tellmesh:linux-711b"}]})
        sent = json.loads(body)
        bodies.append(sent)
        if pending["left"] > 0:
            pending["left"] -= 1
            return _resp(504, {"error": "tellmesh_timeout", "command_id": "cmd_slow1", "device_id": "linux-711b"})
        return _resp(200, {"choices": [{"message": {"content": "OK"}}]})

    rows = op.probe_models(api_base="https://api.example", fetch=fetch)
    row = rows[0]
    assert row["state"] == "available" and row["resumed"] == 2
    # the first request is the plain prompt; the resumed ones add the command id (and only that)
    assert "command_id" not in bodies[0] and bodies[1]["command_id"] == "cmd_slow1" and bodies[2]["command_id"] == "cmd_slow1"
    assert {k: v for k, v in bodies[1].items() if k != "command_id"} == bodies[0]
    assert len(bodies) == 4  # 3 cold attempts (2 resumed) + 1 warm


def test_probe_gives_up_after_the_resume_budget(monkeypatch) -> None:
    monkeypatch.setenv("OQLLM_API_KEY", FAKE_KEY)
    calls = {"n": 0}

    def fetch(method, url, headers, body, timeout):
        if url.endswith("/v1/models"):
            return _resp(200, {"data": [{"id": "big:9b", "owned_by": "tellmesh:linux-711b"}]})
        calls["n"] += 1
        return _resp(504, {"error": "tellmesh_timeout", "command_id": "cmd_never", "device_id": "linux-711b"})

    rows = op.probe_models(api_base="https://api.example", resume_attempts=2, fetch=fetch)
    assert rows[0]["state"] == "slow" and rows[0]["resumed"] == 2 and calls["n"] == 3
    assert "(wznowiono 2x)" in op.format_table(rows)
    rows0 = op.probe_models(api_base="https://api.example", resume_attempts=0, fetch=fetch)
    assert rows0[0]["resumed"] == 0
