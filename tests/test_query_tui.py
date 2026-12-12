from __future__ import annotations

import json
from pathlib import Path

from cotutorial.tui import build_tui_state, load_run_rows


def _row(event_id: str, at_us: int, *, status="succeeded", run_id="run-a", summary="step"):
    return {
        "schema": "uritime.urtlog.record/v2",
        "event_id": event_id,
        "kind": "log",
        "status": status,
        "stage": "completed",
        "run_id": run_id,
        "urt_at": f"2026-12-12T00:00:{at_us % 60:02d}Z",
        "at_us": at_us,
        "uri": {"raw": f"proc://cotutorial/{event_id}"},
        "uri_raw": f"proc://cotutorial/{event_id}",
        "summary": summary,
        "metadata": {"step_id": "step-1"},
    }


def test_build_state_filters_groups_and_highlights():
    rows = [_row("evt-1", 10), _row("evt-2", 20, status="failed", run_id="run-b")]
    state = build_tui_state(rows, sort="-urt_at")
    assert [row["event_id"] for row in state.visible_rows()] == ["evt-2", "evt-1"]
    assert state.is_failure(state.selected_row())
    state.filter_text = "step"
    assert len(state.visible_rows()) == 2
    state.group_by_run = True
    assert [key for key, _ in state.grouped_rows()] == ["run-b", "run-a"]


def test_load_rows_and_export(tmp_path: Path, monkeypatch):
    base = tmp_path / "runs"
    base.mkdir()
    (base / "run.uribus.jsonl").write_text(json.dumps(_row("evt-1", 10)) + "\n")
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(base))
    rows = load_run_rows()
    assert rows[0]["event_id"] == "evt-1"
    state = build_tui_state(rows)
    target = state.export(tmp_path / "export.json", "json")
    assert json.loads(target.read_text())[0]["event_id"] == "evt-1"
