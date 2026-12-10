"""Tests for OQL v6 -> Co-Tutorial bridge, oql_scenario_store probe, and Twinerd live VM workflow."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from cotutorial import cli
from cotutorial.oql_bridge import derive_scenarios_api_url, oql_to_tutorial
from cotutorial.oqllm_bridge import get_template
from cotutorial.runner import execute_read_probe
from cotutorial.twinerd_bridge import run_twinerd_demo

SAMPLE_MASK_OQL = """VERSION: 6
SCENARIO: Dräger FPS 7000 - Pełny test maski (HUI)
DEVICE_TYPE: MASK
DEVICE_MODEL: FPS 7000
MANUFACTURER: Dräger

TEST_STEP:
  NAME 'Test wizualny maski'
  SET 'PUMP' 'off'
  PROMPT 'Oceń stan wizualny maski'
  VAL 'wynik' 'OK/NOK'
  PASS 'wynik' 'OK'
  FAIL 'wynik' 'NOK'

TASK:
  NAME 'Kalibracja pneumatyczna maski'
  SET 'zawór 2' '1'
  CALIBRATE_PRESSURE 'PI1'

TEST_STEP:
  NAME 'Szczelność IF_DELTA_IN'
  PRESSURE 'PI1' '-10.0 mbar' TOLERANCE '0.3 mbar'
  IF_DELTA_IN 'PI1' '<' '1.0 mbar' '10.0 s'
  VAL 'PI1' 'bool'
  PASS 'PI1' 'Szczelna'
  FAIL 'PI1' 'Nieszczelna'

TASK:
  NAME 'Zakończenie'
  SET 'PUMP' 'off'
