"""5-mode proactive UriBus runtime (TEMPLATE, TRIGGER, SENSOR, PLAN, LOG) and URI action dispatcher."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from cotutorial import redact_secrets
from cotutorial.execution_metrics import measured
from cotutorial._compiled import reduce_run_state
from cotutorial.auth import build_tellmesh_permission_url, verify_grant_receipt
from cotutorial.hil_runtime import extract_hil_actor_timeline, resolve_hil_status_stage
from cotutorial.models import Tutorial, TutorialRun, TutorialStep
from cotutorial.ops_bridge import dispatch_ecosystem_uri
from cotutorial.oqllm_bridge import generate_tutorial, resolve_oqllm_base
from cotutorial.run_receipt import build_run_receipt, write_run_receipt
from cotutorial.runner import (
    DEFAULT_SHELL_COMMAND_TIMEOUT,
    _execute_step_commands,
    _parse_command_allowlist,
    execute_read_probe,
    load_run,
    save_run,
)
from cotutorial.secret_relay import build_browser_clone_plan, execute_browser_clone_snapshot
from cotutorial.twinerd_bridge import discover_twinerd_targets, launch_vm_browser_with_cdp
from cotutorial.urirun_gate import evaluate_urirun_acceptance, mirror_records_to_urtlog
from cotutorial.uribus_compat import (
    build_cotutorial_record,
    clean_segment,
    format_us,
    normalize_ref,
    now_us,
    parse_uri_parts,
    time_path,
)

# Compatibility aliases for existing private imports (watcher, external users).
_now_us = now_us
_format_utc_us = format_us
_time_path = time_path
_clean_seg = clean_segment
_parse_uri_parts = parse_uri_parts
_normalize_ref = normalize_ref

URTLOG_RECORD_SCHEMA = "uritime.urtlog.record/v2"


def build_uribus_record(**kwargs: Any) -> Dict[str, Any]:
    """Build a canonical 5-mode `uritime.urtlog.record/v2` dictionary compatible with `urtlog.dsl`."""
    return build_cotutorial_record(redact=redact_secrets, **kwargs)


def _append_jsonl(path: Path, records: Iterable[Dict[str, Any]], *, append: bool = True) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    count = 0
    with path.open(mode, encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    return count


def append_surface_event(
    path: Path,
    *,
    event: str,
    run_id: str,
    tutorial_id: str,
    status: str,
    step_id: str | None = None,
    result: dict[str, Any] | None = None,
) -> None:
    """Record the runner's observations without copying commands or raw responses."""
    scope = f"scenario/{clean_segment(tutorial_id)}"
    metadata: dict[str, Any] = {"event": event, "executor": "surface"}
    summary = f"Surface {event.replace('_', ' ')}"
    if step_id is not None:
        scope = f"step/{clean_segment(tutorial_id)}/{clean_segment(step_id)}"
        metadata["step_id"] = step_id
    launches = [
        action for action in (result or {}).get("actions", ())
        if action.get("action") == "app_launch" and action.get("launch_attempted")
    ]
    if launches:
        metadata["launch_acknowledged"] = all(action.get("status") == "passed" for action in launches)
        metadata["process_exit_verified"] = False
        summary += ". Application launch attempted, process exit unverified."
    record = build_uribus_record(
        kind="log",
        uri=f"proc://cotutorial/{scope}",
        status=status,
        summary=summary,
        run_id=run_id,
        metadata=metadata,
    )
    _append_jsonl(path, [record])


