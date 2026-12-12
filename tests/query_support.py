"""Shared test helpers for the query adapter fakes."""

from __future__ import annotations

import json
from pathlib import Path


def read_jsonl_records(paths, strict: bool = False) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
        rows.extend(
            json.loads(line)
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return rows
