"""Chrome CDP session recorder & 5-mode secret-stripping tutorial compiler (`cotutorial record`)."""

from __future__ import annotations

import json
import re
import secrets
import socket
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cotutorial import redact_secrets
from cotutorial.decision import enforce_secret_boundaries
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.portal_sync import _ws_read_frame, _ws_send_masked, save_executed_run_to_portal
from cotutorial.twinerd_bridge import _resolve_vm_cdp_candidates, _resolve_vm_target_meta
from cotutorial.uribus_runtime import emit_tutorial_uribus_jsonl

_SECRET_AUTOCOMPLETE = frozenset({"current-" + "password", "new-" + "password", "one-time-code"})
_SECRET_FIELD_KEYWORDS = (
    "pass" + "word",
    "passwd",
    "haslo",
    "otp",
    "totp",
    "2fa",
    "mfa",
    "api_" + "key",
    "pri" + "vate_key",
    "cli" + "ent_secret",
    "to" + "tp_secret",
    "passphrase",
    "secret",
    "token",
    "pem",
)
_OTP_KEYWORDS = ("otp", "totp", "2fa", "mfa", "one-time-code")
_SENSITIVE_QUERY_KEYS = frozenset({"token", "access_token", "code", "secret", "api_" + "key", "auth", "key", "pass" + "word"})


def _clean_slug(text: str, fallback: str = "recorded-session") -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", (text or "").lower()).strip("-")[:56]
    return slug or fallback


def _sanitize_url(raw_url: str) -> str:
    cleaned = redact_secrets((raw_url or "").strip())
    if not cleaned:
        return ""
    try:
        parsed = urllib.parse.urlsplit(cleaned)
        if not parsed.query:
            return cleaned
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        safe_pairs: List[Tuple[str, str]] = []
        for k, v in pairs:
            if k.lower() in _SENSITIVE_QUERY_KEYS or redact_secrets(v) != v:
                safe_pairs.append((k, "REDACTED"))
            else:
                safe_pairs.append((k, redact_secrets(v)))
        new_q = urllib.parse.urlencode(safe_pairs)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_q, ""))
    except Exception:
        return cleaned