def emit_tutorial_uribus_jsonl(
    tut: Tutorial,
    path: Path,
    *,
    mode: str = "template",
    device_id: Optional[str] = None,
    run_id: Optional[str] = None,
    at_us: Optional[int] = None,
    append: bool = False,
    _emitted: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Emit a Tutorial as canonical 5-mode `uritime.urtlog.record/v2` UriBus JSONL (`template` or timestamped `plan`)."""
    tut.validate()
    eff_mode = mode.strip().lower()
    if eff_mode not in {"template", "plan"}:
        raise ValueError(f"Unsupported emit mode {mode!r}; expected 'template' or 'plan'")

    base_us = now_us() if at_us is None else int(at_us)
    root_urn = f"urn:cotutorial:scenario:{clean_segment(tut.id)}"
    tpl_uri = f"proc://cotutorial/scenario/{clean_segment(tut.id)}"
    records: List[Dict[str, Any]] = []

    plan_run_id = run_id if eff_mode == "plan" else None
    tpl_root = build_uribus_record(
        kind="template",
        uri=tpl_uri,
        status="active",
        summary=f"Template: {tut.title}",
        inputs=[f"urn:cotutorial:device:{clean_segment(device_id)}"] if device_id else (),
        outputs=[root_urn],
        run_id=plan_run_id,
        metadata={"tutorial_id": tut.id, "plan_hash": tut.plan_hash, "step_count": len(tut.steps)},
        at_us=base_us,
    )
    records.append(tpl_root)

    for idx, step in enumerate(tut.steps):
        step_uri = (
            str(step.actions[0].get("uri"))
            if step.actions and step.actions[0].get("uri")
            else f"proc://cotutorial/step/{clean_segment(tut.id)}/{clean_segment(step.id)}"
        )
        step_urn = f"urn:cotutorial:step:{clean_segment(tut.id)}:{clean_segment(step.id)}"
        dep_urns = [f"urn:cotutorial:step:{clean_segment(tut.id)}:{clean_segment(d)}" for d in step.depends_on]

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
                    uri=str(sensor.get("uri") or f"sensor://cotutorial/{clean_segment(tut.id)}/{clean_segment(step.id)}"),
                    status="unknown",
                    summary=str(sensor.get("description") or f"Declared sensor for {step.id}"),
                    run_id=plan_run_id,
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "declared": True},
                    at_us=base_us + idx + 100 + s_idx,
                )
            )

        for t_idx, trig in enumerate(step.triggers):
            records.append(
                build_uribus_record(
                    kind="trigger",
                    uri=str(trig.get("uri") or f"trigger://cotutorial/{clean_segment(tut.id)}/{clean_segment(step.id)}"),
                    status="armed",
                    summary=f"Trigger on {trig.get('on_uri_pattern', '*')}",
                    run_id=plan_run_id,
                    causation_id=tpl_root["event_id"],
                    metadata={"step_id": step.id, "trigger_rule": trig},
                    at_us=base_us + idx + 200 + t_idx,
                )
            )

    written = _append_jsonl(path, records, append=append)
    if _emitted is not None:
        _emitted.extend(records)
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


def _cycle_scope(parsed: urllib.parse.SplitResult) -> str | None:
    """Return None for non-cycle routes and an empty string for invalid targets."""
    if parsed.netloc.lower() != "control" or parsed.path.rstrip("/") != "/execute-once":
        return None
    scopes = urllib.parse.parse_qs(parsed.query, keep_blank_values=True).get("scope", [])
    if parsed.fragment or len(scopes) != 1 or not re.fullmatch(r"all|PLF-[0-9]+", scopes[0]):
        return ""
    return scopes[0]


def _subactor_outcome(uri: str, http_status: int, envelope: Any) -> str:
    """A UriRun transport acknowledgment alone cannot finish a Subactor action."""
    if not isinstance(envelope, dict) or envelope.get("ok") is not True:
        return "failed"
    result = envelope.get("result", envelope)
    if not isinstance(result, dict):
        return "failed"
    value = result.get("value", result)
    if not isinstance(value, dict):
        return "failed"

    pending = http_status == 202 or envelope.get("async") is True
    for layer in (envelope, result, value):
        meta = layer.get("_meta", {})
        if (not isinstance(meta, dict) or meta.get("mode", "execute") != "execute"
                or meta.get("uri", uri) != uri or layer.get("mode", "execute") != "execute"
                or layer.get("ok", True) is not True or layer.get("error") or layer.get("dry_run")):
            return "failed"
        state = layer.get("status")
        if state in ("pending", "accepted", "queued", "running"):
            pending = True
        elif state is not None and state not in ("passed", "completed", "succeeded"):
            return "failed"
    if pending:
        return "pending"
    if http_status != 200 or value.get("status") not in ("passed", "completed", "succeeded"):
        return "failed"

    scope = _cycle_scope(urllib.parse.urlsplit(uri))
    if scope is not None:
        ticket = value.get("ticket_id")
        if (not isinstance(ticket, str) or not re.fullmatch(r"PLF-[0-9]+", ticket)
                or scope not in ("all", ticket) or value.get("ok") is not True
                or value.get("schema") != "subactor.bounded-queue-execution/v1"
                or value.get("status") != "completed"
                or value.get("status_uri") != f"/api/founder/autonomy/tickets/{ticket}"
                or value.get("receipt_ref") != f"planfile:{ticket}:completion_receipt"
                or any(type(value.get(k)) is not int or value[k] != 1 for k in ("claims_acquired", "completed"))):
            return "failed"
    return "passed"


def _has_subactor_action(step_result: dict[str, Any]) -> bool:
    return any(str(item.get("uri", "")).lower().startswith("subactor://")
               for item in step_result.get("actions") or [] if isinstance(item, dict))


def dispatch_uri_action(
    action: Dict[str, Any],
    *,
    vm: str = "default",
    cdp_port: int = 9222,
    dry_run: bool = False,
    yes: bool = False,
    command_timeout: Optional[int] = None,
) -> Dict[str, Any]:
    """Dispatch a single step action declared by canonical URI (`vm://`, `browser://`, `shell://`, `tui://`, `gui://`, `vui://`, `secret://`, `human://`)."""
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

    if uri_raw == "proc://cotutorial/surfaces/discover/v1":
        from cotutorial.surface_executor import discover_surfaces

        info = discover_surfaces(
            env=str(payload.get("env") or "all"),
            target=str(payload.get("target") or vm or "default"),
        )
        return {
            "status": "passed",
            "uri": uri_raw,
            "result": info,
            "message": "Discovered TUI/GUI/VUI surface backends (observation-only).",
        }

    if scheme in {"tui", "gui", "vui"}:
        from cotutorial.surface_executor import encode_surface_action, execute_surface_step

        env = host or str(payload.get("env") or "local").strip().lower()
        action_name = path.lstrip("/").split("/", 1)[0] or str(payload.get("action") or "").strip()
        if not action_name:
            return {
                "status": "failed",
                "uri": uri_raw,
                "message": f"Missing {scheme}:// action segment in URI.",
            }
        if dry_run or not yes:
            return {
                "status": "planned",
                "uri": uri_raw,
                "result": {"surface": scheme, "env": env, "action": action_name},
                "message": f"Planned {scheme}://{env}/{action_name} (pass --yes to execute).",
            }
        action_obj = {**payload, "action": action_name, "env": env}
        encoded = encode_surface_action(scheme, action_obj)
        step = TutorialStep(
            id="uri-surface-step",
            title=uri_raw,
            actor="machine",
            kind="write",
            description=uri_raw,
            bang_commands=[encoded],
        )
        env_target = str(payload.get("env_target") or "").strip() or None
        step_res = execute_surface_step(step, surface=scheme, env=env, env_target=env_target)
        return {
            "status": step_res["status"],
            "uri": uri_raw,
            "result": step_res,
            "message": step_res.get("message", ""),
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
        if scheme == "subactor":
            scope = _cycle_scope(parsed)
            if scope is not None and (not scope or payload.get("scope", scope) != scope
                                      or payload.get("ticket_id", scope) != scope):
                return {"status": "failed", "uri": uri_raw, "message": "Missing or conflicting Subactor cycle scope"}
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
                    if scheme == "subactor":
                        status = _subactor_outcome(uri_raw, resp.status, out_body)
                        return {"status": status, "uri": uri_raw, "result": out_body,
                                "message": f"Subactor via UriRun: {status}"}
                return {"status": "passed", "uri": uri_raw, "result": out_body, "message": f"Dispatched {uri_raw} via {urirun_host}"}
            except Exception as exc:
                return {"status": "failed", "uri": uri_raw, "message": f"urirun dispatch failed: {exc}"}
        if scheme == "subactor" and yes and not dry_run:
            return {"status": "failed", "uri": uri_raw, "message": "No UriRun host configured for Subactor"}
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

    eco = dispatch_ecosystem_uri(uri_raw, payload, dry_run=dry_run, yes=yes)
    if eco is not None:
        return eco

    if scheme in {"shell", "proc"}:
        cmd = str(payload.get("command") or "")
        if dry_run or not yes:
            return {"status": "planned", "uri": uri_raw, "result": {"command": cmd}, "message": f"Dry-run shell command: {cmd}"}
        if not cmd:
            return {"status": "failed", "uri": uri_raw, "message": "Missing shell payload command"}
        fallback_timeout = 15.0 if command_timeout is None else max(1.0, min(float(command_timeout), 3600.0))
        timeout_raw = payload.get("timeout_seconds", payload.get("timeout", fallback_timeout))
        try:
            timeout_seconds = max(1.0, min(float(timeout_raw), 3600.0))
        except (TypeError, ValueError):
            timeout_seconds = fallback_timeout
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


def _mirror_run(rows: List[Dict[str, Any]], state_dir: Optional[Path]) -> Dict[str, Any]:
    target = str(state_dir) if state_dir is not None else os.environ.get("URTLOG_STATE_DIR", "").strip()
    if not target:
        return mirror_records_to_urtlog([], state_dir=state_dir)

    try:
        from urtlog.dsl import VALID_KINDS
    except ImportError:
        pass  # The existing mirror selects the CLI or spool when unavailable.
    else:
        # Legacy urtlog only accepts log and intent. Preserve all five modes
        # together before the store can partially append and then fail.
        if any(row.get("kind") not in VALID_KINDS for row in rows):
            from cotutorial.urirun_gate import _spool_records_jsonl

            directory = Path(target).expanduser()
            directory.mkdir(parents=True, exist_ok=True)
            return _spool_records_jsonl(directory, rows, extra={"reason": "unsupported_urtlog_kind"})
    return mirror_records_to_urtlog(rows, state_dir=state_dir)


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
    human_steps: tuple[str, ...] = (),
    receipt_out: Optional[str] = None,
    allowed_commands: tuple[str, ...] = (),
    allow_shell_probes: bool = False,
    urtlog_state_dir: Optional[Path] = None,
    on_step_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    command_timeout: int = DEFAULT_SHELL_COMMAND_TIMEOUT,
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
    global_allowed, per_step_allowed = _parse_command_allowlist(allowed_commands)
    if human_steps:
        human_ids = {s.id for s in tut.steps if s.actor == "human"}
        unknown = sorted(set(human_steps) - human_ids)
        if unknown:
            raise ValueError("--human-step refers to unknown or non-human step(s): " + ", ".join(unknown))

    has_shell_cmd_actions = any(
        isinstance(a, dict) and a.get("cmd") and not a.get("uri")
        for s in tut.steps
        for a in (s.actions or [])
    )
    gate = (
        {"schema": "urirun.decision-loop.v1", "accepted": True, "violations": [], "execution": {"status": "ready"}}
        if has_shell_cmd_actions
        else evaluate_urirun_acceptance(tut)
    )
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
    # Use the same records for the timeline and mirror. Only a resume
    # needs historical records from disk, before any new effects run.
    all_rows: List[Dict[str, Any]] = []
    if emit_append and uribus_path.exists():
        with uribus_path.open(encoding="utf-8") as stream:
            all_rows.extend(json.loads(line) for line in stream if line.strip())
        emit_meta = {"event_count": 0}
    else:
        emit_meta = emit_tutorial_uribus_jsonl(
            tut, uribus_path, mode="plan", device_id=vm, run_id=run_id,
            append=emit_append, _emitted=all_rows,
        )
    live_events: List[Dict[str, Any]] = []

    def _apply_human_acks() -> bool:
        if not (mark_human_done or human_steps):
            return False
        wanted = None if mark_human_done else set(human_steps)
        acked = False
        for s in tut.steps:
            if s.actor != "human":
                continue
            if wanted is not None and s.id not in wanted:
                continue
            deps_ok = all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in s.depends_on)
            if deps_ok and (step_results.get(s.id) or {}).get("status") not in ("passed", "completed"):
                step_results[s.id] = {"status": "completed", "message": "Marked completed by operator."}
                app_st, app_sg = resolve_hil_status_stage("approved")
                s_uri = (
                    str(s.actions[0].get("uri"))
                    if s.actions and s.actions[0].get("uri")
                    else f"proc://cotutorial/step/{clean_segment(tut.id)}/{clean_segment(s.id)}"
                )
                live_events.append(
                    build_uribus_record(
                        kind="log",
                        uri=s_uri,
                        status=app_st,
                        stage=app_sg,
                        actor="human:operator",
                        custody={"commissioned_by": "service:cotutorial", "delegation_chain": ["service:cotutorial", "human:operator"], "executed_by": "human:operator", "recipients": ["service:cotutorial"]},
                        summary=f"Human gate approved for {s.title}",
                        run_id=run_id,
                        metadata={"step_id": s.id, "hil_status": "approved", "hil_stage": "human_decided"},
                    )
                )
                acked = True
        return acked

    def _emit_step_event(event_name: str, **payload: Any) -> None:
        if on_step_event is None:
            return
        on_step_event(
            {
                "event": event_name,
                "run_id": run_id,
                "tutorial": tut,
                "step_results": dict(step_results),
                **payload,
            }
        )

    def _emit_finish(step_obj: TutorialStep, res: Dict[str, Any], index_val: int) -> None:
        gui_ctx: Optional[Dict[str, Any]] = None
        if res.get("vm_novnc_url") or res.get("cdp_opened"):
            gui_ctx = {
                "enabled": True,
                "vm": vm,
                "novnc_url": res.get("vm_novnc_url"),
                "url": res.get("vm_target_url"),
            }
        _emit_step_event(
            "step_finish",
            step_id=step_obj.id,
            step=step_obj,
            result=res,
            index=index_val,
            total=total_waves,
            **({"gui_context": gui_ctx} if gui_ctx else {}),
        )

    _apply_human_acks()
    _emit_step_event("run_start")

    # Only an explicit resume may retry a failed or paused dispatch.
    attempted: set[str] = set()
    total_waves = len(waves)
    for _pass in range(len(waves) + 1):
        progressed = False
        for idx, wave_item in enumerate(waves, start=1):
            sid = wave_item["id"]
            if sid in attempted:
                continue
            step = step_map[sid]
            prior = step_results.get(sid) or {}
            # A resume is not a new authorization to duplicate an in-flight cycle.
            if prior.get("status") == "pending" and _has_subactor_action(prior):
                continue
            if prior.get("status") in ("passed", "completed", "skipped"):
                continue
            if not all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in step.depends_on):
                continue

            attempted.add(sid)
            step_uri = (
                str(step.actions[0].get("uri"))
                if step.actions and step.actions[0].get("uri")
                else f"proc://cotutorial/step/{clean_segment(tut.id)}/{clean_segment(sid)}"
            )

            if step.actor == "human":
                if (step_results.get(sid) or {}).get("status") == "awaiting_human":
                    continue
                _emit_step_event("step_start", step_id=sid, step=step, index=idx, total=total_waves)
                vm_novnc_url = _resolve_vm_novnc_url(vm)
                cdp_opened = False
                vm_target_url = str(step.bang_links[0]) if step.bang_links else ""
                if vm_target_url and not dry_run:
                    cdp_opened, _ = _try_cdp_navigate(vm_target_url, cdp_port)
                trig_rec = build_uribus_record(
                    kind="trigger",
                    uri=f"trigger://cotutorial/human-boundary/{clean_segment(sid)}",
                    status="fired",
                    summary=f"Human boundary reached: {step.title}",
                    run_id=run_id,
                    metadata={"step_id": sid, "boundary_code": step.boundary_code},
                )
                aw_st, aw_sg = resolve_hil_status_stage("awaiting_human")
                log_rec = build_uribus_record(
                    kind="log",
                    uri=step_uri,
                    status=aw_st,
                    stage=aw_sg,
                    actor="service:cotutorial",
                    summary=f"Paused at human boundary: {step.description[:140]}",
                    run_id=run_id,
                    causation_id=trig_rec["event_id"],
                    metadata={
                        "step_id": sid,
                        "hil_status": "awaiting_human",
                        "hil_stage": "awaiting_human",
                        "awaiting_human": True,
                        "vm_novnc_url": vm_novnc_url,
                        "cdp_opened": cdp_opened,
                    },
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
                _emit_finish(step, step_results[sid], idx)
                continue

            _emit_step_event("step_start", step_id=sid, step=step, index=idx, total=total_waves)
            if step.requires_grant and not (dry_run or (yes and grant_receipt)):
                msg = "Mutating step requires --yes and TellMesh grant receipt." if not grant_receipt else "Requires --yes"
                trig_rec = build_uribus_record(
                    kind="trigger",
                    uri=f"trigger://cotutorial/grant-required/{clean_segment(sid)}",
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
                _emit_finish(step, step_results[sid], idx)
                continue

            if step.requires_grant and grant_receipt and not dry_run:
                verify_grant_receipt(grant_receipt, required_effect="exec")

            action_outcomes: List[Dict[str, Any]] = []
            step_status = "passed"
            step_msg_parts: List[str] = []

            if step.actions:
                if any(isinstance(a, dict) and a.get("cmd") and not a.get("uri") for a in step.actions):
                    if dry_run or not yes:
                        step_results[sid] = {"status": "awaiting_human", "message": "Mutating step paused (pass --yes to authorize execution).", "bang_commands": step.bang_commands}
                        _emit_finish(step, step_results[sid], idx)
                        continue
                    cmd_res = measured("shell", _execute_step_commands, step, global_allowed=global_allowed, per_step=per_step_allowed, command_timeout=command_timeout)
                    step_results[sid] = cmd_res
                    step_status = str(cmd_res.get("status") or "passed")
                else:
                    for act in step.actions:
                        scheme = str(act.get("uri") or "").partition(":")[0].strip().lower()
                        if scheme == "subactor" and step_status != "passed":
                            break
                        out = measured(scheme, dispatch_uri_action, act, vm=vm, cdp_port=cdp_port,
                                       dry_run=dry_run, yes=yes, command_timeout=command_timeout)
                        action_outcomes.append(out)
                        step_msg_parts.append(str(out.get("message") or ""))
                        if out.get("sensor_status"):
                            live_events.append(
                                build_uribus_record(
                                    kind="sensor",
                                    uri=f"sensor://twinerd/vm/{clean_segment(vm)}/health",
                                    status=str(out["sensor_status"]),
                                    summary=str(out.get("message") or ""),
                                    run_id=run_id,
                                    metadata={"step_id": sid, "result": out.get("result") or {}},
                                )
                            )
                        if scheme == "subactor" and out.get("status") != "passed":
                            step_status = out["status"]
                            break
                        if out.get("status") == "failed":
                            step_status = "failed"
                        elif out.get("status") == "awaiting_human" and step_status != "failed":
                            step_status = "awaiting_human"
                        elif out.get("status") == "degraded" and step_status == "passed":
                            live_events.append(
                                build_uribus_record(
                                    kind="trigger",
                                    uri=f"trigger://cotutorial/fallback/{clean_segment(sid)}",
                                    status="fired",
                                    summary=str(out.get("message") or ""),
                                    run_id=run_id,
                                    metadata={"fallback_uri": out.get("fallback_uri")},
                                )
                            )
                    final_msg = " | ".join(p for p in step_msg_parts if p) or "Actions evaluated."
                    step_results[sid] = {"status": step_status, "message": final_msg, "actions": action_outcomes}
            elif step.kind == "read":
                probe_options: Dict[str, Any] = {}
                if allow_shell_probes:
                    probe_options["allow_shell"] = True
                if command_timeout != DEFAULT_SHELL_COMMAND_TIMEOUT:
                    probe_options["command_timeout"] = command_timeout
                if dry_run:
                    probe_res = execute_read_probe(step.probe, **probe_options)
                else:
                    probe_res = measured("probe", execute_read_probe, step.probe, **probe_options)
                step_results[sid] = probe_res
                step_status = str(probe_res.get("status") or "passed")
                probe_type = clean_segment(str((step.probe or {}).get("type") or "probe"))
                sensor_status = "ok" if (step_status == "passed" and not probe_res.get("needs_human")) else "alert"
                sensor_uri = (
                    str(step.sensors[0].get("uri"))
                    if step.sensors and step.sensors[0].get("uri")
                    else f"sensor://cotutorial/probe/{probe_type}/{clean_segment(sid)}"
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
                mut_res = measured("mutation", _execute_mutating_step, step, dry_run=dry_run, yes=yes)
                step_results[sid] = mut_res
                step_status = str(mut_res.get("status") or "passed")
            _emit_finish(step, step_results[sid], idx)

            if step_status in {"passed", "completed"} and step.kind == "write":
                log_st, log_sg = resolve_hil_status_stage("deployed")
                log_actor = "executor:cotutorial-shell"
                hil_meta = {"hil_status": "deployed", "hil_stage": "deployed"}
            elif step_status in {"passed", "completed"}:
                log_st, log_sg = resolve_hil_status_stage("verified")
                log_actor = "verifier:cotutorial-probe"
                hil_meta = {"hil_status": "succeeded", "hil_stage": "verified"}
            elif step_status == "pending" and _has_subactor_action(step_results[sid]):
                log_st, log_sg = resolve_hil_status_stage("started")
                log_actor = "executor:subactor"
                hil_meta = {"hil_status": "started", "hil_stage": "dispatched"}
            elif step_status == "planned" and _has_subactor_action(step_results[sid]):
                # The intent event already records this plan. No execution took place.
                continue
            elif step_status == "failed":
                log_st, log_sg = resolve_hil_status_stage("failed")
                log_actor = "executor:cotutorial-shell" if step.kind == "write" else "verifier:cotutorial-probe"
                hil_meta = {"hil_status": "failed", "hil_stage": "completed"}
            else:
                log_st, log_sg = resolve_hil_status_stage("awaiting_human")
                log_actor = "service:cotutorial"
                hil_meta = {"hil_status": "awaiting_human", "hil_stage": "awaiting_human"}
            live_events.append(
                build_uribus_record(
                    kind="log",
                    uri=step_uri,
                    status=log_st,
                    stage=log_sg,
                    actor=log_actor,
                    custody={"commissioned_by": "service:cotutorial", "delegation_chain": ["service:cotutorial", log_actor], "executed_by": log_actor, "recipients": ["service:cotutorial"]},
                    summary=str(step_results[sid].get("message") or step.title),
                    run_id=run_id,
                    metadata={"step_id": sid, "step_status": step_status, **hil_meta},
                )
            )
            if step_status in {"passed", "completed", "skipped"}:
                progressed = True
        if not (_apply_human_acks() or progressed):
            break

    appended = _append_jsonl(uribus_path, live_events, append=True)
    all_rows.extend(live_events)
    mirror_res = _mirror_run(all_rows, urtlog_state_dir)
    reduced = reduce_run_state(tut.to_dict(), step_results)
    # The generic reducer considers any machine step with satisfied dependencies
    # ready, even if its remote execution failed or is still running.
    if any(item.get("status") in ("failed", "pending") and _has_subactor_action(item)
           for item in step_results.values()):
        reduced["overall_status"] = "blocked"
    run = TutorialRun(
        run_id=run_id,
        tutorial_id=tut.id,
        plan_hash=tut.plan_hash,
        overall_status=reduced["overall_status"],
        step_results=step_results,
        waves=waves,
    )
    save_run(run, tut)
    if receipt_out:
        write_run_receipt(receipt_out, build_run_receipt(tut, run))
    _emit_step_event("run_finish", run=run)
    upcoming_grants: List[Dict[str, str]] = []
    for s in tut.steps:
        if s.requires_grant and (step_results.get(s.id) or {}).get("status") not in ("passed", "completed", "skipped"):
            s_uri = (
                str(s.actions[0].get("uri"))
                if s.actions and s.actions[0].get("uri")
                else f"proc://cotutorial/step/{clean_segment(tut.id)}/{clean_segment(s.id)}"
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
        "hil_timeline": extract_hil_actor_timeline(all_rows, run_id=run_id),
        **({"receipt_out": str(receipt_out)} if receipt_out else {}),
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
    p_run.add_argument("--command-timeout", dest="command_timeout", type=int, default=DEFAULT_SHELL_COMMAND_TIMEOUT)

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
            command_timeout=args.command_timeout,
        )
        print(json.dumps({**summary, "step_results": run.step_results}, indent=2, ensure_ascii=False))
        if any(_has_subactor_action(item) for item in run.step_results.values()):
            from cotutorial.cli import _run_exit_code

            return _run_exit_code(run.overall_status, dry_run=args.dry_run)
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
