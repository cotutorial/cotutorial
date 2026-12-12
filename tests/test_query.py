from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from cotutorial.cli import main
from cotutorial.query import QueryBackendUnavailable, QueryOptions, format_result, query_runs, resolve_run_paths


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


class FakeBackend:
    """Test double for the external uribus modules; the real grammar is tested in uritime/uribus."""

    TuiState = SimpleNamespace

    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]
        self.last_call = None
        self.tui_kwargs = None

    def _import_backend(self):
        return self, self, self

    def read_records(self, paths, strict=False):
        rows = []
        for path in paths:
            rows.extend(json.loads(line) for line in Path(path).read_text().splitlines() if line.strip())
        return rows

    def normalize_record(self, record, strict=False):
        return dict(record)

    def query_paths(self, paths, sql, **options):
        self.last_call = {"paths": [str(path) for path in paths], "sql": sql, **options}
        rows = self.read_records(paths)
        status = options.get("status")
        if status:
            wanted = {status} if isinstance(status, str) else set(status)
            rows = [row for row in rows if row.get("status") in wanted]
        kind = options.get("kind")
        if kind:
            wanted = {kind} if isinstance(kind, str) else set(kind)
            rows = [row for row in rows if row.get("kind") in wanted]
        run_id = options.get("run_id")
        if run_id:
            rows = [row for row in rows if row.get("run_id") == run_id]
        lowered = sql.lower()
        status_match = re.search(r"status\s*=\s*'([^']+)'", lowered)
        if status_match:
            rows = [row for row in rows if row.get("status") == status_match.group(1)]
        if "group by kind" in lowered:
            counts = {}
            for row in rows:
                counts[row.get("kind")] = counts.get(row.get("kind"), 0) + 1
            rows = [{"kind": key, "n": value} for key, value in sorted(counts.items(), key=lambda item: -item[1])]
        else:
            for row in rows:
                row.setdefault("urt_at", f"2026-12-12T00:00:{row.get('urt', {}).get('at_us', 0) % 60:02d}Z")
                row.setdefault("at_us", row.get("urt", {}).get("at_us", 0))
        sort = options.get("sort")
        if sort:
            descending = sort.startswith("-")
            field = sort.lstrip("+-")
            rows.sort(key=lambda row: row.get(field) or row.get("at_us") or 0, reverse=descending)
        if options.get("limit") is not None:
            rows = rows[: options["limit"]]
        if "group by kind" not in lowered:
            projection = lowered.split(" from ", 1)[0][len("select"):].strip()
            if projection != "*":
                keys = [part.strip().split(" as ", 1)[0].strip() for part in projection.split(",")]
                rows = [{key: row.get(key) for key in keys} for row in rows]
        return SimpleNamespace(rows=rows)

    def format_rows(self, rows, fmt="table"):
        if fmt == "json":
            return json.dumps(list(rows), indent=2)
        if fmt == "jsonl":
            return "\n".join(json.dumps(row) for row in rows)
        if fmt == "csv":
            if not rows:
                return ""
            keys = list(rows[0])
            return "\n".join([",".join(keys), *(",".join(str(row.get(key, "")) for key in keys) for row in rows)])
        if not rows:
            return "(0 rows)"
        keys = list(rows[0])
        lines = ["  ".join(keys), "  ".join("-" * len(key) for key in keys)]
        lines.extend("  ".join(str(row.get(key, "")) for key in keys) for row in rows)
        lines.append(f"({len(rows)} rows)")
        return "\n".join(lines)

    def run_tui(self, **kwargs):
        self.tui_kwargs = kwargs
        return 0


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


@pytest.fixture()
def backend(monkeypatch):
    import cotutorial.query as query_module
    import cotutorial.tui as tui_module

    fake = FakeBackend([
        _record("evt-1", 1_700_000_000_000_000, kind="intent", status="planned", run_id="run-a"),
        _record("evt-2", 1_700_000_100_000_000, kind="log", status="failed", run_id="run-a"),
        _record("evt-3", 1_700_000_200_000_000, kind="log", status="succeeded", run_id="run-b"),
    ])
    monkeypatch.setattr(query_module, "_import_backend", fake._import_backend)
    monkeypatch.setattr(tui_module, "_import_backend", fake._import_backend)
    return fake


def test_resolve_and_query_runs(runs_dir: Path, backend):
    paths = resolve_run_paths(runs_dir=runs_dir)
    assert [path.name for path in paths] == ["run-a.uribus.jsonl", "run-b.uribus.jsonl"]
    result = query_runs(
        "select kind, count(*) as n from records group by kind order by n desc",
        runs_dir=runs_dir,
        options=QueryOptions(),
    )
    assert result.rows == [{"kind": "log", "n": 2}, {"kind": "intent", "n": 1}]
    filtered = query_runs("select event_id from records", runs_dir=runs_dir, options=QueryOptions(status=["failed"]))
    assert [row["event_id"] for row in filtered.rows] == ["evt-2"]
    latest = query_runs("select event_id from records", runs_dir=runs_dir, options=QueryOptions(sort="-urt_at", limit=1))
    assert [row["event_id"] for row in latest.rows] == ["evt-3"]
    assert "evt-3" in format_result(latest, "jsonl")
    assert backend.last_call["sql"] == "select event_id from records"
    assert backend.last_call["sort"] == "-urt_at"
    assert backend.last_call["limit"] == 1


def test_cli_table_and_jsonl(runs_dir: Path, backend, monkeypatch, capsys):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    assert main(["query", "select event_id, status from records order by urt_at"]) == 0
    out = capsys.readouterr().out
    assert "event_id" in out and "evt-3" in out and "(3 rows)" in out

    assert main(["query", "select event_id from records where status = 'failed'", "--jsonl"]) == 0
    line = capsys.readouterr().out.strip()
    assert json.loads(line)["event_id"] == "evt-2"


def test_cli_filters_and_sort(runs_dir: Path, backend, monkeypatch, capsys):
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

    monkeypatch.setattr(
        query_module,
        "_import_backend",
        lambda: (_ for _ in ()).throw(query_module.QueryBackendUnavailable("backend missing")),
    )
    assert main(["query", "select * from records"]) == 2
    assert "backend missing" in capsys.readouterr().err


def test_cli_tui_dispatch(runs_dir: Path, backend, monkeypatch):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(runs_dir))
    import cotutorial.tui as tui_module

    called = {}

    def fake_tui(**kwargs):
        called.update(kwargs)
        return 0

    monkeypatch.setattr(tui_module, "run_cotutorial_tui", fake_tui)
    assert main(["query", "--tui", "--runs-dir", str(runs_dir)]) == 0
    assert called["runs_dir"] == str(runs_dir)
