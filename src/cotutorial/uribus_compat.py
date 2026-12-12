"""Compatibility seam for the shared UriBus record helpers.

Cotutorial keeps a zero-dependency base install. When ``uritime-uribus`` is
available, the shared components are imported; otherwise the same small,
frozen helpers are used locally so existing installations keep working. The
fallback is the migration path, not a second query parser.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

try:
    from uribus.record_builder import normalize_ref
    from uribus.time import format_us, now_us, time_path
    from uribus.uri import clean_segment, parse_uri_parts

    SHARED_COMPONENTS = True
except ImportError:  # pragma: no cover - exercised when uritime-uribus is absent
    SHARED_COMPONENTS = False

    def now_us() -> int:
        return int(datetime.now(timezone.utc).timestamp() * 1_000_000)

    def format_us(ts_us: int | float | None) -> str | None:
        if ts_us is None:
            return None
        dt = datetime.fromtimestamp(float(ts_us) / 1_000_000, tz=timezone.utc)
        if dt.microsecond:
            return dt.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0") + "Z"
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def time_path(ts_us: int | float) -> str:
        dt = datetime.fromtimestamp(float(ts_us) / 1_000_000, tz=timezone.utc)
        return dt.strftime("t/%Y/%m/%d/%H/%M/%S.") + f"{dt.microsecond:06d}"

    def clean_segment(segment: str) -> str:
        cleaned = "".join(
            ch if ch.isalnum() or ch in "._-" else "-" for ch in str(segment).strip().lower()
        ).strip("-")
        return cleaned or "_"

    def parse_uri_parts(raw_uri: str) -> dict[str, Any]:
        parsed = urllib.parse.urlsplit(str(raw_uri).strip())
        scheme = (parsed.scheme or "proc").lower()
        service = (parsed.netloc or "local").lower()
        segments = [segment for segment in parsed.path.split("/") if segment]
        if parsed.fragment:
            process = "/".join(segments) if segments else "root"
            action = parsed.fragment
        elif len(segments) >= 2:
            process = "/".join(segments[:-1])
            action = segments[-1]
        elif len(segments) == 1:
            process = segments[0]
            action = "run"
        else:
            process = "root"
            action = "run"
        operation_segments = [
            clean_segment(scheme),
            clean_segment(service),
            *(clean_segment(segment) for segment in process.split("/") if segment),
            clean_segment(action),
        ]
        params = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=False))
        return {
            "raw": str(raw_uri).strip(),
            "op_path": "op/" + "/".join(operation_segments),
            "scheme": scheme,
            "service": service,
            "process": process,
            "action": action,
            "params": params,
        }

    def normalize_ref(ref: str | Mapping[str, Any], *, planned: bool) -> dict[str, Any]:
        if isinstance(ref, Mapping):
            urn = str(ref.get("urn") or "").strip()
            role = str(ref.get("role") or "primary")
            sensitivity = str(ref.get("sensitivity") or "internal")
        else:
            urn = str(ref).strip()
            role = "primary"
            sensitivity = "internal"
        return {
            "urn": urn,
            "role": role,
            "digest": None,
            "sensitivity": sensitivity,
            "planned": planned,
        }
