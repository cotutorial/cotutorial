"""Tests for the split-screen --graph / -g DAG & live log terminal renderer."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from cotutorial.cli import main
from cotutorial.graph_view import (
    SplitGraphLiveRenderer,
    _visible_len,
    analyze_tutorial_dag,
    compute_split_widths,
    render_dag_panel,
    render_split_graph_view,
)
from cotutorial.models import Tutorial
from cotutorial.runner import run_tutorial


def _branching_tutorial_dict(probe_path: str = "pyproject.toml") -> Dict[str, Any]:
    return {
        "schema": "cotutorial.tutorial/v1",
        "id": "demo-branching-dag",
        "title": "Branching Deployment & Approval DAG",
        "summary": "Preflight forks into DNS/TLS and SQLite branches before joining at human approval.",
        "steps": [
            {
                "id": "preflight",
                "title": "Preflight workspace probe",
                "actor": "machine",
                "kind": "read",
                "description": "Verify workspace status.",
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-dns",
                "title": "Check DNS records",
                "actor": "machine",
                "kind": "read",
                "description": "Inspect DNS resolution.",
                "depends_on": ["preflight"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-tls",
                "title": "Verify TLS certificate",
                "actor": "machine",
                "kind": "read",
                "description": "Inspect TLS SANs.",
                "depends_on": ["branch-dns"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-db",
                "title": "Inspect SQLite schema",
                "actor": "machine",
                "kind": "read",
                "description": "Check DB tables.",
                "depends_on": ["preflight"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "human-gate",
                "title": "Approve production switch",
                "actor": "human",
                "kind": "manual",
                "description": "Owner confirms both verification branches before final deploy.",
                "depends_on": ["branch-tls", "branch-db"],
                "boundary_code": "APPROVE-DEPLOY",
                "bang_links": ["https://tellmesh.com/?proceed=demo"],
            },
            {
                "id": "final-smoke",
                "title": "Run post-approval health probe",
                "actor": "machine",
                "kind": "read",
                "description": "Confirm green endpoint after gate.",
                "depends_on": ["human-gate"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
        ],
    }


def test_compute_split_widths_allocates_about_40_percent_to_graph() -> None:
    for total in (80, 100, 120, 160):
        left_w, right_w, resolved = compute_split_widths(total_width=total, graph_ratio=0.40)
        assert resolved == total
        assert left_w + 3 + right_w == total
        ratio = right_w / (total - 3)
        assert 0.37 <= ratio <= 0.43

    left_narrow, right_narrow, resolved_narrow = compute_split_widths(total_width=40, graph_ratio=0.40)
    assert resolved_narrow == 64
    assert left_narrow + 3 + right_narrow == 64


def test_analyze_tutorial_dag_identifies_forks_joins_route_and_active_step() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed"},
        "branch-dns": {"status": "passed"},
    }
    info = analyze_tutorial_dag(tut_dict, results, active_step_id="branch-tls")
    assert info["roots"] == ["preflight"]
    assert info["forks"] == {"preflight": ["branch-dns", "branch-db"]}
    assert info["joins"] == {"human-gate": ["branch-tls", "branch-db"]}
    assert info["statuses"]["branch-tls"] == "running"
    assert info["current_step_id"] == "branch-tls"
    assert info["overall_status"] == "running"
    assert info["route_ids"] == ["preflight", "branch-dns", "branch-tls"]


def test_render_split_graph_view_keeps_column_bounds_and_renders_dag_markers() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed", "message": "ok"},
        "branch-dns": {"status": "passed", "message": "DNS healthy"},
        "branch-tls": {"status": "failed", "message": "SAN mismatch"},
        "branch-db": {"status": "pending", "message": "running schema check"},
    }
    left_logs = [
        "== Branching Deployment & Approval DAG [blocked] ==",
        "  1. [AUTO ] [passed    ] Preflight workspace probe (preflight)",
        "This is a very long diagnostic output line that must wrap cleanly inside the 60 percent left column without ever overflowing into the right DAG graph pane.",
    ]
    out = render_split_graph_view(
        tut_dict,
        results,
        left_logs,
        active_step_id="branch-db",
        total_width=120,
        use_ansi=False,
    )
    rows = out.splitlines()
    assert rows[0].startswith("LOGS / EXECUTION")
    assert "GRAPH / ROUTE" in rows[0]
    for row in rows:
        assert _visible_len(row) == 120
    # Body rows must preserve the central column divider.
    for row in rows[2:-1]:
        assert " │ " in row
    assert "⑂" in out
    assert "join" in out
    assert "NOW: ▶" in out
    assert "✗ [A] branch-tls" in out
    assert "✓ [A] preflight" in out


def test_render_dag_panel_marks_human_gate_and_pending_states() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed"},
        "branch-dns": {"status": "passed"},
        "branch-tls": {"status": "passed"},
        "branch-db": {"status": "passed"},
        "human-gate": {"status": "awaiting_human"},
    }
    panel = render_dag_panel(tut_dict, results, width=48, use_ansi=False)
    joined = "\n".join(panel)
    assert "4/6 (67%)" in joined
    assert "NOW: ⏸ [H] human-gate" in joined
    assert "⏸ [H] human-gate" in joined
    assert "○ [A] final-smoke" in joined


def test_run_tutorial_emits_live_events_to_split_graph_renderer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COTUTORIAL_HOME", str(tmp_path / "cotutorial-home"))
    tut_path = tmp_path / "dag.json"
    tut_path.write_text(json.dumps(_branching_tutorial_dict()), encoding="utf-8")

    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

    stream = _FakeTty()
    events: List[str] = []
    renderer = SplitGraphLiveRenderer(stream=stream, total_width=110, use_ansi=True)

    def _capture(ev: Dict[str, Any]) -> None:
        events.append(str(ev["event"]))
        renderer.handle_event(ev)

    tut, run = run_tutorial(str(tut_path), on_step_event=_capture)
    assert tut.id == "demo-branching-dag"
    assert run.overall_status == "awaiting_human"
    assert events[0] == "run_start"
    assert events[-1] == "run_finish"
    assert events.count("step_start") == 5
    assert events.count("step_finish") == 5
    assert any("▶ [" in frame and "GRAPH / ROUTE" in frame for frame in renderer.frames)
    assert "\x1b[2J\x1b[H" in stream.getvalue()


def test_cli_graph_flags_for_plan_run_and_registry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("COTUTORIAL_HOME", str(tmp_path / "cotutorial-home"))
    monkeypatch.setenv("COLUMNS", "120")
    tut_path = tmp_path / "dag.json"
    tut_path.write_text(json.dumps(_branching_tutorial_dict()), encoding="utf-8")

    # 1. cotutorial plan -g
    rc_plan = main(["plan", str(tut_path), "-g"])
    assert rc_plan == 0
    out_plan = capsys.readouterr().out
    assert "LOGS / EXECUTION" in out_plan
    assert "GRAPH / ROUTE" in out_plan
    assert "branch-tls" in out_plan
    assert "⑂" in out_plan

    # 2. cotutorial run --graph pauses at human gate (exit 2) with split view
    rc_run = main(["run", str(tut_path), "--graph"])
    assert rc_run == 2
    out_run = capsys.readouterr().out
    assert "LOGS / EXECUTION" in out_run
    assert "NOW: ⏸ [H] human-gate" in out_run
    assert "Run ID:" in out_run

    # 3. --json keeps valid JSON even when --graph is also passed
    rc_json = main(["run", str(tut_path), "-g", "--json"])
    assert rc_json == 2
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["tutorial"]["id"] == "demo-branching-dag"
    assert parsed["run"]["overall_status"] == "awaiting_human"

    # 4. cotutorial registry run -g
    monkeypatch.setattr("cotutorial.runner._resolve_tutorial", lambda target, **kw: Tutorial.from_dict(_branching_tutorial_dict()))
    rc_reg = main(["registry", "run", "https://user.cotutorial.com/?template=demo-branching-dag", "-g", "--human-done"])
    assert rc_reg == 0
    out_reg = capsys.readouterr().out
    assert "GRAPH / ROUTE" in out_reg
    assert "6/6 (100%)" in out_reg
    assert "NOW: ✓ All steps settled" in out_reg
