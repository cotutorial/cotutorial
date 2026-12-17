"""Tests for bidirectional NL <-> OQL config/scenario exchange and UriBus enrichment."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial import cli
from cotutorial.oql_bridge import oql_to_tutorial
from cotutorial.oql_config_bridge import (
    enrich_oql_tutorial_uribus,
    nl_config_to_oql_patch,
    nl_to_oql_scenario,
    oql_config_to_human,
    parse_oql_config_layer,
)
from cotutorial.uribus_runtime import emit_tutorial_uribus_jsonl
from cotutorial.urirun_gate import evaluate_urirun_acceptance

SAMPLE_STACKNET_CFG = """VERSION: 6
SCENARIO: StackNet live runtime parameters
CATEGORY: system-hardware
DESCRIPTION: Parametry aktywne od kolejnej operacji StackNet.

CONFIG:
  NAME 'StackNet — konfiguracja runtime'
  SET 'runtime.stacknet.pump.max_power_pct' '100'
  SET 'runtime.stacknet.pump.pwm_frequency_hz' '366'
  SET 'runtime.stacknet.motor.max_speed' '50000'
  SET 'runtime.stacknet.motor.max_steps' '10000'
  SET 'runtime.stacknet.sensor.max_age_ms' '2000'
"""

SAMPLE_SCENARIO_OQL = """VERSION: 6
SCENARIO: Smoke Pressure Check

TASK:
  NAME 'Kalibracja i regulacja'
  CALIBRATE_PRESSURE 'PI1'
  PRESSURE 'PI1' '-10 mbar' '0.5 mbar'

TEST_STEP:
  NAME 'Test szczelności'
  IF_DELTA_IN 'PI1' '<' '1.0 mbar' '60'
  VAL 'PI1'
  PASS 'OK'
  FAIL 'Nieszczelność'

TEST_STEP:
  NAME 'Ocena operatora'
  PROMPT 'Sprawdź wizualnie uszczelkę'

TASK:
  NAME 'Stop'
  SET 'pump' 'off'