"""


def test_oql_to_tutorial_compiles_human_and_machine_steps() -> None:
    url = "http://localhost:8100/connect-scenario?font=default&scenario=dragerfps7000-pelnytestmaski"
    assert derive_scenarios_api_url(url, "dragerfps7000-pelnytestmaski") == (
        "http://localhost:8100/api/v3/scenarios-store/dragerfps7000-pelnytestmaski"
    )

    tut = oql_to_tutorial(SAMPLE_MASK_OQL, connect_url=url, lang="pl")
    assert tut.id == "oql-dragerfps7000-pelnytestmaski"
    assert tut.steps[0].probe["type"] == "oql_scenario_store"
    assert tut.steps[0].probe["required_commands"] == ["CALIBRATE_PRESSURE", "PRESSURE", "IF_DELTA_IN"]
    assert tut.steps[1].probe["type"] == "twinerd_vm_probe"

    prompt_step = next(s for s in tut.steps if "Test wizualny" in s.title)
    assert prompt_step.actor == "human"
    assert prompt_step.boundary_code == "operator_oql_prompt"

    cal_step = next(s for s in tut.steps if "Kalibracja pneumatyczna" in s.title)
    assert cal_step.actor == "machine"
    assert cal_step.requires_grant is True
    assert "Kalibracja charakterystyki pneumatycznej" in cal_step.description

    leak_step = next(s for s in tut.steps if "Szczelność IF_DELTA_IN" in s.title)
    assert leak_step.actor == "machine"
    assert "IF_DELTA_IN" in leak_step.title and "1.0 mbar" in leak_step.description

    en_tut = oql_to_tutorial(SAMPLE_MASK_OQL, scenario_id="mask", lang="en", include_twinerd_probe=False)
    assert any("Calibrate pneumatic response" in s.description for s in en_tut.steps)


def test_oql_to_tutorial_oqllm_enrichment_and_fallback() -> None:
    mock_reply = {
        "summary": "OQLLM podsumowanie testu maski.",
        "step_explanations": {"Kalibracja pneumatyczna maski": "OQLLM: mierzy charakterystykę zaworów i maski."},
    }
    with patch("cotutorial.oql_bridge._chat_completion_json", return_value=mock_reply):
        tut = oql_to_tutorial(SAMPLE_MASK_OQL, scenario_id="mask", explain_via_oqllm=True, oqllm_base="http://127.0.0.1:11437")
    assert tut.generator == "oqllm+oql-bridge"
    assert tut.summary == "OQLLM podsumowanie testu maski."
    cal_step = next(s for s in tut.steps if "Kalibracja pneumatyczna" in s.title)
    assert cal_step.description.startswith("OQLLM:")

    with patch("cotutorial.oql_bridge._chat_completion_json", side_effect=RuntimeError("offline")):
        fallback = oql_to_tutorial(SAMPLE_MASK_OQL, scenario_id="mask", explain_via_oqllm=True, oqllm_base="http://127.0.0.1:11437")
    assert fallback.generator == "oql-bridge"


class _FakeHttpResp:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeHttpResp":
        return self

    def __exit__(self, *_a) -> None:
        return None


def test_probe_oql_scenario_store_pass_and_fail() -> None:
    url = "http://localhost:8100/api/v3/scenarios-store/dragerfps7000-pelnytestmaski"
    with patch("urllib.request.urlopen", return_value=_FakeHttpResp({"id": "drager", "sha256": "abc", "bytes": 42, "dsl": SAMPLE_MASK_OQL})):
        ok = execute_read_probe({"type": "oql_scenario_store", "url": url, "required_commands": ["CALIBRATE_PRESSURE", "IF_DELTA_IN"]})
    assert ok["status"] == "passed"

    with patch("urllib.request.urlopen", return_value=_FakeHttpResp({"id": "drager", "dsl": "VERSION: 6\nTASK:\n  NAME 'x'\n"})):
        missing = execute_read_probe({"type": "oql_scenario_store", "url": url, "required_commands": ["CALIBRATE_PRESSURE"]})
    assert missing["status"] == "failed"
    assert missing["missing_commands"] == ["CALIBRATE_PRESSURE"]


def test_builtin_maskservice_template_and_cli_from_oql(tmp_path: Path, capsys) -> None:
    tpl = get_template("maskservice-oql-live-vm-test")
    assert tpl is not None
    oql_file = tmp_path / "dragerfps7000-pelnytestmaski.oql"
    oql_file.write_text(SAMPLE_MASK_OQL, encoding="utf-8")

    out_json = tmp_path / "tut.json"
    rc = cli.main([
        "from-oql", str(oql_file),
        "--connect-url", "http://localhost:8100/connect-scenario?scenario=dragerfps7000-pelnytestmaski",
        "--output", str(out_json),
        "--json",
    ])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["id"] == "oql-dragerfps7000-pelnytestmaski"
    assert out_json.is_file()

    # Verify dry-run Twinerd KVM demo yields cleanly at PROMPT step
    from .test_cotutorial import FakeTwinerdMcp

    tut = oql_to_tutorial(SAMPLE_MASK_OQL, connect_url="http://localhost:8100/connect-scenario?scenario=dragerfps7000-pelnytestmaski")
    demo = run_twinerd_demo(tut, dry_run=True, use_llm=False, mcp_client=FakeTwinerdMcp())  # type: ignore[arg-type]
    assert demo["status"] == "preview_ready"
    assert any(a["human_only"] for a in demo["planned_actions"])


def test_parse_oql_blocks_preserves_domain_commands_when_core_omits_them(monkeypatch) -> None:
    import sys
    import types
    from cotutorial.oql_bridge import parse_oql_blocks

    class _Cmd:
        def __init__(self, cmd: str, raw: str, args: dict, line: int) -> None:
            self.cmd = cmd
            self.raw = raw
            self.args = args
            self.line = line

    class _Blk:
        def __init__(self, cmds: list) -> None:
            self.cmds = cmds

    class _Doc:
        oql_version = 6
        meta = {"scenario": "Dräger FPS 7000 - Core"}
        blocks = [_Blk([_Cmd("SET", "SET 'PUMP' 'off'", {"target": "PUMP", "value": "off"}, 9)])]

    core_mod = types.ModuleType("oqlos.core.oql_parser")
    core_mod.parse_oql = lambda _src, _fn="<cotutorial>": _Doc()  # type: ignore[attr-defined]
    oqlos_core = types.ModuleType("oqlos.core")
    oqlos_core.oql_parser = core_mod  # type: ignore[attr-defined]
    oqlos_root = types.ModuleType("oqlos")
    oqlos_root.core = oqlos_core  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "oqlos", oqlos_root)
    monkeypatch.setitem(sys.modules, "oqlos.core", oqlos_core)
    monkeypatch.setitem(sys.modules, "oqlos.core.oql_parser", core_mod)

    parsed = parse_oql_blocks(SAMPLE_MASK_OQL)
    all_cmds = [c["cmd"] for blk in parsed["blocks"] for c in blk["cmds"]]
    assert "CALIBRATE_PRESSURE" in all_cmds
    assert "PRESSURE" in all_cmds
    assert "IF_DELTA_IN" in all_cmds
    set_cmd = next(c for blk in parsed["blocks"] for c in blk["cmds"] if c["cmd"] == "SET" and c["line"] == 9)
    assert set_cmd["args"] == {"target": "PUMP", "value": "off"}
