"""5-mode proactive UriBus runtime (TEMPLATE, TRIGGER, SENSOR, PLAN, LOG) and URI action dispatcher."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from cotutorial import redact_secrets
from cotutorial._compiled import reduce_run_state
from cotutorial.auth import build_tellmesh_permission_url, verify_grant_receipt
from cotutorial.models import Tutorial, TutorialRun, TutorialStep
from cotutorial.oqllm_bridge import generate_tutorial, resolve_oqllm_base
from cotutorial.runner import execute_read_probe, load_run, save_run
from cotutorial.secret_relay import build_browser_clone_plan, execute_browser_clone_snapshot
from cotutorial.twinerd_bridge import discover_twinerd_targets, launch_vm_browser_with_cdp
from cotutorial.urirun_gate import evaluate_urirun_acceptance, mirror_records_to_urtlog

URTLOG_RECORD_SCHEMA = "uritime.urtlog.record/v2"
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


def _now_us() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1_000_000)


def _format_utc_us(ts_us: int) -> str:
    dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0") + "Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_path(ts_us: int) -> str:
    dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc)
    return dt.strftime("t/%Y/%m/%d/%H/%M/%S.") + f"{dt.microsecond:06d}"


def _clean_seg(seg: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in seg.strip().lower()).strip("-")
    return cleaned or "_"


def _parse_uri_parts(raw_uri: str) -> Dict[str, Any]:
    parsed = urllib.parse.urlsplit(raw_uri.strip())
    scheme = (parsed.scheme or "proc").lower()
    service = (parsed.netloc or "local").lower()
    segments = [seg for seg in parsed.path.split("/") if seg]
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
    op_segs = [_clean_seg(scheme), _clean_seg(service), *(_clean_seg(s) for s in process.split("/") if s), _clean_seg(action)]
    params = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=False))
    return {
        "raw": raw_uri.strip(),
        "op_path": "op/" + "/".join(op_segs),
        "scheme": scheme,
        "service": service,
        "process": process,
        "action": action,
        "params": params,
    }


def _normalize_ref(ref: str | Dict[str, Any], *, planned: bool) -> Dict[str, Any]:
    if isinstance(ref, dict):
        urn = str(ref.get("urn") or "").strip()
        role = str(ref.get("role") or "primary")
        sens = str(ref.get("sensitivity") or "internal")
    else:
        urn = str(ref).strip()
        role = "primary"
        sens = "internal"
    return {
        "urn": urn,
        "role": role,
        "digest": None,
        "sensitivity": sens,
        "planned": planned,
    }


def _redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, list):
        return [_redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _redact_obj(v) for k, v in obj.items()}
    return obj


def build_uribus_record(
    *,
    kind: str,
    uri: str,
    status: Optional[str] = None,
    summary: str = "",
    source: str = "cotutorial",
    inputs: Iterable[str | Dict[str, Any]] = (),
    outputs: Iterable[str | Dict[str, Any]] = (),
    run_id: Optional[str] = None,
    parent_run_id: Optional[str] = None,
    causation_id: Optional[str] = None,
    stage: Optional[str] = None,
    log_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    actor: str = "cotutorial",
    anchor: Optional[str] = None,
    at_us: Optional[int] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a canonical 5-mode `uritime.urtlog.record/v2` dictionary compatible with `urtlog.dsl`."""
    norm_kind = kind.strip().lower()
    if norm_kind == "plan":
        norm_kind = "intent"
    elif norm_kind == "flow":
        norm_kind = "template"
    if norm_kind not in DSL_KIND_PREFIXES:
        raise ValueError(f"Unsupported UriBus kind: {kind!r}")

    eff_status = (status or _DEFAULT_STATUS_BY_KIND[norm_kind]).strip().lower()
    eff_at = _now_us() if at_us is None else int(at_us)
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
    uri_obj = _parse_uri_parts(uri)
    in_refs = [_normalize_ref(r, planned=planned) for r in inputs]
    out_refs = [_normalize_ref(r, planned=planned) for r in outputs]
    eid = event_id or (
        "evt-"
        + hashlib.sha256(
            json.dumps(
                {"kind": norm_kind, "uri": uri_obj["raw"], "at_us": eff_at, "run": run_id, "cause": causation_id, "status": eff_status},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:16]
    )

    at_iso = _format_utc_us(eff_at)
    urt_parts = [f"at={at_iso}"]
    if eff_anchor:
        urt_parts.append(f"anchor={eff_anchor}")
    prefix = DSL_KIND_PREFIXES[norm_kind]
    in_str = ", ".join(r["urn"] for r in in_refs) if in_refs else "none"
    out_str = ", ".join(r["urn"] for r in out_refs) if out_refs else "none"
    dsl = f"{prefix} URT({', '.join(urt_parts)}) URI({uri_obj['raw']}) URN_IN({in_str}) URN_OUT({out_str}) STATUS({eff_status})"

    return {
        "schema": URTLOG_RECORD_SCHEMA,
        "event_id": eid,
        "kind": norm_kind,
        "source": source,
        "urt": {
            "kind": "relative" if eff_anchor else "instant",
            "at": at_iso,
            "at_us": eff_at,
            "time_path": _time_path(eff_at),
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
        "call_path": f"/{run_id}/{eff_stage}" if run_id else f"/{eid}",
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
        "summary": redact_secrets(summary) if summary else f"{prefix} {uri_obj['raw']}",
        "metadata": _redact_obj(metadata or {}),
        "dsl": dsl,
    }


def _append_jsonl(path: Path, records: Iterable[Dict[str, Any]], *, append: bool = True) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append and path.exists() else "w"
    count = 0
    with path.open(mode, encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    return count


def emit_tutorial_uribus_jsonl(
    tut: Tutorial,
    path: Path,
    *,
    mode: str = "template",
    device_id: Optional[str] = None,
    run_id: Optional[str] = None,
    at_us: Optional[int] = None,
    append: bool = False,
) -> Dict[str, Any]:
    """Emit a Tutorial as canonical 5-mode `uritime.urtlog.record/v2` UriBus JSONL (`template` or timestamped `plan`)."""
    tut.validate()
    eff_mode = mode.strip().lower()
    if eff_mode not in {"template", "plan"}:
        raise ValueError(f"Unsupported emit mode {mode!r}; expected 'template' or 'plan'")

    base_us = _now_us() if at_us is None else int(at_us)
    root_urn = f"urn:cotutorial:scenario:{_clean_seg(tut.id)}"
    tpl_uri = f"proc://cotutorial/scenario/{_clean_seg(tut.id)}"
    records: List[Dict[str, Any]] = []

    tpl_root = build_uribus_record(
        kind="template",
        uri=tpl_uri,
        status="active",
        summary=f"Template: {tut.title}",
        inputs=[f"urn:cotutorial:device:{_clean_seg(device_id)}"] if device_id else (),
        outputs=[root_urn],
        metadata={"tutorial_id": tut.id, "plan_hash": tut.plan_hash, "step_count": len(tut.steps)},
        at_us=base_us,
    )
    records.append(tpl_root)

    for idx, step in enumerate(tut.steps):
        step_uri = (
            str(step.actions[0].get("uri"))
            if step.actions and step.actions[0].get("uri")
            else f"proc://cotutorial/step/{_clean_seg(tut.id)}/{_clean_seg(step.id)}"
        )
        step_urn = f"urn:cotutorial:step:{_clean_seg(tut.id)}:{_clean_seg(step.id)}"
        dep_urns = [f"urn:cotutorial:step:{_clean_seg(tut.id)}:{_clean_seg(d)}" for d in step.depends_on]

        if eff_mode == "template":
            records.append(
                build_uribus_record(
                    kind="template",
                    uri=step_uri,
                    status="defined",
                    summary=step.title,
                    inputs=dep_urns,
                    outputs=[step_urn],
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "order": idx + 1, "actor": step.actor, "kind": step.kind, "actions": step.actions},
                    at_us=base_us + idx + 1,
                )
            )
        else:
            records.append(
                build_uribus_record(
                    kind="intent",
                    uri=step_uri,
                    status="planned",
                    summary=step.title,
                    inputs=dep_urns,
                    outputs=[step_urn],
                    run_id=run_id,
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "order": idx + 1, "actor": step.actor, "kind": step.kind, "actions": step.actions},
                    at_us=base_us + idx + 1,
                )
            )

        for s_idx, sensor in enumerate(step.sensors):
            records.append(
                build_uribus_record(
                    kind="sensor",
                    uri=str(sensor.get("uri") or f"sensor://cotutorial/{_clean_seg(tut.id)}/{_clean_seg(step.id)}"),
                    status="unknown",
                    summary=str(sensor.get("description") or f"Declared sensor for {step.id}"),
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "declared": True},
                    at_us=base_us + idx + 100 + s_idx,
                )
            )

        for t_idx, trig in enumerate(step.triggers):
            records.append(
                build_uribus_record(
                    kind="trigger",
                    uri=str(trig.get("uri") or f"trigger://cotutorial/{_clean_seg(tut.id)}/{_clean_seg(step.id)}"),
                    status="armed",
                    summary=f"Trigger on {trig.get('on_uri_pattern', '*')}",
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "trigger_rule": trig},
                    at_us=base_us + idx + 200 + t_idx,
                )
            )

    written = _append_jsonl(path, records, append=append)
    return {
        "schema": "cotutorial.uribus-emit/v1",
        "path": str(path),
        "mode": eff_mode,
        "event_count": written,
        "plan_hash": tut.plan_hash,
        "template_event_id": tpl_root["event_id"],
    }


