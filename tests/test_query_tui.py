from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial.tui import build_tui_state, load_run_rows, run_cotutorial_tui


class FakeTuiState:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeTuiBackend:
    TuiState = FakeTuiState

    def __init__(self):
        self.run_kwargs = None

    def run_tui(self, **kwargs):
        self.run_kwargs = kwargs
        return 0

    def read_records(self, paths, strict=False):
        rows = []
        for path in paths:
            rows.extend(json.loads(line) for line in Path(path).read_text().splitlines() if line.strip())
        return rows

    def normalize_record(self, record, strict=False):
        return dict(record)

    def _import_backend(self):
        return self, self, self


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


@pytest.fixture()
def fake_tui(monkeypatch):
    import cotutorial.query as query_module
    import cotutorial.tui as tui_module

    fake = FakeTuiBackend()
    monkeypatch.setattr(query_module, "_import_backend", fake._import_backend)
    monkeypatch.setattr(tui_module, "_import_backend", fake._import_backend)
    return fake


def test_build_state_passes_rows_and_options(fake_tui):
    rows = [_row("evt-1", 10), _row("evt-2", 20, status="failed", run_id="run-b")]
    state = build_tui_state(rows, sort="-urt_at", group_by_run=True)
    assert [row["event_id"] for row in state.kwargs["rows"]] == ["evt-1", "evt-2"]
    assert state.kwargs["sort"] == "-urt_at"
    assert state.kwargs["group_by_run"] is True
    assert state.kwargs["source_label"] == "cotutorial UriBus"


def test_load_rows_and_missing_runs(tmp_path: Path, monkeypatch, fake_tui):
    base = tmp_path / "runs"
    base.mkdir()
    (base / "run.uribus.jsonl").write_text(json.dumps(_row("evt-1", 10)) + "\n")
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(base))
    rows = load_run_rows()
    assert rows[0]["event_id"] == "evt-1"
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "missing"))
    with pytest.raises(FileNotFoundError):
        load_run_rows()


def test_run_tui_passes_live_fetcher(tmp_path: Path, fake_tui):
    base = tmp_path / "runs"
    base.mkdir()
    (base / "run.uribus.jsonl").write_text(json.dumps(_row("evt-1", 10)) + "\n")
    assert run_cotutorial_tui(runs_dir=base, sort="-urt_at", group_by_run=True) == 0
    kwargs = fake_tui.run_kwargs
    assert kwargs["initial_sort"] == "-urt_at"
    assert kwargs["group_by_run"] is True
    assert [row["event_id"] for row in kwargs["fetcher"]()] == ["evt-1"]
