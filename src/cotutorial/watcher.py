"""Proactive SENSOR -> TRIGGER -> PLAN watchdog loop (`cotutorial watch`)."""

from __future__ import annotations

import secrets
import socket
import ssl
import time
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial.auth import list_lockerless_metadata, list_lockerless_stale
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.portal_sync import save_executed_run_to_portal
from cotutorial.runner import plan_tutorial
from cotutorial.twinerd_bridge import discover_twinerd_targets
from cotutorial.uribus_runtime import _append_jsonl, _clean_seg, build_uribus_record
from cotutorial.urirun_gate import evaluate_urirun_acceptance, mirror_records_to_urtlog


def _parse_timestamp_seconds(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        ts = float(val)
        return ts / 1000.0 if ts > 10_000_000_000 else ts
    if isinstance(val, str):
        raw = val.strip()
        if raw.isdigit():
            ts = float(raw)
            return ts / 1000.0 if ts > 10_000_000_000 else ts
        try:
            iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            return None
    return None


def probe_tls_cert(host_port: str, *, warn_days: int = 30, timeout: float = 5.0) -> Dict[str, Any]:
    """Probe remote TLS certificate remaining validity days using stdlib ssl/socket."""
    raw = (host_port or "").strip()
    if ":" in raw and not raw.startswith("["):
        host, port_s = raw.rsplit(":", 1)
        port = int(port_s) if port_s.isdigit() else 443
    else:
        host, port = raw.strip("[]"), 443

    sensor_uri = f"sensor://tls/{_clean_seg(host)}:{port}"
    remediation = "plesk-domain-dns-tls"
    if not host:
        return {
            "sensor": "tls",
            "target": raw,
            "sensor_uri": sensor_uri,
            "status": "error",
            "summary": "Missing hostname for TLS probe",
            "remediation_template": remediation,
        }

    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls_sock:
                cert = tls_sock.getpeercert() or {}
        not_after = str(cert.get("notAfter") or "")
        exp_ts = ssl.cert_time_to_seconds(not_after)
        days_remaining = round((exp_ts - time.time()) / 86400.0, 2)
        if days_remaining <= 0:
            status = "error"
        elif days_remaining <= float(warn_days):
            status = "degraded"
        else:
            status = "ok"
        return {
            "sensor": "tls",
            "target": f"{host}:{port}",
            "sensor_uri": sensor_uri,
            "status": status,
            "days_remaining": days_remaining,
            "warn_days": warn_days,
            "not_after": not_after,
            "summary": f"TLS {host}:{port} expires in {days_remaining}d (warn<={warn_days}d)",
            "remediation_template": remediation,
        }
    except Exception as exc:
        return {
            "sensor": "tls",
            "target": f"{host}:{port}",
            "sensor_uri": sensor_uri,
            "status": "error",
            "error": str(exc),
            "summary": f"TLS probe failed for {host}:{port}: {type(exc).__name__}",
            "remediation_template": remediation,
        }


def probe_http_health(url: str, *, expected_status: int = 200, timeout: float = 6.0) -> Dict[str, Any]:
    """Probe an HTTP/HTTPS endpoint status code and latency."""
    raw_url = (url or "").strip()
    parsed = urllib.parse.urlsplit(raw_url)
    host = parsed.netloc or "localhost"
    path = parsed.path or "/"
    sensor_uri = f"sensor://http/{_clean_seg(host)}{path}"
    remediation = "plesk-domain-dns-tls"
    t0 = time.monotonic()
    req = urllib.request.Request(raw_url, headers={"Accept": "application/json, text/plain, */*", "User-Agent": "cotutorial-watch/0.8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200))
        ms = round((time.monotonic() - t0) * 1000.0, 1)
        ok = code == expected_status
        return {
            "sensor": "http",
            "target": raw_url,
            "sensor_uri": sensor_uri,
            "status": "ok" if ok else "error",
            "http_status": code,
            "latency_ms": ms,
            "summary": f"HTTP {raw_url} -> {code} ({ms} ms)",
            "remediation_template": remediation,
        }
    except Exception as exc:
        ms = round((time.monotonic() - t0) * 1000.0, 1)
        return {
            "sensor": "http",
            "target": raw_url,
            "sensor_uri": sensor_uri,
            "status": "error",
            "latency_ms": ms,
            "error": str(exc),
            "summary": f"HTTP probe failed for {raw_url}: {type(exc).__name__}",
            "remediation_template": remediation,
        }


def probe_lockerless_stale(*, max_age_days: int = 90, expiry_warn_days: int = 14) -> Dict[str, Any]:
    """Check Lockerless metadata (never values) for missing vault readiness, near-expiry, or stale entries."""
    sensor_uri = "sensor://lockerless/vault/staleness"
    remediation = "vm-browser-clone-api-key-to-codex"
    meta = list_lockerless_metadata()
    if not meta.get("available"):
        return {
            "sensor": "lockerless",
            "target": "lockerless",
            "sensor_uri": sensor_uri,
            "status": "degraded",
            "entry_count": 0,
            "stale_entries": [],
            "expiring_entries": [],
            "reason": meta.get("reason") or "lockerless_unavailable",
            "summary": f"Lockerless metadata unavailable ({meta.get('reason') or 'not configured'})",
            "remediation_template": remediation,
        }

    now = time.time()
    stale: List[Dict[str, Any]] = []
    expiring: List[Dict[str, Any]] = []
    entries = list(meta.get("entries") or [])

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ename = str(entry.get("name") or "")
        exp_ts = _parse_timestamp_seconds(entry.get("expires_at"))
        if exp_ts is not None:
            rem_days = round((exp_ts - now) / 86400.0, 2)
            if rem_days <= float(expiry_warn_days):
                expiring.append({"name": ename, "days_remaining": rem_days})

        upd_ts = _parse_timestamp_seconds(entry.get("updated_at") or entry.get("created_at"))
        if upd_ts is not None:
            age_days = round((now - upd_ts) / 86400.0, 2)
            if age_days >= float(max_age_days):
                stale.append({"name": ename, "age_days": age_days})

    stale_api = list_lockerless_stale()
    stale_seen = {str(s.get("name") or "") for s in stale}
    if stale_api.get("available"):
        for item in stale_api.get("stale") or []:
            if isinstance(item, dict):
                ename = str(item.get("name") or "")
                if ename and ename not in stale_seen:
                    stale_seen.add(ename)
                    stale.append(dict(item))
            elif isinstance(item, str) and item not in stale_seen:
                stale_seen.add(item)
                stale.append({"name": item, "source": "lockerless-stale-api"})

    api_sum = stale_api.get("summary") or {} if stale_api.get("available") else {}
    api_flagged = bool(int(api_sum.get("aged") or 0) > 0 or int(api_sum.get("permanent_reach") or 0) > 0)
    has_expired = any(item["days_remaining"] <= 0 for item in expiring)
    status = "error" if has_expired else ("degraded" if (expiring or stale or api_flagged) else "ok")
    return {
        "sensor": "lockerless",
        "target": "lockerless",
        "sensor_uri": sensor_uri,
        "status": status,
        "source": meta.get("source"),
        "entry_count": len(entries),
        "stale_entries": stale,
        "expiring_entries": expiring,
        "lockerless_stale_api": {
            "available": bool(stale_api.get("available")),
            "source": stale_api.get("source"),
            "threshold_days": stale_api.get("threshold_days"),
            "summary": api_sum,
        },
        "summary": (
            f"Lockerless checked {len(entries)} entries: "
            f"expiring={len(expiring)} stale={len(stale)}"
        ),
        "remediation_template": remediation,
    }


def probe_twinerd_sensor() -> Dict[str, Any]:
    """Check Twinerd VM / noVNC / KVM readiness."""
    sensor_uri = "sensor://twinerd/vm/readiness"
    remediation = "twinerd-novnc-ai-guided-demo"
    st = discover_twinerd_targets()
    targets = list(st.get("targets") or [])
    ok = bool(st.get("available")) and len(targets) > 0
    return {
        "sensor": "twinerd",
        "target": "twinerd",
        "sensor_uri": sensor_uri,
        "status": "ok" if ok else "degraded",
        "targets_count": len(targets),
        "kvm_connector": bool(st.get("kvm_connector_available")),
        "summary": f"Twinerd targets={len(targets)} available={ok}",
        "remediation_template": remediation,
    }


def run_watch_tick(
    *,
    tls_targets: Sequence[str] = (),
    http_targets: Sequence[str] = (),
    check_lockerless: bool = False,
    check_twinerd: bool = False,
    warn_days: int = 30,
    max_age_days: int = 90,
    tutorial_override: str = "",
    uribus_log: Optional[str] = None,
    urtlog_state_dir: Optional[str] = None,
    save_portal: bool = False,
    api_base: Optional[str] = None,
    probes_override: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Execute one SENSOR -> TRIGGER -> PLAN tick and record 5-mode UriBus events."""
    watch_run_id = f"run_watch_{secrets.token_hex(4)}"
    probes: List[Dict[str, Any]] = []
    if probes_override is not None:
        probes = [dict(p) for p in probes_override]
    else:
        for host_port in tls_targets:
            if str(host_port).strip():
                probes.append(probe_tls_cert(str(host_port).strip(), warn_days=warn_days))
        for url in http_targets:
            if str(url).strip():
                probes.append(probe_http_health(str(url).strip()))
        if check_lockerless:
            probes.append(probe_lockerless_stale(max_age_days=max_age_days))
        if check_twinerd or not (tls_targets or http_targets or check_lockerless):
            probes.append(probe_twinerd_sensor())

    records: List[Dict[str, Any]] = []
    triggers_fired: List[Dict[str, Any]] = []
    materialized_plans: List[Dict[str, Any]] = []
    planned_templates_seen: set[str] = set()
    base_us = int(time.time() * 1_000_000)

    for idx, probe in enumerate(probes):
        sensor_uri = str(probe.get("sensor_uri") or f"sensor://cotutorial/{_clean_seg(str(probe.get('sensor') or 'probe'))}")
        sensor_status = str(probe.get("status") or "unknown").lower()
        s_rec = build_uribus_record(
            kind="sensor",
            uri=sensor_uri,
            status=sensor_status,
            summary=str(probe.get("summary") or sensor_uri),
            run_id=watch_run_id,
            outputs=[f"urn:cotutorial:sensor:{_clean_seg(str(probe.get('target') or sensor_uri))}"],
            metadata={k: v for k, v in probe.items() if k != "remediation_template"},
            at_us=base_us + idx * 10,
        )
        records.append(s_rec)

        if sensor_status in {"degraded", "error", "alert"}:
            tpl_id = tutorial_override.strip() or str(probe.get("remediation_template") or "plesk-domain-dns-tls")
            trig_uri = f"trigger://cotutorial/watch/{_clean_seg(str(probe.get('sensor') or 'sensor'))}/{_clean_seg(tpl_id)}"
            t_rec = build_uribus_record(
                kind="trigger",
                uri=trig_uri,
                status="fired",
                summary=f"Trigger fired on {sensor_status} ({probe.get('summary') or sensor_uri}) -> {tpl_id}",
                run_id=watch_run_id,
                causation_id=s_rec["event_id"],
                inputs=[s_rec["uri"]["raw"]],
                outputs=[f"urn:cotutorial:scenario:{_clean_seg(tpl_id)}"],
                metadata={"sensor_uri": sensor_uri, "sensor_status": sensor_status, "remediation_template": tpl_id},
                at_us=base_us + idx * 10 + 1,
            )
            records.append(t_rec)
            triggers_fired.append({"sensor_uri": sensor_uri, "status": sensor_status, "trigger_uri": trig_uri, "remediation_template": tpl_id})

            if tpl_id not in planned_templates_seen:
                planned_templates_seen.add(tpl_id)
                tut, waves = plan_tutorial(tpl_id)
                for w_idx, step in enumerate(tut.steps):
                    step_uri = (
                        str(step.actions[0].get("uri"))
                        if step.actions and step.actions[0].get("uri")
                        else f"proc://cotutorial/step/{_clean_seg(tut.id)}/{_clean_seg(step.id)}"
                    )
                    records.append(
                        build_uribus_record(
                            kind="intent",
                            uri=step_uri,
                            status="planned",
                            summary=f"[Watch Plan] {step.title}",
                            run_id=watch_run_id,
                            causation_id=t_rec["event_id"],
                            inputs=[f"urn:cotutorial:scenario:{_clean_seg(tut.id)}"],
                            outputs=[f"urn:cotutorial:step:{_clean_seg(tut.id)}:{_clean_seg(step.id)}"],
                            metadata={"step_id": step.id, "actor": step.actor, "kind": step.kind, "order": w_idx + 1},
                            at_us=base_us + idx * 10 + 2 + w_idx,
                        )
                    )
                materialized_plans.append(
                    {
                        "tutorial_id": tut.id,
                        "title": tut.title,
                        "plan_hash": tut.plan_hash,
                        "step_count": len(tut.steps),
                        "waves_count": len(waves),
                        "tutorial": tut.to_dict(),
                    }
                )

    records.append(
        build_uribus_record(
            kind="log",
            uri="proc://cotutorial/watch/tick/v1",
            status="succeeded",
            summary=f"Watch tick evaluated {len(probes)} sensors; triggers_fired={len(triggers_fired)}",
            run_id=watch_run_id,
            metadata={"sensor_count": len(probes), "triggers_fired": len(triggers_fired)},
            at_us=base_us + 900,
        )
    )

    watch_tut = Tutorial(
        id=f"watch-{watch_run_id}",
        title=f"Watch Tick ({len(probes)} sensors)",
        summary=f"Proactive watch tick evaluating {len(probes)} sensors",
        steps=[
            TutorialStep(
                id=f"sensor-{idx + 1}",
                title=str(p.get("summary") or p.get("target") or f"sensor-{idx + 1}"),
                actor="machine",
                kind="read",
                description=str(p.get("summary") or "Sensor probe"),
                actions=[{"uri": str(p.get("sensor_uri") or "sensor://cotutorial/probe"), "payload": {"status": str(p.get("status") or "unknown")}}],
            )
            for idx, p in enumerate(probes)
        ]
        or [
            TutorialStep(
                id="sensor-1",
                title="Empty watch tick",
                actor="machine",
                kind="read",
                description="No sensors selected",
                actions=[{"uri": "sensor://cotutorial/noop", "payload": {}}],
            )
        ],
    )
    gate = evaluate_urirun_acceptance(watch_tut)
    for mp in materialized_plans:
        mp_tut = Tutorial.from_dict(mp["tutorial"])
        mp_gate = evaluate_urirun_acceptance(mp_tut)
        if not mp_gate.get("accepted"):
            gate = mp_gate
            break
    log_written = 0
    if uribus_log:
        log_written = _append_jsonl(Path(uribus_log).expanduser(), records, append=True)

    urtlog_mirror = None
    if urtlog_state_dir:
        urtlog_mirror = mirror_records_to_urtlog(records, state_dir=Path(urtlog_state_dir).expanduser())

    portal_sync = None
    if save_portal and materialized_plans:
        first_plan = materialized_plans[0]["tutorial"]
        portal_sync = save_executed_run_to_portal(
            first_plan,
            run_state={
                "run_id": watch_run_id,
                "tutorial_id": first_plan["id"],
                "overall_status": "planned",
                "step_results": {},
            },
            api_base=api_base,
            status="planned",
            source="cotutorial-watch",
            uribus_events=records[:50],
        )

    kinds: Dict[str, int] = {}
    for rec in records:
        k = str(rec.get("kind") or "unknown")
        kinds[k] = kinds.get(k, 0) + 1

    return {
        "schema": "cotutorial.watch-tick/v1",
        "run_id": watch_run_id,
        "overall_status": "triggered" if triggers_fired else "healthy",
        "sensors": probes,
        "triggers_fired": triggers_fired,
        "materialized_plans": [{k: v for k, v in p.items() if k != "tutorial"} for p in materialized_plans],
        "emitted_events_count": len(records),
        "uribus_kinds": kinds,
        "decision_loop": gate,
        "uribus_log": str(Path(uribus_log).expanduser()) if uribus_log else None,
        "uribus_log_appended": log_written,
        "urtlog_mirror": urtlog_mirror,
        "portal_sync": portal_sync,
    }


def run_watch_loop(
    *,
    once: bool = True,
    interval_seconds: float = 60.0,
    max_ticks: int = 1,
    tls_targets: Sequence[str] = (),
    http_targets: Sequence[str] = (),
    check_lockerless: bool = False,
    check_twinerd: bool = False,
    warn_days: int = 30,
    max_age_days: int = 90,
    tutorial_override: str = "",
    uribus_log: Optional[str] = None,
    urtlog_state_dir: Optional[str] = None,
    save_portal: bool = False,
    api_base: Optional[str] = None,
    stop_event: Optional[threading.Event] = None,
    retain_ticks: int = 100,
    on_tick: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Run one watch tick (`once=True`), bounded ticks (`max_ticks > 0`), or unbounded continuous ticks (`max_ticks <= 0`).

    Retains at most `retain_ticks` recent tick summaries in RAM so continuous
    multi-hour loops keep O(1) memory usage.
    """
    unbounded = (not once) and int(max_ticks) <= 0
    eff_ticks = 1 if once else max(1, int(max_ticks))
    recent_ticks: deque[Dict[str, Any]] = deque(maxlen=max(1, int(retain_ticks)))
    ticks_count = 0
    triggered_ticks = 0

    while True:
        if stop_event is not None and stop_event.is_set():
            break
        if not unbounded and ticks_count >= eff_ticks:
            break
        tick = run_watch_tick(
            tls_targets=tls_targets,
            http_targets=http_targets,
            check_lockerless=check_lockerless,
            check_twinerd=check_twinerd,
            warn_days=warn_days,
            max_age_days=max_age_days,
            tutorial_override=tutorial_override,
            uribus_log=uribus_log,
            urtlog_state_dir=urtlog_state_dir,
            save_portal=save_portal,
            api_base=api_base,
        )
        ticks_count += 1
        if tick.get("overall_status") == "triggered":
            triggered_ticks += 1
        recent_ticks.append(tick)
        if on_tick is not None:
            try:
                on_tick(tick)
            except Exception:
                pass
        if not unbounded and ticks_count >= eff_ticks:
            break
        wait_s = max(0.05, float(interval_seconds))
        if stop_event is not None:
            if stop_event.wait(wait_s):
                break
        else:
            time.sleep(wait_s)

    if ticks_count == 1 and len(recent_ticks) == 1:
        return recent_ticks[0]
    return {
        "schema": "cotutorial.watch-loop/v1",
        "overall_status": "triggered" if triggered_ticks else "healthy",
        "ticks_count": ticks_count,
        "triggered_ticks": triggered_ticks,
        "retained_ticks": len(recent_ticks),
        "ticks": list(recent_ticks),
    }
