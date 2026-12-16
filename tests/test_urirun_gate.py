"""Tests for urirun Acceptance Gate, DecisionLoop, live UrtLogStore mirror, and OQLLM URI generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from cotutorial.models import Tutorial, TutorialStep
from cotutorial.oqllm_bridge import generate_tutorial
from cotutorial.urirun_gate import (
    DECISION_LOOP_SCHEMA,
    evaluate_urirun_acceptance,
    mirror_records_to_urtlog,
)


def test_urirun_acceptance_gate_accepts_jetson_and_blocks_violations() -> None:
    tut = generate_tutorial("tellmesh-jetson-orin-to-oqllm", template_id="tellmesh-jetson-orin-to-oqllm", use_llm=False)
    gate = evaluate_urirun_acceptance(tut)
    assert gate["schema"] == DECISION_LOOP_SCHEMA
    assert gate["accepted"] is True
    assert gate["violations"] == []
    assert gate["execution"]["status"] == "ready"
    assert gate["nextIntent"]["uri"] == "proc://cotutorial/run/tellmesh-jetson-orin-to-oqllm"

    bad = Tutorial(
        id="bad-gate-case",
        title="Bad URI & Secret",
        summary="test",
        steps=[
            TutorialStep(
                id="s1",
                title="Disallowed scheme",
                actor="machine",
                kind="read",
                description="bad",
                actions=[
                    {"uri": "ftp://evil.example/file", "payload": {}},
                    {"uri": "shell://local/exec", "payload": {"password": "<placeholder>", "command": "echo hi"}},
                ],
            )
        ],
    )
    bad_gate = evaluate_urirun_acceptance(bad)
    assert bad_gate["accepted"] is False
    assert bad_gate["execution"]["status"] == "blocked"
    assert bad_gate["nextIntent"]["uri"] == "urifix://host/chain/command/repair"
    codes = {v["code"] for v in bad_gate["violations"]}
    assert "UNROUTABLE_OR_DISALLOWED_URI" in codes
    assert "SECRET_PLANE_VIOLATION" in codes


@patch.dict(sys.modules)
def test_mirror_records_to_real_urtlog_store(tmp_path: Path, monkeypatch) -> None:
    urtlog_src = Path.home() / "github" / "uritime" / "urtlog" / "src"
    if not (urtlog_src / "urtlog" / "__init__.py").is_file():
        pytest.skip("The five-kind UrtLog integration requires the companion checkout")
    # Earlier UriBus tests can already have imported the two-kind dependency.
    # Reload only the companion package and restore the import cache on exit.
    monkeypatch.syspath_prepend(str(urtlog_src))
    for name in tuple(sys.modules):
        if name == "urtlog" or name.startswith("urtlog."):
            del sys.modules[name]

    state_dir = tmp_path / "urtlog-state"
    monkeypatch.setenv("URTLOG_STATE_DIR", str(state_dir))

    from urtlog import AccessContext, UrtLogStore

    from cotutorial.uribus_runtime import execute_tutorial_uribus

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(
        "cotutorial.uribus_runtime.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "default", "novnc_url": "http://127.0.0.1:40401/vnc.html"}]},
    )

    tut = generate_tutorial("tellmesh-jetson-orin-to-oqllm", template_id="tellmesh-jetson-orin-to-oqllm", use_llm=False)
    _t, _r, summary = execute_tutorial_uribus(tut, uribus_path=tmp_path / "live.uribus.jsonl", dry_run=True)
    assert summary["urtlog_mirror"]["mode"] == "python_store"
    assert summary["urtlog_mirror"]["mirrored"] >= 10

    store = UrtLogStore(state_dir)
    try:
        ctx = AccessContext(principal="cotutorial", roles=frozenset({"assistant", "system"}))
        rows = store.query(ctx, limit=50)
        kinds = {row["kind"] for row in rows}
        assert {"template", "intent", "sensor", "trigger", "log"}.issubset(kinds)
    finally:
        store.close()

    # Re-mirroring identical records skips cleanly without ID conflicts
    raw_rows = [json.loads(line) for line in (tmp_path / "live.uribus.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    second = mirror_records_to_urtlog(raw_rows, state_dir=state_dir)
    assert second["mirrored"] == 0
    assert second["skipped"] == len(raw_rows)
