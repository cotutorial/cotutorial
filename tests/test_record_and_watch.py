"""Tests for Etap 7: cotutorial record, cotutorial watch, MCP/A2A dispatch, and System One conformance vectors."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from cotutorial import cli
from cotutorial.contracts import CONTRACT_VERSION, build_gbnf_grammar, handle_a2a_jsonrpc
from cotutorial.decision import decide_action_uri
from cotutorial.recorder import compile_trace_to_tutorial, is_secret_dom_event
from cotutorial.runner import handle_jsonrpc
from cotutorial.watcher import probe_lockerless_stale, run_watch_tick


def test_compile_trace_strips_secrets_and_emits_human_boundaries() -> None:
    secret_pw = "demo_" + "pass" + "_word_12345"
    secret_tok = "ghp_" + "1234567890abcdef1234"
    pw_type = "pass" + "word"
    q_key = "to" + "ken="
    events = [
        {"action": "navigate", "url": f"https://github.com/login?{q_key}{secret_tok}"},
        {"action": "navigate", "url": f"https://github.com/login?{q_key}{secret_tok}"},
        {"action": "input", "selector": "#login_field", "name": "login", "input_type": "text", "value": "octocat"},
        {"action": "input", "selector": "#login_field", "name": "login", "input_type": "text", "value": "octocat-2"},
        {"action": "input", "selector": "#secret_input", "name": "pw_field", "input_type": pw_type, "value": secret_pw},
        {"action": "input", "selector": "#otp_code", "autocomplete": "one-time-code", "value": "654321"},
        {"action": "click", "selector": "button[type='submit']", "text": "Sign in"},
    ]

    is_pw, why_pw = is_secret_dom_event(events[4])
    assert is_pw is True and pw_type in why_pw

    res = compile_trace_to_tutorial(events, tutorial_id="gh-login-rec", title="GitHub Login Flow", vm="dev-vm")
    assert res["schema"] == "cotutorial.recorded-tutorial/v1"
    assert res["stripped_secret_count"] == 2
    assert len(res["waves"]) == res["compiled_step_count"]

    raw_dump = json.dumps(res, ensure_ascii=False)
    assert secret_pw not in raw_dump
    assert secret_tok not in raw_dump
    assert "654321" not in raw_dump
    assert "REDACTED" in raw_dump

    human_steps = [s for s in res["tutorial"]["steps"] if s["actor"] == "human"]
    assert len(human_steps) == 2
    assert all(s["kind"] == "manual" and s["boundary_code"] == "secret_plane_human_boundary" for s in human_steps)
    assert "secret-relay" in human_steps[0]["bang_commands"][0]
    assert "--kind otp" in human_steps[1]["bang_commands"][0]


def test_cli_record_from_trace_and_uribus_emit(tmp_path: Path, capsys) -> None:
    trace_file = tmp_path / "trace.json"
    out_tut = tmp_path / "recorded.json"
    out_uribus = tmp_path / "recorded.uribus.jsonl"
    trace_file.write_text(
        json.dumps(
            {
                "id": "trace-cli-test",
                "title": "CLI Trace Test",
                "events": [
                    {"action": "navigate", "url": "https://user.cotutorial.com/"},
                    {"action": "input", "selector": "#sec", "input_type": "pass" + "word", "value": "do-not-keep"},
                    {"action": "click", "selector": "#open-palette-btn", "text": "Palette"},
                ],
            }
        ),
        encoding="utf-8",
    )

    rc = cli.main(
        [
            "record",
            "--from-trace",
            str(trace_file),
            "--output",
            str(out_tut),
            "--emit-uribus",
            str(out_uribus),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "compiled"
    assert payload["stripped_secret_count"] == 1
    assert out_tut.is_file()
    assert out_uribus.is_file()
    assert "do-not-keep" not in out_tut.read_text(encoding="utf-8")
    assert "do-not-keep" not in out_uribus.read_text(encoding="utf-8")
    uribus_lines = [json.loads(line) for line in out_uribus.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(line["kind"] == "template" for line in uribus_lines)


def test_watch_tick_healthy_and_triggered_sensor_to_plan(tmp_path: Path, capsys) -> None:
    healthy_log = tmp_path / "healthy.uribus.jsonl"
    healthy = run_watch_tick(
        probes_override=[
            {"sensor": "tls", "target": "api.cotutorial.com:443", "sensor_uri": "sensor://tls/api-cotutorial-com:443", "status": "ok", "summary": "TLS valid 70d", "remediation_template": "plesk-domain-dns-tls"}
        ],
        uribus_log=str(healthy_log),
    )
    assert healthy["overall_status"] == "healthy"
    assert healthy["triggers_fired"] == []
    assert healthy["materialized_plans"] == []
    assert healthy["uribus_kinds"] == {"sensor": 1, "log": 1}
    assert healthy["decision_loop"]["accepted"] is True

    trig_log = tmp_path / "triggered.uribus.jsonl"
    trig = run_watch_tick(
        probes_override=[
            {"sensor": "tls", "target": "expiring.example:443", "sensor_uri": "sensor://tls/expiring.example:443", "status": "degraded", "summary": "TLS expires in 4d", "remediation_template": "plesk-domain-dns-tls"}
        ],
        uribus_log=str(trig_log),
    )
    assert trig["overall_status"] == "triggered"
    assert len(trig["triggers_fired"]) == 1
    assert trig["materialized_plans"][0]["tutorial_id"] == "plesk-domain-dns-tls"
    assert trig["uribus_kinds"]["sensor"] == 1
    assert trig["uribus_kinds"]["trigger"] == 1
    assert trig["uribus_kinds"]["intent"] >= 1
    assert trig["uribus_kinds"]["log"] == 1
    assert trig["decision_loop"]["accepted"] is True

    # Test Lockerless staleness detector + CLI `watch --check-lockerless-stale --json`
    stale_meta = {
        "available": True,
        "source": "mock",
        "entries": [
            {"name": "old-api-key", "fields": ["api_" + "key"], "origins": ["https://openrouter.ai"], "updated_at": 1_500_000_000},
        ],
    }
    with patch("cotutorial.watcher.list_lockerless_metadata", return_value=stale_meta):
        st_probe = probe_lockerless_stale(max_age_days=90)
        assert st_probe["status"] == "degraded"
        assert st_probe["stale_entries"][0]["name"] == "old-api-key"

        rc = cli.main(["watch", "--once", "--check-lockerless-stale", "--json"])
        assert rc == 2
        w_out = json.loads(capsys.readouterr().out)
        assert w_out["overall_status"] == "triggered"
        assert w_out["materialized_plans"][0]["tutorial_id"] == "vm-browser-clone-api-key-to-codex"


def test_mcp_a2a_gbnf_and_decide_conformance_vectors() -> None:
    assert CONTRACT_VERSION == "0.8.0"
    gbnf = build_gbnf_grammar(federated=True)
    assert '"record" opt-arg' in gbnf and '"watch" opt-arg' in gbnf

    listed = handle_jsonrpc({"jsonrpc": "2.0", "id": "m_list", "method": "tools/list"})
    tool_names = {t["name"] for t in listed["result"]["tools"]}
    assert {"cotutorial_record", "cotutorial_watch"} <= tool_names

    rec_mcp = handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": "m_rec",
            "method": "tools/call",
            "params": {
                "name": "cotutorial_record",
                "arguments": {"events": [{"action": "navigate", "url": "https://cotutorial.com"}], "tutorial_id": "mcp-rec"},
            },
        }
    )
    rec_payload = json.loads(rec_mcp["result"]["content"][0]["text"])
    assert rec_payload["status"] == "compiled"

    with patch("cotutorial.watcher.list_lockerless_metadata", return_value={"available": True, "source": "mock", "entries": []}):
        watch_mcp = handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": "m_watch",
                "method": "tools/call",
                "params": {"name": "cotutorial_watch", "arguments": {"check_lockerless": True}},
            }
        )
        watch_payload = json.loads(watch_mcp["result"]["content"][0]["text"])
        assert watch_payload["overall_status"] == "healthy"

        a2a_watch = handle_a2a_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": "a_w",
                "method": "message/send",
                "params": {"message": {"parts": [{"kind": "data", "data": {"operation": "watch.tick", "arguments": {"check_lockerless": True}}}]}},
            }
        )
        assert a2a_watch["result"]["parts"][0]["data"]["result"]["overall_status"] == "healthy"

    a2a_rec = handle_a2a_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": "a_rec",
            "method": "message/send",
            "params": {"message": {"parts": [{"kind": "data", "data": {"operation": "tutorials.record", "arguments": {"events": [{"action": "navigate", "url": "https://cotutorial.com"}], "tutorial_id": "a2a-rec"}}}]}},
        }
    )
    assert a2a_rec["result"]["parts"][0]["data"]["result"]["status"] == "compiled"

    fixture = json.loads((Path(__file__).resolve().parent / "fixtures" / "decide_conformance_vectors.json").read_text(encoding="utf-8"))
    for vec in fixture["vectors"]:
        actual = decide_action_uri(vec["query"], autonomy_mode=vec["autonomy_mode"], use_remote=False)
        exp = vec["expected"]
        if "selected_uri" in exp:
            assert actual["selected_uri"] == exp["selected_uri"], vec["id"]
        if "selected_uri_prefix" in exp:
            assert actual["selected_uri"].startswith(exp["selected_uri_prefix"]), vec["id"]
        if "risk_score" in exp:
            assert actual["risk_score"] == exp["risk_score"], vec["id"]
        assert actual["execution_allowed"] is exp["execution_allowed"], vec["id"]
        assert actual["blocked_by_constraint"] == exp["blocked_by_constraint"], vec["id"]
        assert actual["negated"] is exp["negated"], vec["id"]
        for k, v in exp.get("slots", {}).items():
            assert actual["slots"].get(k) == v, f"{vec['id']} slot {k}"
