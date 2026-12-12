"""Cotutorial TUI adapter over the shared uribus.tui model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from cotutorial.query import QueryBackendUnavailable, _import_backend, default_runs_dir, resolve_run_paths


def load_run_rows(runs_dir: str | Path | None = None) -> list[dict[str, Any]]:
    paths = resolve_run_paths(runs_dir=runs_dir)
    if not paths:
        raise FileNotFoundError(f"No *.uribus.jsonl files under {Path(runs_dir).expanduser() if runs_dir else default_runs_dir()}")
    _query, records, _tui = _import_backend()
    return [records.normalize_record(row, strict=False) for row in records.read_records(paths, strict=False)]


def build_tui_state(
    rows: Iterable[dict[str, Any]],
    *,
    sort: str = "-urt_at",
    group_by_run: bool = False,
) -> Any:
    _query, _records, tui = _import_backend()
    state = tui.TuiState(
        rows=[dict(row) for row in rows],
        sort=sort,
        group_by_run=group_by_run,
        source_label="cotutorial UriBus",
    )
    return state


def run_cotutorial_tui(
    *,
    runs_dir: str | Path | None = None,
    refresh_seconds: float = 1.0,
    sort: str = "-urt_at",
    group_by_run: bool = False,
    export_path: str | Path = "cotutorial-export.jsonl",
) -> int:
    _query, _records, tui = _import_backend()
    return tui.run_tui(
        fetcher=lambda: load_run_rows(runs_dir),
        refresh_seconds=refresh_seconds,
        title="cotutorial UriBus",
        initial_sort=sort,
        group_by_run=group_by_run,
        export_path=export_path,
    )