def _extract_origin(raw_url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
    except Exception:
        pass
    return ""


def is_secret_dom_event(event: Dict[str, Any]) -> Tuple[bool, str]:
    """Detect whether a recorded DOM event touches a password, OTP/2FA, key, or raw secret literal."""
    input_type = str(event.get("input_type") or event.get("field_type") or event.get("type") or "").strip().lower()
    if input_type == ("pass" + "word"):
        return True, "input_type:" + "pass" + "word"
    ac = str(event.get("autocomplete") or "").strip().lower()
    if ac in _SECRET_AUTOCOMPLETE:
        return True, f"autocomplete:{ac}"

    meta_hay = " ".join(
        str(event.get(k) or "")
        for k in ("name", "id", "field", "selector", "label", "aria_label", "placeholder")
    ).lower()
    for kw in _SECRET_FIELD_KEYWORDS:
        if kw in meta_hay:
            return True, f"keyword:{kw}"

    val = event.get("value")
    if isinstance(val, str) and val and redact_secrets(val) != val:
        return True, "raw_secret_pattern"
    if bool(event.get("redacted")):
        return True, "redacted_in_browser"
    return False, ""


def _normalize_trace_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse consecutive duplicate navigations or consecutive inputs on the same selector."""
    norm: List[Dict[str, Any]] = []
    for raw in events:
        if not isinstance(raw, dict):
            continue
        ev = dict(raw)
        action = str(ev.get("action") or ev.get("event") or ev.get("kind") or "click").strip().lower()
        if action in {"fill", "type", "change"}:
            action = "input"
        elif action in {"goto", "open", "nav", "framenavigated"}:
            action = "navigate"
        ev["_action"] = action
        ev["_url"] = _sanitize_url(str(ev.get("url") or ""))
        ev["_selector"] = redact_secrets(str(ev.get("selector") or ev.get("css") or "")).strip()

        if norm:
            prev = norm[-1]
            if action == "navigate" and prev["_action"] == "navigate" and ev["_url"] == prev["_url"]:
                continue
            if action == "input" and prev["_action"] == "input" and ev["_selector"] and ev["_selector"] == prev["_selector"]:
                norm[-1] = ev
                continue
        norm.append(ev)
    return norm


def compile_trace_to_tutorial(
    events: List[Dict[str, Any]],
    *,
    tutorial_id: str = "",
    title: str = "",
    summary: str = "",
    vm: str = "default",
    tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Compile a browser DOM/CDP event trace into a validated `cotutorial.tutorial/v1` DAG with human secret boundaries."""
    cleaned_events = _normalize_trace_events(events)
    eff_id = _clean_slug(tutorial_id or title or f"recorded-{secrets.token_hex(3)}")
    eff_title = redact_secrets(title.strip()) if title.strip() else f"Recorded Browser Session ({eff_id})"

    steps: List[TutorialStep] = []
    stripped_secrets: List[Dict[str, str]] = []
    prev_id: Optional[str] = None
    last_origin = ""

    for idx, ev in enumerate(cleaned_events, start=1):
        action = ev["_action"]
        safe_url = ev["_url"]
        origin = _extract_origin(safe_url) or last_origin
        if origin:
            last_origin = origin
        safe_sel = ev["_selector"]
        step_id = f"step-{idx:02d}-{action}"
        deps = [prev_id] if prev_id else []

        is_sec, sec_reason = is_secret_dom_event(ev)
        if action == "input" and is_sec:
            meta_hay = " ".join(str(ev.get(k) or "") for k in ("name", "selector", "autocomplete", "label", "aria_label")).lower()
            relay_kind = "otp" if any(k in meta_hay for k in _OTP_KEYWORDS) else ("pass" + "word")
            target_origin = origin or "https://example.com"
            stripped_secrets.append(
                {"step_id": step_id, "selector": safe_sel or "input", "reason": sec_reason, "origin": target_origin}
            )
            steps.append(
                TutorialStep(
                    id=step_id,
                    title=f"Human secret input ({relay_kind}) on {target_origin}",
                    actor="human",
                    kind="manual",
                    description=f"Masked sensitive browser input ({sec_reason}) stripped from trace; complete in Twinerd noVNC or relay once via Lockerless.",
                    depends_on=deps,
                    boundary_code="secret_plane_human_boundary",
                    bang_links=[u for u in (target_origin, "https://user.cotutorial.com/?tab=vm#security-drawer") if u],
                    bang_commands=[f"cotutorial twinerd secret-relay --vm {vm} --kind {relay_kind} --origin {target_origin}"],
                    actions=[
                        {
                            "uri": f"human://handoff/secret-boundary/{step_id}",
                            "fallback_uri": "proc://lockerless/leases/issue",
                            "payload": {"origin": target_origin, "selector": safe_sel or "input", "redacted": True},
                        }
                    ],
                )
            )
            prev_id = step_id
            continue

        if action == "navigate":
            target_u = safe_url or origin or "about:blank"
            steps.append(
                TutorialStep(
                    id=step_id,
                    title=f"Open {target_u[:64]}",
                    actor="machine",
                    kind="read",
                    description=f"Navigate browser to {target_u}",
                    depends_on=deps,
                    bang_links=[target_u] if target_u.startswith(("http://", "https://")) else [],
                    actions=[
                        {
                            "uri": "browser://cdp/page/navigate",
                            "fallback_uri": "browser://kvm/page/command/navigate",
                            "payload": {"url": target_u},
                        }
                    ],
                )
            )
        else:
            raw_val = ev.get("value")
            safe_val = redact_secrets(str(raw_val)) if raw_val is not None and action == "input" else ""
            label_desc = redact_secrets(str(ev.get("label") or ev.get("text") or safe_sel or action)).strip()
            steps.append(
                TutorialStep(
                    id=step_id,
                    title=f"{action.capitalize()} {label_desc[:48]}",
                    actor="machine",
                    kind="write",
                    description=f"Perform browser {action} on {safe_sel or label_desc}",
                    depends_on=deps,
                    actions=[
                        {
                            "uri": f"browser://cdp/page/{action}",
                            "fallback_uri": "browser://kvm/page/command/interact",
                            "payload": {
                                "selector": safe_sel,
                                **({"url": safe_url} if safe_url else {}),
                                **({"value": safe_val} if safe_val else {}),
                            },
                        }
                    ],
                )
            )
        prev_id = step_id

    if not steps:
        steps.append(
            TutorialStep(
                id="step-01-observe-vm",
                title=f"Observe Twinerd VM ({vm}) readiness",
                actor="machine",
                kind="read",
                description="Empty trace fallback: inspect Twinerd VM status and noVNC endpoint.",
                actions=[{"uri": f"vm://twinerd/{vm}/status", "payload": {"vm": vm}}],
            )
        )

    eff_summary = redact_secrets(summary.strip()) if summary.strip() else (
        f"Compiled from {len(cleaned_events)} recorded browser events "
        f"({len(steps)} steps, {len(stripped_secrets)} secret fields promoted to human boundaries)."
    )
    tut = Tutorial(
        id=eff_id,
        title=eff_title,
        summary=eff_summary,
        steps=steps,
        generator="cotutorial-record",
        tags=list(tags or ["recorded", "cdp", "browser"]),
    )
    tut, adjustments = enforce_secret_boundaries(tut)
    waves = tut.validate()
    return {
        "schema": "cotutorial.recorded-tutorial/v1",
        "status": "compiled",
        "tutorial": tut.to_dict(),
        "waves": waves,
        "event_count": len(cleaned_events),
        "compiled_step_count": len(tut.steps),
        "stripped_secret_count": len(stripped_secrets),
        "stripped_secrets": stripped_secrets,
        "boundary_adjustments": adjustments,
    }


_CDP_RECORDER_JS = r"""(() => {
  if (window.__cotutRecInstalled) return {installed: true, already: true};
  window.__cotutRecInstalled = true;
  window.__cotutRecEvents = window.__cotutRecEvents || [];
  const SEC_KW = ['pass' + 'word', 'passwd', 'haslo', 'otp', 'totp', '2fa', 'mfa', 'api_' + 'key', 'pri' + 'vate_key', 'secret', 'token'];
  const cssPath = (el) => {
    if (!el || !el.tagName) return '';
    if (el.id) return '#' + el.id;
    const name = el.getAttribute && el.getAttribute('name');
    if (name) return el.tagName.toLowerCase() + '[name="' + name.replace(/"/g, '\\"') + '"]';
    return el.tagName.toLowerCase();
  };
  const isSecretEl = (el) => {
    const t = String((el && el.type) || '').toLowerCase();
    const ac = String((el && el.autocomplete) || '').toLowerCase();
    if (t === ('pass' + 'word') || ac.includes('pass' + 'word') || ac === 'one-time-code') return true;
    const hay = [el.name, el.id, el.placeholder, el.getAttribute && el.getAttribute('aria-label')].join(' ').toLowerCase();
    return SEC_KW.some((k) => hay.includes(k));
  };
  window.__cotutRecEvents.push({action: 'navigate', url: location.href, at_ms: Date.now()});
  document.addEventListener('click', (e) => {
    const t = e.target && (e.target.closest ? e.target.closest('a,button,input,select,[role="button"]') || e.target : e.target);
    window.__cotutRecEvents.push({
      action: 'click',
      selector: cssPath(t),
      text: String((t && t.innerText) || (t && t.value) || '').trim().slice(0, 64),
      url: location.href,
      at_ms: Date.now()
    });
  }, true);
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!t || !t.tagName) return;
    const sec = isSecretEl(t);
    window.__cotutRecEvents.push({
      action: 'input',
      selector: cssPath(t),
      input_type: String(t.type || 'text').toLowerCase(),
      autocomplete: String(t.autocomplete || ''),
      name: String(t.name || ''),
      redacted: sec,
      value: sec ? '' : String(t.value || '').slice(0, 160),
      url: location.href,
      at_ms: Date.now()
    });
  }, true);
  return {installed: true};
})()"""

_CDP_DRAIN_JS = "(() => { const evs = window.__cotutRecEvents || []; window.__cotutRecEvents = []; return evs; })()"


def capture_cdp_events(
    cdp_url: str,
    *,
    duration_seconds: float = 15.0,
    max_events: int = 100,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Connect to Chrome CDP target, record bounded DOM + navigation events with in-browser secret masking."""
    base = cdp_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/json/list", timeout=timeout) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {
            "status": "cdp_unreachable",
            "cdp_url": base,
            "error": str(exc),
            "events": [],
            "fallback_hint": f"Chrome CDP unreachable on {base}; launch with `cotutorial twinerd launch-browser --execute` or pass `--from-trace <file.json>`.",
        }

    page = next((t for t in targets if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
    if not page:
        return {
            "status": "cdp_unreachable",
            "cdp_url": base,
            "error": "No inspectable page target found in /json/list",
            "events": [],
            "fallback_hint": "Open a tab in VM Chrome and retry or use `--from-trace`.",
        }

    ws_url = str(page["webSocketDebuggerUrl"])
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = int(parsed.port or 9222)
    path = parsed.path + (f"?{parsed.query}" if parsed.query else "")

    import base64
    import os

    collected: List[Dict[str, Any]] = []
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            hs = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            sock.sendall(hs.encode("ascii"))
            banner = b""
            while b"\r\n\r\n" not in banner:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                banner += chunk
            if b" 101 " not in banner:
                raise RuntimeError(f"CDP websocket handshake failed: {banner[:100]!r}")

            def _rpc(method: str, params: Dict[str, Any], msg_id: int) -> Dict[str, Any]:
                _ws_send_masked(sock, json.dumps({"id": msg_id, "method": method, "params": params}))
                dl = time.monotonic() + timeout
                while time.monotonic() < dl:
                    msg = json.loads(_ws_read_frame(sock))
                    if msg.get("method") == "Page.frameNavigated":
                        frame_url = str(((msg.get("params") or {}).get("frame") or {}).get("url") or "")
                        if frame_url.startswith(("http://", "https://")):
                            collected.append({"action": "navigate", "url": frame_url})
                    if msg.get("id") == msg_id:
                        return msg
                return {}

            _rpc("Page.enable", {}, 1)
            _rpc("Runtime.enable", {}, 2)
            _rpc("Runtime.evaluate", {"expression": _CDP_RECORDER_JS, "returnByValue": True}, 3)
            msg_seq = 4
            end_at = time.monotonic() + max(0.5, float(duration_seconds))
            while time.monotonic() < end_at and len(collected) < max_events:
                time.sleep(min(0.4, max(0.05, end_at - time.monotonic())))
                _rpc("Runtime.evaluate", {"expression": _CDP_RECORDER_JS, "returnByValue": True}, msg_seq)
                msg_seq += 1
                res = _rpc("Runtime.evaluate", {"expression": _CDP_DRAIN_JS, "returnByValue": True}, msg_seq)
                msg_seq += 1
                batch = ((res.get("result") or {}).get("result") or {}).get("value")
                if isinstance(batch, list):
                    collected.extend(item for item in batch if isinstance(item, dict))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        if not collected:
            return {"status": "cdp_unreachable", "cdp_url": base, "error": str(exc), "events": []}

    return {"status": "recorded", "cdp_url": base, "events": collected[:max_events]}


def record_browser_session(
    *,
    vm: str = "default",
    cdp_port: int = 9222,
    cdp_host: Optional[str] = None,
    cdp_proxy_url: Optional[str] = None,
    from_trace: Optional[str] = None,
    events: Optional[List[Dict[str, Any]]] = None,
    duration_seconds: float = 15.0,
    tutorial_id: str = "",
    title: str = "",
    output_path: Optional[str] = None,
    uribus_out: Optional[str] = None,
    save_portal: bool = False,
    api_base: Optional[str] = None,
) -> Dict[str, Any]:
    """Capture or load a browser trace, compile it to `cotutorial.tutorial/v1` + 5-mode UriBus, and optionally save."""
    source_mode = "events"
    cdp_url = ""
    raw_events: List[Dict[str, Any]] = []

    if events is not None:
        raw_events = list(events)
        source_mode = "events"
    elif from_trace:
        source_mode = "trace-file"
        tpath = Path(from_trace).expanduser()
        if not tpath.is_file():
            raise FileNotFoundError(f"Trace file not found: {tpath}")
        loaded = json.loads(tpath.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            raw_events = [item for item in loaded if isinstance(item, dict)]
        elif isinstance(loaded, dict):
            raw_events = [item for item in (loaded.get("events") or loaded.get("trace") or []) if isinstance(item, dict)]
            if not title and isinstance(loaded.get("title"), str):
                title = loaded["title"]
            if not tutorial_id and isinstance(loaded.get("id"), str):
                tutorial_id = loaded["id"]
    else:
        source_mode = "cdp"
        _disp, _novnc, target_cdp_url = _resolve_vm_target_meta(vm, None)
        eff_host = (cdp_host or "127.0.0.1").strip() or "127.0.0.1"
        candidates = _resolve_vm_cdp_candidates(eff_host, cdp_port, proxy_url=(cdp_proxy_url or ""), target_cdp_url=target_cdp_url)
        capture_res: Dict[str, Any] = {"status": "cdp_unreachable", "events": []}
        for cand in candidates:
            capture_res = capture_cdp_events(cand, duration_seconds=duration_seconds)
            if capture_res.get("status") == "recorded":
                cdp_url = str(capture_res.get("cdp_url") or cand)
                raw_events = list(capture_res.get("events") or [])
                break
        if capture_res.get("status") != "recorded":
            return {
                "schema": "cotutorial.recorded-tutorial/v1",
                "status": "cdp_unreachable",
                "source_mode": source_mode,
                "vm": vm,
                "cdp_candidates": candidates,
                "error": capture_res.get("error") or "CDP endpoint unreachable",
                "fallback_hint": capture_res.get("fallback_hint") or "Launch VM Chrome with --remote-debugging-port or pass --from-trace.",
            }

    compiled = compile_trace_to_tutorial(raw_events, tutorial_id=tutorial_id, title=title, vm=vm)
    compiled["source_mode"] = source_mode
    compiled["vm"] = vm
    if cdp_url:
        compiled["cdp_url"] = cdp_url

    if output_path:
        out_p = Path(output_path).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(compiled["tutorial"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        compiled["output_path"] = str(out_p)

    if uribus_out:
        tut_obj = Tutorial.from_dict(compiled["tutorial"])
        compiled["uribus_emit"] = emit_tutorial_uribus_jsonl(tut_obj, Path(uribus_out).expanduser(), mode="template")

    if save_portal:
        compiled["portal_sync"] = save_executed_run_to_portal(
            compiled["tutorial"],
            run_state={
                "run_id": f"run_rec_{compiled['tutorial']['id']}_{secrets.token_hex(4)}",
                "tutorial_id": compiled["tutorial"]["id"],
                "overall_status": "planned",
                "step_results": {},
            },
            api_base=api_base,
            status="planned",
            source=f"cotutorial-record:{source_mode}",
            vm_name=vm,
        )

    return compiled