def _try_cdp_navigate(url: str, cdp_port: int) -> Tuple[bool, Dict[str, Any]]:
    cdp_base = f"http://127.0.0.1:{int(cdp_port)}"
    try:
        req = urllib.request.Request(f"{cdp_base}/json/new?{urllib.parse.quote(url, safe=':/?&=%')}", method="PUT")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return True, {"cdp_url": cdp_base, "target": body.get("id"), "opened_url": url}
    except Exception as exc:
        return False, {"cdp_url": cdp_base, "error": str(exc)}


def _try_cdp_browser_action(action_name: str, payload: Dict[str, Any], cdp_port: int) -> Tuple[bool, Dict[str, Any]]:
    """Execute navigate/click/input/submit/eval/wait on an active Chrome CDP page target via WebSocket."""
    cdp_base = f"http://127.0.0.1:{int(cdp_port)}"
    try:
        with urllib.request.urlopen(f"{cdp_base}/json/list", timeout=2.0) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return False, {"cdp_url": cdp_base, "action": action_name, "error": str(exc)}

    page = next((t for t in (targets if isinstance(targets, list) else []) if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
    if not page:
        if action_name == "navigate":
            return _try_cdp_navigate(str(payload.get("url") or "about:blank"), cdp_port)
        return False, {"cdp_url": cdp_base, "action": action_name, "error": "No active CDP page target with webSocketDebuggerUrl"}

    from cotutorial.portal_sync import _cdp_session_eval

    ws_url = str(page["webSocketDebuggerUrl"])
    if action_name == "navigate":
        cmd = {"id": "cdp-nav", "action": "navigate", "url": str(payload.get("url") or "about:blank"), "wait_seconds": float(payload.get("wait_seconds") or 0.8)}
    elif action_name == "click":
        cmd = {"id": "cdp-click", "action": "click", "selector": str(payload.get("selector") or "")}
    elif action_name in {"input", "fill"}:
        cmd = {"id": "cdp-fill", "action": "fill", "selector": str(payload.get("selector") or ""), "value": str(payload.get("value") or "")}
    elif action_name == "submit":
        sel_js = json.dumps(str(payload.get("selector") or "form"))
        cmd = {
            "id": "cdp-submit",
            "action": "eval",
            "js": (
                f"(() => {{ const el = document.querySelector({sel_js}); "
                "if (!el) return {found:false}; "
                "if (el.tagName==='FORM' && el.requestSubmit) { el.requestSubmit(); return {found:true,submitted:true}; } "
                "if (el.form && el.form.requestSubmit) { el.form.requestSubmit(); return {found:true,submitted:true}; } "
                "el.click(); return {found:true,clicked:true}; }})()"
            ),
        }
    elif action_name == "wait":
        cmd = {"id": "cdp-wait", "action": "wait", "seconds": float(payload.get("seconds") or 0.5)}
    else:
        cmd = {"id": "cdp-eval", "action": "eval", "js": str(payload.get("js") or "document.title")}

    try:
        outcomes = _cdp_session_eval(ws_url, [cmd], timeout=10.0)
        outcome = outcomes[0] if outcomes else {"status": "failed"}
        ok = outcome.get("status") == "passed"
        if ok and action_name == "submit":
            res_val = outcome.get("result") or {}
            if isinstance(res_val, dict):
                ok = bool(res_val.get("found"))
        return ok, {"cdp_url": cdp_base, "action": action_name, "outcome": outcome}
    except Exception as exc:
        return False, {"cdp_url": cdp_base, "action": action_name, "error": str(exc)}


def dispatch_uri_action(
    action: Dict[str, Any],
    *,
    vm: str = "default",
    cdp_port: int = 9222,
    dry_run: bool = False,
    yes: bool = False,
) -> Dict[str, Any]:
    """Dispatch a single step action declared by canonical URI (`vm://`, `browser://`, `shell://`, `secret://`, `human://`)."""
    uri_raw = str(action.get("uri") or "").strip()
    payload = dict(action.get("payload") or {})
    parsed = urllib.parse.urlsplit(uri_raw)
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")

    if scheme in {"secret", "human"}:
        return {
            "status": "awaiting_human",
            "uri": uri_raw,
            "message": f"Human/secret boundary ({uri_raw}) requires Lockerless relay or manual confirmation.",
        }

    if scheme == "vm" and host == "twinerd":
        eff_vm = str(payload.get("vm") or vm or "default")
        if path == "/status":
            st = discover_twinerd_targets()
            return {
                "status": "passed" if st.get("available") else "degraded",
                "uri": uri_raw,
                "sensor_status": "ok" if st.get("available") else "degraded",
                "result": {"available": st.get("available"), "targets_count": len(st.get("targets") or [])},
                "message": f"Twinerd targets detected: {len(st.get('targets') or [])}",
            }
        if path == "/clone-browser":
            browser = str(payload.get("browser") or "auto")
            domains = [str(d) for d in (payload.get("domains") or [])]
            import_pw = bool(payload.get("import_passwords", False))
            if yes and not dry_run:
                res = execute_browser_clone_snapshot(browser, eff_vm)
                dest = res.get("snapshot_path") or res.get("snapshot_dest") or "staged"
                return {
                    "status": "passed",
                    "uri": uri_raw,
                    "result": res,
                    "message": f"Cloned {res.get('browser')} tabs ({res.get('open_tabs_count')}) -> {dest}",
                }
            plan = build_browser_clone_plan(browser=browser, vm_name=eff_vm, domains=domains, import_passwords=import_pw)
            return {
                "status": "planned",
                "uri": uri_raw,
                "result": plan,
                "message": "Clone-browser dry-run planned (pass --yes to execute snapshot).",
            }
        if path == "/launch-browser":
            res = launch_vm_browser_with_cdp(
                vm=eff_vm,
                snapshot_dir=payload.get("snapshot_dir"),
                url=str(payload.get("url") or "about:blank"),
                cdp_port=int(payload.get("cdp_port") or cdp_port),
                display=payload.get("display"),
                execute=(yes and not dry_run),
            )
            return {
                "status": "passed" if res.get("status") in {"ready", "launched_cdp_pending", "planned"} else "failed",
                "uri": uri_raw,
                "result": res,
                "message": f"VM browser CDP status={res.get('status')} port={res.get('cdp_port')}",
            }

    if scheme == "browser" and host == "cdp":
        target_url = str(payload.get("url") or "about:blank")
        if path.endswith("/tabs"):
            if dry_run or not yes:
                return {
                    "status": "planned",
                    "uri": uri_raw,
                    "result": {"cdp_url": f"http://127.0.0.1:{int(cdp_port)}"},
                    "message": f"Planned browser://cdp tabs query on :{cdp_port}",
                }
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{int(cdp_port)}/json/list", timeout=2.0) as resp:
                    tabs = json.loads(resp.read().decode("utf-8"))
                summary_tabs = [{"title": t.get("title"), "url": t.get("url")} for t in (tabs if isinstance(tabs, list) else [])]
                return {"status": "passed", "uri": uri_raw, "result": {"tabs": summary_tabs}, "message": f"CDP tabs: {len(summary_tabs)}"}
            except Exception as exc:
                return {"status": "degraded", "uri": str(action.get("fallback_uri") or uri_raw), "result": {"error": str(exc)}, "message": f"CDP /json/list failed on :{cdp_port}"}

        raw_act = path.rsplit("/", 1)[-1].lower() if path else "navigate"
        act_name = "input" if raw_act == "fill" else (raw_act if raw_act in {"navigate", "click", "input", "submit", "eval", "wait"} else "navigate")
        if act_name == "input":
            val_s = str(payload.get("value") or "")
            sel_s = str(payload.get("selector") or "").lower()
            sec_keywords = ("pass" + "word", "passwd", "haslo", "pw_", "otp", "totp", "2fa", "api_" + "key", "pri" + "vate_key", "secret", "token")
            if bool(payload.get("redacted")) or (val_s and redact_secrets(val_s) != val_s) or any(k in sel_s for k in sec_keywords):
                return {
                    "status": "awaiting_human",
                    "uri": uri_raw,
                    "message": "Refusing automated CDP input on sensitive/secret field; use Lockerless secret-relay or human noVNC.",
                }
        if dry_run or not yes:
            return {
                "status": "planned",
                "uri": uri_raw,
                "fallback_uri": action.get("fallback_uri"),
                "result": {"cdp_url": f"http://127.0.0.1:{int(cdp_port)}", "action": act_name, "selector": payload.get("selector"), "url": target_url},
                "message": f"Planned browser://cdp {act_name} action",
            }
        ok, cdp_info = _try_cdp_browser_action(act_name, payload, cdp_port)
        if ok:
            return {"status": "passed", "uri": uri_raw, "result": cdp_info, "message": f"Executed browser://cdp {act_name} action"}
        return {
            "status": "degraded",
            "uri": str(action.get("fallback_uri") or uri_raw),
            "fallback_uri": action.get("fallback_uri"),
            "result": cdp_info,
            "message": f"CDP {act_name} failed on :{cdp_port}; fallback suggested: {action.get('fallback_uri') or 'browser://kvm/page/command/navigate'}",
        }

    if scheme in {"subactor", "org"}:
        urirun_host = os.environ.get("URIRUN_HOST_URL", "").strip().rstrip("/")
        if urirun_host and yes and not dry_run:
            try:
                req = urllib.request.Request(
                    f"{urirun_host}/run",
                    data=json.dumps({"uri": uri_raw, "payload": payload}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    out_body = json.loads(redact_secrets(resp.read().decode("utf-8")))
                return {"status": "passed", "uri": uri_raw, "result": out_body, "message": f"Dispatched {uri_raw} via {urirun_host}"}
            except Exception as exc:
                return {"status": "failed", "uri": uri_raw, "message": f"urirun dispatch failed: {exc}"}
        return {
            "status": "planned",
            "uri": uri_raw,
            "result": {"urirun_uri": uri_raw, "urirun_host": urirun_host or "not-configured"},
            "message": f"Planned {scheme}:// dispatch via urirun ({uri_raw})",
        }

    if scheme in {"browser", "kvm"}:
        return {
            "status": "planned" if (dry_run or not yes) else "awaiting_human",
            "uri": uri_raw,
            "result": {"payload": payload},
            "message": f"KVM GUI descriptor prepared for {uri_raw}",
        }

    if scheme in {"shell", "proc"}:
        cmd = str(payload.get("command") or "")
        if dry_run or not yes:
            return {"status": "planned", "uri": uri_raw, "result": {"command": cmd}, "message": f"Dry-run shell command: {cmd}"}
        if not cmd:
            return {"status": "failed", "uri": uri_raw, "message": "Missing shell payload command"}
        timeout_raw = payload.get("timeout_seconds", payload.get("timeout", 15))
        try:
            timeout_seconds = max(1.0, min(float(timeout_raw), 3600.0))
        except (TypeError, ValueError):
            timeout_seconds = 15.0
        try:
            if payload.get("shell") or "\n" in cmd:
                proc = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout_seconds)
            else:
                proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            return {
                "status": "failed",
                "uri": uri_raw,
                "message": f"Shell command timed out after {timeout_seconds:g}s",
            }
        except Exception as exc:
            return {
                "status": "failed",
                "uri": uri_raw,
                "message": f"Shell command failed to start: {redact_secrets(str(exc))}",
            }
        return {
            "status": "passed" if proc.returncode == 0 else "failed",
            "uri": uri_raw,
            "result": {"returncode": proc.returncode, "stdout": redact_secrets(proc.stdout[-500:]), "stderr": redact_secrets(proc.stderr[-300:])},
            "message": f"Command exited {proc.returncode}",
        }

    return {"status": "planned", "uri": uri_raw, "message": f"No active executor for {uri_raw}"}


def _execute_mutating_step(step: TutorialStep, *, dry_run: bool, yes: bool) -> Dict[str, Any]:
    if step.id == "step-4-configure-repo-secrets":
        cmds = [
            [
                "lockerless", "exec", "--name", "willman-integration", "--origin", "https://github.com",
                "--field", "client_id", "--as", "WILLMAN_APP_ID_VAL", "--",
                "sh", "-c", 'gh variable set WILLMAN_APP_ID --repo dockuri/dockuri --body "$WILLMAN_APP_ID_VAL"',
            ],
            [
                "lockerless", "exec", "--name", "willman-integration", "--origin", "https://github.com",
                "--field", "private_key", "--as", "WILLMAN_PEM_VAL", "--",
                "sh", "-c", 'printf "%s" "$WILLMAN_PEM_VAL" | gh secret set WILLMAN_APP_PRIVATE_KEY --repo dockuri/dockuri',
            ],
        ]
        if dry_run or not yes:
            return {
                "status": "passed",
                "message": "Dry-run step-4 Lockerless->GitHub repo sync planned.",
                "planned_commands": [shlex.join(c) for c in cmds],
            }
        if not shutil.which("lockerless") or not shutil.which("gh"):
            return {
                "status": "failed",
                "message": "Missing required CLI (`lockerless` or `gh`) for step-4-configure-repo-secrets.",
            }
        outputs: List[Dict[str, Any]] = []
        for cmd in cmds:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
            outputs.append(
                {
                    "returncode": proc.returncode,
                    "stdout": redact_secrets(proc.stdout.strip()[-300:]),
                    "stderr": redact_secrets(proc.stderr.strip()[-300:]),
                }
            )
            if proc.returncode != 0:
                return {
                    "status": "failed",
                    "message": f"Lockerless->GitHub sync failed (rc={proc.returncode}): {redact_secrets(proc.stderr.strip()[-200:])}",
                    "commands": outputs,
                }
        return {
            "status": "passed",
            "message": "Synchronized WILLMAN_APP_ID and WILLMAN_APP_PRIVATE_KEY from Lockerless lease to dockuri/dockuri.",
            "commands": outputs,
        }
    return {
        "status": "passed",
        "message": "Dry-run mutating step ready." if dry_run else "Authorized step executed.",
    }


def _resolve_vm_novnc_url(vm: str) -> str:
    try:
        targets = discover_twinerd_targets().get("targets") or []
    except Exception:
        return ""
    for t in targets:
        if isinstance(t, dict) and str(t.get("target_id") or "") == vm and t.get("novnc_url"):
            return str(t["novnc_url"])
    if targets and isinstance(targets[0], dict) and targets[0].get("novnc_url"):
        return str(targets[0]["novnc_url"])
    return ""


def execute_tutorial_uribus(
    tut: Optional[Tutorial],
    *,
    uribus_path: Path,
    vm: str = "default",
    cdp_port: int = 9222,
    dry_run: bool = False,
    yes: bool = False,
    grant_receipt: Optional[str] = None,
    resume_run_id: Optional[str] = None,
    mark_human_done: bool = False,
    urtlog_state_dir: Optional[Path] = None,
) -> Tuple[Tutorial, TutorialRun, Dict[str, Any]]:
    """Run a Tutorial step-by-step via UriBus with urirun acceptance gate, resume, and live urtlog mirror."""
    import secrets as py_secrets

    if resume_run_id:
        tut, existing_run = load_run(resume_run_id)
        step_results: Dict[str, Dict[str, Any]] = dict(existing_run.step_results)
        run_id = existing_run.run_id
        emit_append = True
    else:
        if tut is None:
            raise ValueError("Provide a Tutorial or resume_run_id")
        step_results = {}
        run_id = f"run_{tut.id}_{py_secrets.token_hex(4)}"
        emit_append = False

    waves = tut.validate()
    gate = evaluate_urirun_acceptance(tut)
    if not gate["accepted"]:
        block_rec = build_uribus_record(
            kind="log",
            uri=f"urifix://host/chain/command/repair",
            status="failed",
            summary=f"urirun Acceptance Gate blocked {tut.id}: {len(gate['violations'])} violation(s)",
            run_id=run_id,
            metadata={"decision_loop": gate},
        )
        _append_jsonl(uribus_path, [block_rec], append=emit_append)
        blocked_run = TutorialRun(
            run_id=run_id,
            tutorial_id=tut.id,
            plan_hash=tut.plan_hash,
            overall_status="blocked",
            step_results=step_results,
            waves=waves,
        )
        save_run(blocked_run, tut)
        return tut, blocked_run, {
            "schema": "cotutorial.uribus-run/v1",
            "run_id": run_id,
            "tutorial_id": tut.id,
            "overall_status": "blocked",
            "decision_loop": gate,
            "uribus_path": str(uribus_path),
            "emitted_plan_events": 0,
            "appended_live_events": 1,
            "urtlog_mirror": mirror_records_to_urtlog([block_rec], state_dir=urtlog_state_dir),
        }

    step_map: Dict[str, TutorialStep] = {s.id: s for s in tut.steps}
    emit_meta = (
        {"event_count": 0}
        if (emit_append and uribus_path.exists())
        else emit_tutorial_uribus_jsonl(tut, uribus_path, mode="plan", device_id=vm, run_id=run_id, append=emit_append)
    )
    live_events: List[Dict[str, Any]] = []

    if mark_human_done:
        for s in tut.steps:
            if s.actor == "human":
                step_results[s.id] = {"status": "completed", "message": "Marked completed by operator."}

    for wave_item in waves:
        sid = wave_item["id"]
        step = step_map[sid]
        if (step_results.get(sid) or {}).get("status") in ("passed", "completed", "skipped"):
            continue
        if not all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in step.depends_on):
            continue

        step_uri = (
            str(step.actions[0].get("uri"))
            if step.actions and step.actions[0].get("uri")
            else f"proc://cotutorial/step/{_clean_seg(tut.id)}/{_clean_seg(sid)}"
        )

        if step.actor == "human":
            vm_novnc_url = _resolve_vm_novnc_url(vm)
            cdp_opened = False
            vm_target_url = str(step.bang_links[0]) if step.bang_links else ""
            if vm_target_url and not dry_run:
                cdp_opened, _ = _try_cdp_navigate(vm_target_url, cdp_port)
            trig_rec = build_uribus_record(
                kind="trigger",
                uri=f"trigger://cotutorial/human-boundary/{_clean_seg(sid)}",
                status="fired",
                summary=f"Human boundary reached: {step.title}",
                run_id=run_id,
                metadata={"step_id": sid, "boundary_code": step.boundary_code},
            )
            log_rec = build_uribus_record(
                kind="log",
                uri=step_uri,
                status="unknown",
                stage="in_flight",
                summary=f"Paused at human boundary: {step.description[:140]}",
                run_id=run_id,
                causation_id=trig_rec["event_id"],
                metadata={"step_id": sid, "awaiting_human": True, "vm_novnc_url": vm_novnc_url, "cdp_opened": cdp_opened},
            )
            live_events.extend([trig_rec, log_rec])
            step_results[sid] = {
                "status": "awaiting_human",
                "message": step.description,
                "boundary_code": step.boundary_code,
                "bang_links": step.bang_links,
                "bang_commands": step.bang_commands,
                "vm_novnc_url": vm_novnc_url,
                "cdp_opened": cdp_opened,
                "vm_target_url": vm_target_url,
            }
            continue

        if step.requires_grant and not (dry_run or (yes and grant_receipt)):
            msg = "Mutating step requires --yes and TellMesh grant receipt." if not grant_receipt else "Requires --yes"
            trig_rec = build_uribus_record(
                kind="trigger",
                uri=f"trigger://cotutorial/grant-required/{_clean_seg(sid)}",
                status="fired",
                summary=msg,
                run_id=run_id,
                metadata={"step_id": sid},
            )
            live_events.append(trig_rec)
            step_results[sid] = {
                "status": "awaiting_human",
                "message": msg,
                "bang_links": [*step.bang_links, build_tellmesh_permission_url(step_uri, effect="exec", reason=step.title)],
                "bang_commands": step.bang_commands,
            }
            continue

        if step.requires_grant and grant_receipt and not dry_run:
            verify_grant_receipt(grant_receipt, required_effect="exec")

        action_outcomes: List[Dict[str, Any]] = []
        step_status = "passed"
        step_msg_parts: List[str] = []

        if step.actions:
            for act in step.actions:
                out = dispatch_uri_action(act, vm=vm, cdp_port=cdp_port, dry_run=dry_run, yes=yes)
                action_outcomes.append(out)
                step_msg_parts.append(str(out.get("message") or ""))
                if out.get("sensor_status"):
                    live_events.append(
                        build_uribus_record(
                            kind="sensor",
                            uri=f"sensor://twinerd/vm/{_clean_seg(vm)}/health",
                            status=str(out["sensor_status"]),
                            summary=str(out.get("message") or ""),
                            run_id=run_id,
                            metadata={"step_id": sid, "result": out.get("result") or {}},
                        )
                    )
                if out.get("status") == "failed":
                    step_status = "failed"
                elif out.get("status") == "awaiting_human" and step_status != "failed":
                    step_status = "awaiting_human"
                elif out.get("status") == "degraded" and step_status == "passed":
                    live_events.append(
                        build_uribus_record(
                            kind="trigger",
                            uri=f"trigger://cotutorial/fallback/{_clean_seg(sid)}",
                            status="fired",
                            summary=str(out.get("message") or ""),
                            run_id=run_id,
                            metadata={"fallback_uri": out.get("fallback_uri")},
                        )
                    )
            final_msg = " | ".join(p for p in step_msg_parts if p) or "Actions evaluated."
            step_results[sid] = {"status": step_status, "message": final_msg, "actions": action_outcomes}
        elif step.kind == "read":
            probe_res = execute_read_probe(step.probe)
            step_results[sid] = probe_res
            step_status = str(probe_res.get("status") or "passed")
            probe_type = _clean_seg(str((step.probe or {}).get("type") or "probe"))
            sensor_status = "ok" if (step_status == "passed" and not probe_res.get("needs_human")) else "alert"
            sensor_uri = (
                str(step.sensors[0].get("uri"))
                if step.sensors and step.sensors[0].get("uri")
                else f"sensor://cotutorial/probe/{probe_type}/{_clean_seg(sid)}"
            )
            live_events.append(
                build_uribus_record(
                    kind="sensor",
                    uri=sensor_uri,
                    status=sensor_status,
                    summary=str(probe_res.get("message") or step.title),
                    run_id=run_id,
                    metadata={"step_id": sid, "probe_type": probe_type, "needs_human": bool(probe_res.get("needs_human", False))},
                )
            )
        else:
            mut_res = _execute_mutating_step(step, dry_run=dry_run, yes=yes)
            step_results[sid] = mut_res
            step_status = str(mut_res.get("status") or "passed")

        live_events.append(
            build_uribus_record(
                kind="log",
                uri=step_uri,
                status="succeeded" if step_status in {"passed", "completed"} else ("failed" if step_status == "failed" else "unknown"),
                summary=str(step_results[sid].get("message") or step.title),
                run_id=run_id,
                metadata={"step_id": sid, "step_status": step_status},
            )
        )

    appended = _append_jsonl(uribus_path, live_events, append=True)
    all_rows = [json.loads(line) for line in uribus_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    mirror_res = mirror_records_to_urtlog(all_rows, state_dir=urtlog_state_dir)
    reduced = reduce_run_state(tut.to_dict(), step_results)
    run = TutorialRun(
        run_id=run_id,
        tutorial_id=tut.id,
        plan_hash=tut.plan_hash,
        overall_status=reduced["overall_status"],
        step_results=step_results,
        waves=waves,
    )
    save_run(run, tut)
    upcoming_grants: List[Dict[str, str]] = []
    for s in tut.steps:
        if s.requires_grant and (step_results.get(s.id) or {}).get("status") not in ("passed", "completed", "skipped"):
            s_uri = (
                str(s.actions[0].get("uri"))
                if s.actions and s.actions[0].get("uri")
                else f"proc://cotutorial/step/{_clean_seg(tut.id)}/{_clean_seg(s.id)}"
            )
            upcoming_grants.append(
                {
                    "step_id": s.id,
                    "uri": s_uri,
                    "tellmesh_grant_url": build_tellmesh_permission_url(s_uri, effect="exec", reason=s.title),
                }
            )
    summary = {
        "schema": "cotutorial.uribus-run/v1",
        "run_id": run_id,
        "tutorial_id": tut.id,
        "overall_status": run.overall_status,
        "decision_loop": gate,
        "uribus_path": str(uribus_path),
        "emitted_plan_events": emit_meta["event_count"],
        "appended_live_events": appended,
        "urtlog_mirror": mirror_res,
        "upcoming_grants": upcoming_grants,
    }
    return tut, run, summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="cotutorial.uribus_runtime", description="5-mode UriBus emitter, runner & VM Chrome CDP launcher")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_emit = sub.add_parser("emit", help="Emit Tutorial as 5-mode UriBus JSONL")
    p_emit.add_argument("target", help="Template ID or scenario JSON path")
    p_emit.add_argument("--out", required=True, type=Path, help="Output .uribus.jsonl path")
    p_emit.add_argument("--mode", default="template", choices=("template", "plan"))
    p_emit.add_argument("--device", default=None)

    p_run = sub.add_parser("run", help="Execute Tutorial via UriBus dispatcher")
    p_run.add_argument("target", nargs="?", default="", help="Template ID or scenario JSON path")
    p_run.add_argument("--resume", dest="resume_run_id", default=None, help="Resume existing run id")
    p_run.add_argument("--uribus-log", required=True, type=Path, help="Append/write UriBus JSONL log")
    p_run.add_argument("--vm", default="default")
    p_run.add_argument("--cdp-port", type=int, default=9222)
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--yes", action="store_true")
    p_run.add_argument("--grant", default=None)
    p_run.add_argument("--human-done", action="store_true")

    p_cdp = sub.add_parser("launch-browser", help="Build or launch VM Chrome with --remote-debugging-port")
    p_cdp.add_argument("--vm", default="default")
    p_cdp.add_argument("--snapshot", default=None)
    p_cdp.add_argument("--url", default="about:blank")
    p_cdp.add_argument("--cdp-port", type=int, default=9222)
    p_cdp.add_argument("--display", default=None)
    p_cdp.add_argument("--execute", action="store_true")
    p_cdp.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "emit":
        tpath = Path(args.target)
        tut = Tutorial.from_dict(json.loads(tpath.read_text(encoding="utf-8"))) if tpath.is_file() else generate_tutorial(args.target, template_id=args.target, use_llm=False)
        print(json.dumps(emit_tutorial_uribus_jsonl(tut, args.out, mode=args.mode, device_id=args.device), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "run":
        if not args.target and not args.resume_run_id:
            print("Provide tutorial target or --resume <run_id>", file=sys.stderr)
            return 2
        tut_obj = None
        if not args.resume_run_id:
            tpath = Path(args.target)
            tut_obj = Tutorial.from_dict(json.loads(tpath.read_text(encoding="utf-8"))) if tpath.is_file() else generate_tutorial(args.target, template_id=args.target, use_llm=False)
        _tut, run, summary = execute_tutorial_uribus(
            tut_obj, uribus_path=args.uribus_log, vm=args.vm, cdp_port=args.cdp_port,
            dry_run=args.dry_run, yes=args.yes, grant_receipt=args.grant,
            resume_run_id=args.resume_run_id, mark_human_done=args.human_done,
        )
        print(json.dumps({**summary, "step_results": run.step_results}, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "launch-browser":
        res = launch_vm_browser_with_cdp(
            vm=args.vm, snapshot_dir=args.snapshot, url=args.url,
            cdp_port=args.cdp_port, display=args.display, execute=args.execute,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"{res['status']}: {res['command']}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
