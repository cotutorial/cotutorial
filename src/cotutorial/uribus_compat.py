"""Shared UriBus record helpers used by cotutorial producers (required backend).

``uritime-uribus`` is a required dependency: cotutorial uses the shared record
builder, time helpers and URI decomposition directly, with the legacy v2
envelope for compatibility with existing streams.
"""

from __future__ import annotations

from typing import Any, Callable

from uribus.record_builder import build_record as _shared_build_record
from uribus.record_builder import normalize_ref
from uribus.time import format_us, now_us, time_path
from uribus.uri import clean_segment, parse_uri_parts

LEGACY_RECORD_SCHEMA = "uritime.urtlog.record/v2"
SHARED_COMPONENTS = True
SHARED_BUILDER = True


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
    custody: dict[str, Any] | None = None,
    actor: str = "cotutorial",
    anchor: str | None = None,
    at_us: int | None = None,
    event_id: str | None = None,
    redact: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Build a cotutorial-compatible v2 record through the shared builder."""
    rec = _shared_build_record(
        schema=LEGACY_RECORD_SCHEMA,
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
    if isinstance(custody, dict):
        commissioned_by = str(custody.get("commissioned_by") or actor).strip() or actor
        executed_by = str(custody.get("executed_by") or actor).strip() or actor
        norm_custody = {
            "commissioned_by": commissioned_by,
            "delegation_chain": [str(x).strip() for x in (custody.get("delegation_chain") or ()) if str(x).strip()],
            "executed_by": executed_by,
            "recipients": [str(x).strip() for x in (custody.get("recipients") or ()) if str(x).strip()],
        }
        rec["custody"] = norm_custody
        rec["owner_principal"] = commissioned_by
    return rec