"""


def test_enrich_oql_tutorial_passes_urirun_gate_and_emits_5_mode_uribus(tmp_path):
    base_tut = oql_to_tutorial(
        SAMPLE_SCENARIO_OQL,
        scenario_id="smoke-pressure",
        connect_url="http://localhost:8100/connect-scenario?scenario=smoke-pressure",
        include_twinerd_probe=True,
    )
    enriched = enrich_oql_tutorial_uribus(base_tut, SAMPLE_SCENARIO_OQL, scenario_id="smoke-pressure")
    gate = evaluate_urirun_acceptance(enriched)
    assert gate["accepted"] is True, gate["violations"]
    assert all(step.actions for step in enriched.steps)
    assert any(step.sensors for step in enriched.steps)
    assert any(step.triggers for step in enriched.steps)

    out_jsonl = tmp_path / "scenario-uribus.jsonl"
    emit_meta = emit_tutorial_uribus_jsonl(enriched, out_jsonl, mode="plan")
    assert emit_meta["event_count"] > len(enriched.steps)
    rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines()]
    kinds = {r["kind"] for r in rows}
    assert {"template", "intent", "sensor", "trigger"} <= kinds


def test_oql_config_to_human_renders_verified_and_unverified_keys():
    layer_src = SAMPLE_STACKNET_CFG + "  SET 'runtime.custom.unlisted' '7'\n"
    human = oql_config_to_human(layer_src, source_path="layers/hardware/stacknet-runtime.oql", lang="pl")
    assert human["dialect"] == "oql"
    assert human["grammar_version"] == 6
    assert len(human["settings"]) == 6
    statuses = {s["key"]: s["catalog_status"] for s in human["settings"]}
    assert statuses["runtime.stacknet.pump.max_power_pct"] == "supported_writable"
    assert statuses["runtime.custom.unlisted"] == "unverified_key"
    assert "Maksymalna dopuszczalna moc pompy DRI0050" in human["markdown"]


def test_nl_config_to_oql_patch_enforces_safety_ceiling_and_human_gate():
    tight = nl_config_to_oql_patch("ogranicz maksymalną moc pompy do 75%", SAMPLE_STACKNET_CFG)
    assert tight["state"] == "proposed_validated"
    assert tight["authority"] == "oql-store"
    assert tight["base_sha256"] != tight["proposed_sha256"]
    assert tight["requires_system_elevation"] is False
    assert tight["urirun_gate"]["accepted"] is True
    assert "-  SET 'runtime.stacknet.pump.max_power_pct' '100'" in tight["diff"]
    assert "+  SET 'runtime.stacknet.pump.max_power_pct' '75'" in tight["diff"]

    raised = nl_config_to_oql_patch("zwiększ maksymalną moc pompy do 120%", SAMPLE_STACKNET_CFG)
    assert raised["requires_system_elevation"] is True
    assert any("OQL-OVR-007" in w for w in raised["safety_warnings"])

    unknown = nl_config_to_oql_patch("ustaw runtime.custom.flag na 42", SAMPLE_STACKNET_CFG)
    assert unknown["changes"][0]["catalog_status"] == "unverified_key"
    assert any("OQL-005" in w for w in unknown["safety_warnings"])


def test_nl_config_to_oql_patch_uses_oqllm_fallback_when_needed(monkeypatch):
    def _fake_llm(sys_prompt, user_prompt, **_kwargs):
        return {"changes": [{"key": "runtime.stacknet.pump.pwm_frequency_hz", "value": "1019"}]}

    monkeypatch.setattr("cotutorial.oql_config_bridge._chat_completion_json", _fake_llm)
    monkeypatch.setattr("cotutorial.oql_config_bridge.resolve_oqllm_token", lambda: None)
    res = nl_config_to_oql_patch(
        "dostosuj driver do wyższej częstotliwości zgodnej ze StackNetem",
        SAMPLE_STACKNET_CFG,
        use_oqllm=True,
        # Explicit test key: the fallback must not depend on host OQLLM credentials.
        oqllm_api_key="test-key",
    )
    assert res["compiler"] == "oqllm"
    assert res["changes"][0]["key"] == "runtime.stacknet.pump.pwm_frequency_hz"
    assert res["changes"][0]["new_value"] == "1019"
    assert res["urirun_gate"]["accepted"] is True


def test_nl_to_oql_scenario_roundtrips_to_oql_and_uribus():
    res = nl_to_oql_scenario(
        "kalibracja PI1, regulacja ciśnienia -10 mbar tolerancja 0.5 mbar, "
        "sprawdź szczelność spadek poniżej 1 mbar w 60 s oraz ocena operatora",
        scenario_id="mask-nl-smoke",
    )
    assert res["dialect"] == "oql"
    assert res["grammar_version"] == 6
    assert res["state"] == "proposed_validated"
    oql = res["oql"]
    for token in ("CALIBRATE_PRESSURE 'PI1'", "PRESSURE 'PI1' '-10 mbar' '0.5 mbar'", "IF_DELTA_IN 'PI1' '<' '1 mbar' '60'", "SET 'pump' 'off'"):
        assert token in oql
    assert res["urirun_gate"]["accepted"] is True


def test_cli_from_oql_to_oql_and_config_nl(tmp_path, capsys):
    oql_file = tmp_path / "demo.oql"
    oql_file.write_text(SAMPLE_SCENARIO_OQL, encoding="utf-8")
    uribus_from = tmp_path / "from-oql.jsonl"

    assert cli.main(["from-oql", str(oql_file), "--no-vm-probe", "--uribus-out", str(uribus_from), "--json"]) == 0
    from_payload = json.loads(capsys.readouterr().out)
    assert from_payload["urirun_gate"]["accepted"] is True
    assert from_payload["uribus"]["event_count"] > 0
    assert uribus_from.is_file()

    gen_oql = tmp_path / "generated.oql"
    uribus_to = tmp_path / "to-oql.jsonl"
    assert cli.main([
        "to-oql",
        "kalibracja PI1, regulacja ciśnienia -8 mbar tolerancja 0.4 mbar",
        "--scenario-id",
        "cli-nl-test",
        "--output",
        str(gen_oql),
        "--uribus-out",
        str(uribus_to),
        "--json",
    ]) == 0
    to_payload = json.loads(capsys.readouterr().out)
    assert to_payload["urirun_gate"]["accepted"] is True
    assert gen_oql.is_file() and uribus_to.is_file()

    cfg_file = tmp_path / "stacknet.oql"
    cfg_file.write_text(SAMPLE_STACKNET_CFG, encoding="utf-8")
    uribus_cfg = tmp_path / "cfg-patch.jsonl"
    assert cli.main([
        "config-nl",
        str(cfg_file),
        "--request",
        "ogranicz maksymalną moc pompy do 60%",
        "--uribus-out",
        str(uribus_cfg),
        "--json",
    ]) == 0
    cfg_payload = json.loads(capsys.readouterr().out)
    assert cfg_payload["changes"][0]["new_value"] == "60"
    assert cfg_payload["uribus"]["event_count"] > 0
    parsed = parse_oql_config_layer(cfg_payload["proposed_oql"])
    assert any(s["key"] == "runtime.stacknet.pump.max_power_pct" and s["value"] == "60" for s in parsed["settings"])


def test_nl_to_oql_scenario_names_the_failing_stage_without_oqllm() -> None:
    with pytest.raises(ValueError) as error:
        nl_to_oql_scenario("Sprawdź wersję systemu poleceniem uname -a i zapisz wynik.")
    message = str(error.value)
    assert "reguły deterministyczne nie dopasowały opisu" in message
    assert "--use-oqllm" in message


def test_nl_to_oql_scenario_reports_missing_oqllm_credentials(monkeypatch) -> None:
    monkeypatch.setattr("cotutorial.oql_config_bridge.resolve_oqllm_token", lambda: None)
    with pytest.raises(ValueError) as error:
        nl_to_oql_scenario(
            "Sprawdź wersję systemu poleceniem uname -a i zapisz wynik.",
            use_oqllm=True,
        )
    message = str(error.value)
    assert "reguły deterministyczne nie dopasowały opisu" in message
    assert "fallback OQLLM niedostępny" in message
    assert "OQLLM_API_KEY" in message


def test_nl_to_oql_scenario_reports_oqllm_provider_failure(monkeypatch) -> None:
    def _failing_llm(*_args, **_kwargs):
        raise RuntimeError("provider responded 502")

    monkeypatch.setattr("cotutorial.oql_config_bridge._chat_completion_json", _failing_llm)
    with pytest.raises(ValueError) as error:
        nl_to_oql_scenario(
            "Sprawdź wersję systemu poleceniem uname -a i zapisz wynik.",
            use_oqllm=True,
            oqllm_api_key="test-key",
        )
    message = str(error.value)
    assert "reguły deterministyczne nie dopasowały opisu" in message
    assert "fallback OQLLM nie powiódł się: provider responded 502" in message
