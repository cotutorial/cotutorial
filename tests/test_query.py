from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from cotutorial.cli import main
from cotutorial.query import QueryOptions, format_result, query_runs, resolve_run_paths


def _record(event_id: str, at_us: int, *, kind="log", status="succeeded", run_id="run-a", summary="hello", step="step-1"):
    return {
        "schema": "uritime.urtlog.record/v2",
        "event_id": event_id,
        "kind": kind,
        "source": "cotutorial",
        "urt": {"at_us": at_us, "at": f"2026-12-12T00:00:{at_us % 60:02d}Z"},
        "uri": {"raw": f"proc://cotutorial/{event_id}"},
        "status": status,
        "stage": "completed",
        "run_id": run_id,
        "parent_run_id": None,
        "causation_id": None,
        "summary": summary,
        "metadata": {"step_id": step, "ticket": "ticket-097"},
    }


@pytest.fixture()
def runs_dir(tmp_path: Path) -> Path:
    base = tmp_path / "runs"
    base.mkdir()
    rows = [
        _record("evt-1", 1_700_000_000_000_000, kind="intent", status="planned", run_id="run-a", summary="prepare"),
        _record("evt-2", 1_700_000_100_000_000, kind="log", status="failed", run_id="run-a", summary="browser failed"),
        _record("evt-3", 1_700_000_200_000_000, kind="log", status="succeeded", run_id="run-b", summary="browser ready"),
    ]
    (base / "run-a.uribus.jsonl").write_text("\n".join(json.dumps(row) for row in rows[:2]) + "\n")
    (base / "run-b.uribus.jsonl").write_text(json.dumps(rows[2]) + "\n")
    return base


def test_resolve_and_query_runs(runs_dir: Path):
    paths = resolve_run_paths(runs_dir=runs_dir)
    assert [path.name for path in paths] == ["run-a.uribus.jsonl", "run-b.uribus.jsonl"]
    result = query_runs(
        "select kind, count(*) as n from records group by kind order by n desc",
        runs_dir=runs_dir,
    )
    assert result.rows == [{"kind": "log", "n": 2}, {"kind": "intent", "n": 1}]
    filtered = query_runs("select event_id from records", runs_dir=runs_dir, options=QueryOptions(status=["failed"]))
    assert [row["event_id"] for row in filtered.rows] == ["evt-2"]
    latest = query_runs("select event_id from records", runs_dir=runs_dir, options=QueryOptions(sort="-urt_at", limit=1))
    assert [row["event_id"] for row in latest.rows] == ["evt-3"]
    assert "evt-3" in format_result(latest, "jsonl")


def test_cli_table_and_jsonl(runs_dir: Path, monkeypatch, capsys):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    assert main(["query", "select event_id, status from records order by urt_at"]) == 0
    out = capsys.readouterr().out
    assert "event_id" in out and "evt-3" in out and "(3 rows)" in out

    assert main(["query", "select event_id from records where status = 'failed'", "--jsonl"]) == 0
    line = capsys.readouterr().out.strip()
    assert json.loads(line)["event_id"] == "evt-2"


def test_cli_filters_and_sort(runs_dir: Path, monkeypatch, capsys):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    assert main(["query", "select event_id from records", "--run-id", "run-b", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["event_id"] == "evt-3"
    assert main(["query", "select event_id from records", "--kind", "log", "--status", "failed", "--csv"]) == 0
    assert capsys.readouterr().out.strip().splitlines() == ["event_id", "evt-2"]
    assert main(["query", "select event_id from records", "--sort", "-urt_at", "--limit", "1", "--jsonl"]) == 0
    assert json.loads(capsys.readouterr().out)["event_id"] == "evt-3"


def test_cli_reports_missing_runs_and_backend(runs_dir: Path, monkeypatch, capsys, tmp_path: Path):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "missing"))
    assert main(["query", "select * from records"]) == 2
    assert "No *.uribus.jsonl" in capsys.readouterr().err

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    import cotutorial.query as query_module

    def fail():
        raise query_module.QueryBackendUnavailable("backend missing")

    monkeypatch.setattr(query_module, "_import_backend", fail)
    monkeypatch.setattr(query_module, "query_runs", lambda *a, **k: (_ for _ in ()).throw(query_module.QueryBackendUnavailable("backend missing")))
    # The CLI imported query_runs at module import, so patch that binding too.
    import cotutorial.cli as cli_module

    monkeypatch.setattr(cli_module, "query_runs", query_module.query_runs)
    assert main(["query", "select * from records"]) == 2
    assert "backend missing" in capsys.readouterr().err


def test_cli_tui_dispatch(runs_dir: Path, monkeypatch):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    import cotutorial.tui as tui_module

    called = {}

    def fake_tui(**kwargs):
        called.update(kwargs)
        return 0

    monkeypatch.setattr(tui_module, "run_cotutorial_tui", fake_tui)
    assert main(["query", "--tui", "--runs-dir", str(runs_dir)]) == 0
    assert called["runs_dir"] == str(runs_dir)
