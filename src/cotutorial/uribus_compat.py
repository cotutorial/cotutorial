"""Compatibility seam for the shared UriBus record helpers.

Cotutorial keeps a zero-dependency base install. When ``uritime-uribus`` is
available, the shared components are imported; otherwise the same small,
frozen helpers and the legacy record builder are used locally so existing
installations keep working. The fallback is the migration path, not a second
query parser.
"""

from __future__ import annotations

import hashlib
import json
import urllib.parse
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Callable

LEGACY_RECORD_SCHEMA = "uritime.urtlog.record/v2"

try:
    from uribus.record_builder import build_record as _shared_build_record
    from uribus.record_builder import normalize_ref
    from uribus.time import format_us, now_us, time_path
    from uribus.uri import clean_segment, parse_uri_parts

    SHARED_COMPONENTS = True
    SHARED_BUILDER = True
except ImportError:  # pragma: no cover - exercised when uritime-uribus is absent
    SHARED_COMPONENTS = False
    SHARED_BUILDER = False
    _shared_build_record = None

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


DSL_KIND_PREFIXES = {
    "log": "LOG",
    "intent": "PLAN",
    "template": "TEMPLATE",
    "trigger": "TRIGGER",
    "sensor": "SENSOR",
}
_DEFAULT_STATUS_BY_KIND = {
    "log": "succeeded",
    "intent": "planned",
    "template": "active",
    "trigger": "armed",
    "sensor": "ok",
}


def _redact_value(value: Any, redact: Callable[[str], str] | None) -> Any:
    if redact is None:
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_value(item, redact) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact_value(item, redact) for key, item in value.items()}
    return value


def _fallback_build_record(
    *,
    kind: str,
    uri: str,
    status: str | None = None,
    summary: str = "",
    source: str = "cotutorial",
    inputs: Any = (),
    outputs: Any = (),
    run_id: str | None = None,
    parent_run_id: str | None = None,
    causation_id: str | None = None,
    stage: str | None = None,
    log_type: str | None = None,
    metadata: dict[str, Any] | None = None,
    actor: str = "cotutorial",
    anchor: str | None = None,
    at_us: int | None = None,
    event_id: str | None = None,
    redact: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    norm_kind = kind.strip().lower()
    if norm_kind == "plan":
        norm_kind = "intent"
    elif norm_kind == "flow":
        norm_kind = "template"
    if norm_kind not in DSL_KIND_PREFIXES:
        raise ValueError(f"Unsupported UriBus kind: {kind!r}")

    eff_status = (status or _DEFAULT_STATUS_BY_KIND[norm_kind]).strip().lower()
    eff_at = now_us() if at_us is None else int(at_us)
    eff_anchor = anchor
    if eff_anchor is None and norm_kind in {"template", "trigger", "sensor"}:
        eff_anchor = {"template": "template", "trigger": "reactive", "sensor": "sensor"}[norm_kind]

    if stage is None:
        eff_stage = {
            "intent": "commissioned",
            "template": "defined",
            "trigger": "fired" if eff_status == "fired" else "armed",
            "sensor": "observed",
            "log": "started" if eff_status == "started" else "completed",
        }[norm_kind]
    else:
        eff_stage = stage

    eff_log_type = log_type or {
        "intent": "lifecycle",
        "log": "lifecycle",
        "template": "template",
        "trigger": "trigger",
        "sensor": "sensor",
    }[norm_kind]

    planned = norm_kind in {"intent", "template"}
    uri_obj = parse_uri_parts(uri)
    in_refs = [normalize_ref(ref, planned=planned) for ref in inputs]
    out_refs = [normalize_ref(ref, planned=planned) for ref in outputs]
    identifier = event_id or (
        "evt-"
        + hashlib.sha256(
            json.dumps(
                {
                    "kind": norm_kind,
                    "uri": uri_obj["raw"],
                    "at_us": eff_at,
                    "run": run_id,
                    "cause": causation_id,
                    "status": eff_status,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:16]
    )

    at_iso = format_us(eff_at)
    prefix = DSL_KIND_PREFIXES[norm_kind]
    urt_parts = [f"at={at_iso}"]
    if eff_anchor:
        urt_parts.append(f"anchor={eff_anchor}")
    in_str = ", ".join(ref["urn"] for ref in in_refs) if in_refs else "none"
    out_str = ", ".join(ref["urn"] for ref in out_refs) if out_refs else "none"
    dsl = (
        f"{prefix} URT({', '.join(urt_parts)}) URI({uri_obj['raw']}) "
        f"URN_IN({in_str}) URN_OUT({out_str}) STATUS({eff_status})"
    )

    return {
        "schema": LEGACY_RECORD_SCHEMA,
        "event_id": identifier,
        "kind": norm_kind,
        "source": source,
        "urt": {
            "kind": "relative" if eff_anchor else "instant",
            "at": at_iso,
            "at_us": eff_at,
            "time_path": time_path(eff_at),
            "start": None,
            "end": None,
            "step_seconds": 0,
            "anchor": eff_anchor,
            "tzid": "UTC",
            "urt_uri": f"urt:v1:instant:{at_iso}",
        },
        "uri": uri_obj,
        "inputs": in_refs,
        "outputs": out_refs,
        "status": eff_status,
        "stage": eff_stage,
        "log_type": eff_log_type,
        "log_urn": None,
        "run_id": run_id,
        "parent_run_id": parent_run_id,
        "call_path": f"/{run_id}/{eff_stage}" if run_id else f"/{identifier}",
        "custody": {
            "commissioned_by": actor,
            "delegation_chain": [],
            "executed_by": actor,
            "recipients": [],
        },
        "repository": None,
        "actor": actor,
        "sensitivity": "internal",
        "owner_principal": actor,
        "causation_id": causation_id,
        "summary": _redact_value(summary, redact) if summary else f"{prefix} {uri_obj['raw']}",
        "metadata": _redact_value(dict(metadata or {}), redact),
        "dsl": dsl,
    }


def build_cotutorial_record(
    *,
    kind: str,
    uri: str,
    status: str | None = None,
    summary: str = "",
    source: str = "cotutorial",
    inputs: Any = (),
    outputs: Any = (),
    run_id: str | None = None,
    parent_run_id: str | None = None,
    causation_id: str | None = None,
    stage: str | None = None,
    log_type: str | None = None,
    metadata: dict[str, Any] | None = None,
    actor: str = "cotutorial",
    anchor: str | None = None,
    at_us: int | None = None,
    event_id: str | None = None,
    redact: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Build a cotutorial-compatible v2 record through the shared builder when present."""
    options = dict(
        kind=kind,
        uri=uri,
        status=status,
        summary=summary,
        source=source,
        inputs=inputs,
        outputs=outputs,
        run_id=run_id,
        parent_run_id=parent_run_id,
        causation_id=causation_id,
        stage=stage,
        log_type=log_type,
        metadata=metadata,
        actor=actor,
        anchor=anchor,
        at_us=at_us,
        event_id=event_id,
        redact=redact,
    )
    if _shared_build_record is not None:
        return _shared_build_record(schema=LEGACY_RECORD_SCHEMA, **options)
    return _fallback_build_record(**options)
