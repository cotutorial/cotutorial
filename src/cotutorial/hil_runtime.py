"""HiL actor timeline tracking, TellMesh dec_<id> deep-link helpers, and fail-closed grant execution."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from cotutorial import redact_secrets
from cotutorial.auth import verify_grant_receipt
from cotutorial.uribus_compat import build_cotutorial_record, now_us

HIL_TIMELINE_SCHEMA = "uritime.uribus.hil-timeline/v1"
REQUEST_ID_RE = re.compile(r"^(?:dec|pre)_[0-9a-f]{16}$")

_NATIVE_MAP = {
    "awaiting_human": ("awaiting_human", "awaiting_human"),
    "approved": ("approved", "human_decided"),
    "rejected": ("rejected", "human_decided"),
    "started": ("started", "dispatched"),
    "deployed": ("deployed", "deployed"),
    "verified": ("succeeded", "verified"),
    "failed": ("failed", "completed"),
}
_COMPAT_MAP = {
    "awaiting_human": ("unknown", "in_flight"),
    "approved": ("succeeded", "completed"),
    "rejected": ("failed", "completed"),
    "started": ("started", "started"),
    "deployed": ("succeeded", "completed"),
    "verified": ("succeeded", "completed"),
    "failed": ("failed", "completed"),
}


def build_tellmesh_decision_url(request_id: str, *, mode: str = "approve_and_execute") -> str:
    """Build a TellMesh permissions deep-link URL bound to a single request ID."""
    clean_id = str(request_id or "").strip()
    if not REQUEST_ID_RE.fullmatch(clean_id):
        raise ValueError(f"Invalid TellMesh decision request_id: {request_id!r}")
    query: Dict[str, str] = {"request": clean_id}
    if mode:
        query["mode"] = str(mode).strip()
    return f"https://tellmesh.com/login/permissions.html?{urllib.parse.urlencode(query)}"


def _urtlog_supports_hil_statuses() -> bool:
    try:
        from urtlog import dsl as urtlog_dsl  # type: ignore

        return {"awaiting_human", "approved", "rejected", "deployed"}.issubset(
            getattr(urtlog_dsl, "VALID_STATUSES", set())
        ) and {"awaiting_human", "human_decided", "dispatched", "deployed", "verified"}.issubset(
            getattr(urtlog_dsl, "VALID_STAGES", set())
        )
    except Exception:
        return False


def resolve_hil_status_stage(hil_status: str, *, native_urtlog: Optional[bool] = None) -> Tuple[str, str]:
    """Resolve wire (status, stage) using native HiL values when supported by urtlog, else v2 fallback."""
    key = str(hil_status or "").strip().lower()
    use_native = _urtlog_supports_hil_statuses() if native_urtlog is None else bool(native_urtlog)
    table = _NATIVE_MAP if use_native else _COMPAT_MAP
    return table.get(key, ("unknown", "in_flight") if not use_native else (key or "unknown", "completed"))


def create_tellmesh_decision_request(
    *,
    uri: str,
    effect: str,
    plan_hash: str,
    command_payload_sha256: str,
    run_id: str,
    step_id: str,
    summary: str,
    bearer_token: str = "",
    api_url: str = "https://tellmesh.com/login/permissions-api.php?action=request",
    http_post: Optional[Callable[[str, Dict[str, Any], Dict[str, str]], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Create a secret-free TellMesh decision request and return its dec_<16hex> link."""
    payload = {
        "uri": str(uri).strip(),
        "effect": str(effect or "exec").strip().lower(),
        "plan_hash": str(plan_hash).strip().lower(),
        "command_payload_sha256": str(command_payload_sha256).strip().lower(),
        "summary": str(summary or "")[:240],
        "source": "cotutorial",
        "payload": {"run_id": str(run_id), "step_id": str(step_id)},
    }
    headers: Dict[str, str] = {"Accept": "application/json", "Content-Type": "application/json"}
    if bearer_token.strip():
        headers["Authorization"] = f"Bearer {bearer_token.strip()}"
    try:
        if http_post is not None:
            resp = http_post(api_url, payload, headers)
        else:
            req = urllib.request.Request(
                api_url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10.0) as opened:
                resp = json.loads(opened.read().decode("utf-8"))
        item = resp.get("item") if isinstance(resp.get("item"), Mapping) else resp
        req_id = str((item or {}).get("request_id") or "").strip()
        if not REQUEST_ID_RE.fullmatch(req_id):
            return {"ok": False, "error": f"Invalid or missing request_id in TellMesh response: {req_id!r}"}
        return {
            "ok": True,
            "request_id": req_id,
            "decision_url": build_tellmesh_decision_url(req_id, mode="approve_and_execute"),
            "item": dict(item) if isinstance(item, Mapping) else {},
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def extract_hil_actor_timeline(records: Iterable[Mapping[str, Any]], *, run_id: Optional[str] = None) -> Dict[str, Any]:
    """Build chronological per-actor HiL timeline from UriBus records."""
    indexed: List[Tuple[int, int, Mapping[str, Any]]] = []
    for idx, rec in enumerate(records):
        if run_id is not None and str(rec.get("run_id") or "") != run_id:
            continue
        urt_obj = rec.get("urt") if isinstance(rec.get("urt"), Mapping) else {}
        at_us = int(urt_obj.get("at_us") or rec.get("at_us") or 0)
        indexed.append((at_us, idx, rec))
    indexed.sort(key=lambda item: (item[0], item[1]))

    events: List[Dict[str, Any]] = []
    actors_observed: List[str] = []
    seen_actors: set[str] = set()
    pending_steps: Dict[str, bool] = {}

    for at_us, _idx, rec in indexed:
        meta = rec.get("metadata") if isinstance(rec.get("metadata"), Mapping) else {}
        actor = str(rec.get("actor") or "").strip() or "unknown"
        if actor not in seen_actors:
            seen_actors.add(actor)
            actors_observed.append(actor)
        actor_kind = actor.split(":", 1)[0] if ":" in actor else "unknown"
        status = str(meta.get("hil_status") or rec.get("status") or "").strip().lower()
        stage = str(meta.get("hil_stage") or rec.get("stage") or "").strip().lower()
        if meta.get("awaiting_human") is True and status in {"", "unknown"}:
            status = "awaiting_human"
            stage = "awaiting_human"
        step_id = meta.get("step_id")
        uri_raw = rec.get("uri", {}).get("raw") if isinstance(rec.get("uri"), Mapping) else rec.get("uri")
        step_key = str(step_id) if step_id is not None else str(uri_raw or "")
        if status == "awaiting_human" or stage == "awaiting_human":
            pending_steps[step_key] = True
        elif status in {"approved", "rejected", "deployed", "succeeded", "failed", "canceled"} or stage in {
            "human_decided",
            "deployed",
            "verified",
        }:
            pending_steps[step_key] = False

        urt_obj = rec.get("urt") if isinstance(rec.get("urt"), Mapping) else {}
        raw_custody = rec.get("custody") if isinstance(rec.get("custody"), Mapping) else {}
        events.append(
            {
                "event_id": rec.get("event_id") or "",
                "at_us": at_us,
                "urt_at": urt_obj.get("at"),
                "actor": actor,
                "actor_kind": actor_kind,
                "kind": rec.get("kind") or "",
                "status": status,
                "stage": stage,
                "step_id": step_id,
                "request_id": meta.get("request_id"),
                "receipt_id": meta.get("receipt_id"),
                "causation_id": rec.get("causation_id"),
                "custody": {
                    "commissioned_by": raw_custody.get("commissioned_by"),
                    "executed_by": raw_custody.get("executed_by"),
                    "delegation_chain": list(raw_custody.get("delegation_chain") or ()),
                },
                "uri": uri_raw,
                "summary": rec.get("summary") or "",
            }
        )

    deployed = any(ev["status"] == "deployed" or ev["stage"] == "deployed" for ev in events)
    verified = any(ev["stage"] == "verified" and ev["status"] == "succeeded" for ev in events)
    return {
        "schema": HIL_TIMELINE_SCHEMA,
        "run_id": run_id,
        "deployed": deployed,
        "verified": verified,
        "awaiting_human": any(pending_steps.values()),
        "actors_observed": actors_observed,
        "event_count": len(events),
        "events": events,
    }


def _default_run_cmd(argv: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _hil_actor(raw: str, default_kind: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return f"{default_kind}:unknown"
    if text.startswith("pa:"):
        return f"{default_kind}:{text}"
    return text if ":" in text else f"{default_kind}:{text}"


def execute_approved_hil_decision(
    *,
    run_id: str,
    step_id: str,
    uri: str,
    commands: Sequence[str],
    expected_plan_hash: str,
    decision_item: Mapping[str, Any],
    await_event_id: Optional[str] = None,
    requested_by: str = "agent:cotutorial",
    verify_command: Optional[str] = None,
    native_urtlog: Optional[bool] = None,
    run_cmd: Optional[Callable[[List[str]], Tuple[int, str, str]]] = None,
    hmac_secret: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate an approved TellMesh decision + tmrcpt1 grant, execute commands, and emit full HiL actor events."""
    events: List[Dict[str, Any]] = []
    if str(decision_item.get("status") or "").strip().lower() != "approved":
        return {"ok": False, "deployed": False, "verified": False, "error": "Decision is not approved", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}
    actual_hash = str(decision_item.get("plan_hash") or "").strip().lower()
    if not actual_hash or actual_hash != str(expected_plan_hash).strip().lower():
        return {"ok": False, "deployed": False, "verified": False, "error": "Decision plan_hash mismatch", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}

    decided_by_raw = str(decision_item.get("decided_by") or "").strip()
    if not decided_by_raw:
        return {"ok": False, "deployed": False, "verified": False, "error": "Decision missing decided_by", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}
    req_actor = _hil_actor(requested_by, "agent")
    human_actor = _hil_actor(decided_by_raw, "human")
    if decided_by_raw == str(requested_by).strip() or human_actor == req_actor:
        return {"ok": False, "deployed": False, "verified": False, "error": "Self-approval forbidden", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}

    receipt_token = str(decision_item.get("approval_receipt") or "").strip()
    verify_grant_receipt(receipt_token, required_effect="exec", hmac_secret=hmac_secret)
    receipt_id = str(decision_item.get("receipt_id") or "") or None
    request_id = str(decision_item.get("request_id") or "") or None
    custody = {
        "commissioned_by": req_actor,
        "delegation_chain": [req_actor, human_actor],
        "executed_by": human_actor,
        "recipients": [req_actor],
    }

    base_at = now_us()
    app_st, app_sg = resolve_hil_status_stage("approved", native_urtlog=native_urtlog)
    approved_ev = build_cotutorial_record(
        kind="log",
        uri=uri,
        status=app_st,
        stage=app_sg,
        actor=human_actor,
        run_id=run_id,
        causation_id=await_event_id,
        custody=custody,
        summary=f"Approved HiL step {step_id} by {human_actor}",
        metadata={"step_id": step_id, "hil_status": "approved", "hil_stage": "human_decided", "request_id": request_id, "receipt_id": receipt_id},
        at_us=base_at,
        redact=redact_secrets,
    )
    events.append(approved_ev)

    st_st, st_sg = resolve_hil_status_stage("started", native_urtlog=native_urtlog)
    exec_custody = {**custody, "executed_by": "executor:cotutorial-shell"}
    started_ev = build_cotutorial_record(
        kind="log",
        uri=uri,
        status=st_st,
        stage=st_sg,
        actor="executor:cotutorial-shell",
        run_id=run_id,
        causation_id=approved_ev["event_id"],
        custody=exec_custody,
        summary=f"Dispatched {len(commands)} approved command(s) for {step_id}",
        metadata={"step_id": step_id, "hil_status": "started", "hil_stage": "dispatched", "request_id": request_id, "receipt_id": receipt_id},
        at_us=base_at + 1000,
        redact=redact_secrets,
    )
    events.append(started_ev)

    runner = run_cmd or _default_run_cmd
    for idx, cmd in enumerate(commands):
        argv = shlex.split(str(cmd))
        if not argv:
            fail_st, fail_sg = resolve_hil_status_stage("failed", native_urtlog=native_urtlog)
            fail_ev = build_cotutorial_record(
                kind="log", uri=uri, status=fail_st, stage=fail_sg, actor="executor:cotutorial-shell",
                run_id=run_id, causation_id=started_ev["event_id"], custody=exec_custody,
                summary=f"Empty command refused for {step_id}",
                metadata={"step_id": step_id, "hil_status": "failed", "hil_stage": "completed", "request_id": request_id, "receipt_id": receipt_id},
                at_us=base_at + 2000 + idx, redact=redact_secrets,
            )
            events.append(fail_ev)
            return {"ok": False, "deployed": False, "verified": False, "error": "Empty command", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}
        rc, _stdout, stderr = runner(argv)
        if rc != 0:
            fail_st, fail_sg = resolve_hil_status_stage("failed", native_urtlog=native_urtlog)
            fail_ev = build_cotutorial_record(
                kind="log", uri=uri, status=fail_st, stage=fail_sg, actor="executor:cotutorial-shell",
                run_id=run_id, causation_id=started_ev["event_id"], custody=exec_custody,
                summary=f"Command failed (exit={rc}): {stderr[:160]}",
                metadata={"step_id": step_id, "hil_status": "failed", "hil_stage": "completed", "exit_code": rc, "request_id": request_id, "receipt_id": receipt_id},
                at_us=base_at + 2000 + idx, redact=redact_secrets,
            )
            events.append(fail_ev)
            return {"ok": False, "deployed": False, "verified": False, "error": f"Command exited {rc}", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}

    dep_st, dep_sg = resolve_hil_status_stage("deployed", native_urtlog=native_urtlog)
    deployed_ev = build_cotutorial_record(
        kind="log",
        uri=uri,
        status=dep_st,
        stage=dep_sg,
        actor="executor:cotutorial-shell",
        run_id=run_id,
        causation_id=started_ev["event_id"],
        custody=exec_custody,
        outputs=[f"urn:cotutorial:deployed:{run_id}:{step_id}"],
        summary=f"Deployed {step_id} cleanly",
        metadata={"step_id": step_id, "hil_status": "deployed", "hil_stage": "deployed", "request_id": request_id, "receipt_id": receipt_id},
        at_us=base_at + 3000,
        redact=redact_secrets,
    )
    events.append(deployed_ev)

    verified = False
    if verify_command:
        v_argv = shlex.split(verify_command)
        v_rc, _v_out, v_err = runner(v_argv)
        if v_rc != 0:
            fail_st, fail_sg = resolve_hil_status_stage("failed", native_urtlog=native_urtlog)
            v_fail = build_cotutorial_record(
                kind="log", uri=uri, status=fail_st, stage=fail_sg, actor="verifier:cotutorial-probe",
                run_id=run_id, causation_id=deployed_ev["event_id"], custody={**custody, "executed_by": "verifier:cotutorial-probe"},
                summary=f"Verification failed (exit={v_rc}): {v_err[:160]}",
                metadata={"step_id": step_id, "hil_status": "failed", "hil_stage": "completed", "exit_code": v_rc},
                at_us=base_at + 4000, redact=redact_secrets,
            )
            events.append(v_fail)
            return {"ok": False, "deployed": True, "verified": False, "error": f"Verification exited {v_rc}", "events": events, "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id)}
        ver_st, ver_sg = resolve_hil_status_stage("verified", native_urtlog=native_urtlog)
        ver_ev = build_cotutorial_record(
            kind="log",
            uri=uri,
            status=ver_st,
            stage=ver_sg,
            actor="verifier:cotutorial-probe",
            run_id=run_id,
            causation_id=deployed_ev["event_id"],
            custody={**custody, "executed_by": "verifier:cotutorial-probe"},
            summary=f"Verified {step_id} after deploy",
            metadata={"step_id": step_id, "hil_status": "succeeded", "hil_stage": "verified", "request_id": request_id, "receipt_id": receipt_id},
            at_us=base_at + 4000,
            redact=redact_secrets,
        )
        events.append(ver_ev)
        verified = True

    return {
        "ok": True,
        "deployed": True,
        "verified": verified,
        "events": events,
        "hil_timeline": extract_hil_actor_timeline(events, run_id=run_id),
    }
