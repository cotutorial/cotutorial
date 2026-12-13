"""Scoped-tab noVNC + Twinerd Chrome CDP + KVM scenario executor for Co-Tutorial."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shlex
import socket
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cotutorial.browser_picker import (
    _host_matches_domain_family,
    open_selected_tab_in_twinerd,
    select_browser_and_tab,
    validate_open_tab_url,
)
from cotutorial.models import TutorialStep
from cotutorial.portal_sync import _redact_obj, _ws_read_frame
from cotutorial.secret_relay import list_recent_browser_tabs
from cotutorial.twinerd_bridge import (
    TwinerdMcpClient,
    execute_kvm_route,
    plan_kvm_demo_actions,
)
from cotutorial.ws import send_masked

TWINERD_ACTION_PREFIX = "twinerd-action "
TWINERD_ACTION_B64_PREFIX = "twinerd-action-b64 "

CDP_ACTION_NAMES = frozenset(
    {
        "navigate",
        "click",
        "fill",
        "press_key",
        "wait_selector",
        "assert_text",
        "wait",
        "eval",
        "screenshot",
    }
)

KVM_ACTION_NAMES = frozenset(
    {
        "kvm_observe",
        "desktop_observe",
        "kvm_click",
        "desktop_click",
        "kvm_drag",
        "desktop_drag",
        "kvm_scroll",
        "desktop_scroll",
        "kvm_type",
        "text_insert",
        "kvm_key",
        "keyboard_press",
        "kvm_wait",
        "desktop_wait",
        "kvm_plan",
    }
)


class TabScopeViolationError(PermissionError):
    """Raised when a CDP/KVM action leaves or targets a domain outside the bound browser tab scope."""


@dataclass(frozen=True)
class TabScopeConfig:
    """Immutable scope restriction binding execution to one domain family."""

    bound_url: str
    bound_host: str
    browser: str = "auto"
    vm: str = "default"
    connector: str = "twinerd"
    transfer_session: bool = True


@dataclass
class BoundTabSession:
    """Live bound browser tab session inside Twinerd noVNC + CDP."""

    scope: TabScopeConfig
    display: str
    novnc_url: str
    cdp_port: int
    target_id: str
    ws_url: str
    session_transfer_meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def bound_url(self) -> str:
        return self.scope.bound_url

    @property
    def bound_host(self) -> str:
        return self.scope.bound_host

    @property
    def vm(self) -> str:
        return self.scope.vm

    @property
    def connector(self) -> str:
        return self.scope.connector


def encode_twinerd_action_command(action_dict: Dict[str, Any]) -> str:
    """Encode a structured CDP/KVM action into a shell-safe registry-storable command string."""
    if not isinstance(action_dict, dict) or not str(action_dict.get("action") or "").strip():
        raise ValueError("action_dict must be a JSON object with a non-empty 'action' field")
    payload = json.dumps(action_dict, separators=(",", ":"), ensure_ascii=False)
    return TWINERD_ACTION_PREFIX + shlex.quote(payload)


def decode_twinerd_action_command(raw_command: str) -> Optional[Dict[str, Any]]:
    """Decode `twinerd-action <json|shlex-quoted>` or `twinerd-action-b64 <b64>` if present."""
    text = str(raw_command or "").strip()
    if text.startswith(TWINERD_ACTION_B64_PREFIX):
        b64_body = text[len(TWINERD_ACTION_B64_PREFIX) :].strip()
        padded = b64_body + ("=" * ((4 - len(b64_body) % 4) % 4))
        try:
            decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
            parsed = json.loads(decoded)
        except Exception as exc:
            raise ValueError(f"Invalid twinerd-action-b64 payload: {exc}") from exc
        if not isinstance(parsed, dict) or not str(parsed.get("action") or "").strip():
            raise ValueError("twinerd-action-b64 payload must decode to an object containing 'action'")
        return dict(parsed)

    if not text.startswith(TWINERD_ACTION_PREFIX):
        return None
    body = text[len(TWINERD_ACTION_PREFIX) :].strip()
    try:
        parsed = json.loads(body)
    except ValueError:
        try:
            tokens = shlex.split(text)
        except ValueError as exc:
            raise ValueError(f"Invalid twinerd-action shell payload: {exc}") from exc
        if len(tokens) == 2 and tokens[0] == TWINERD_ACTION_PREFIX.strip():
            try:
                parsed = json.loads(tokens[1])
            except ValueError as exc:
                raise ValueError(f"Invalid twinerd-action JSON payload: {exc}") from exc
        else:
            raise ValueError("Invalid twinerd-action JSON payload")
    if not isinstance(parsed, dict) or not str(parsed.get("action") or "").strip():
        raise ValueError("twinerd-action JSON must be an object containing 'action'")
    return dict(parsed)


def assert_url_in_tab_scope(url: str, bound_host: str, extra_hosts: Sequence[str] = ()) -> str:
    """Verify HTTP(S) URL belongs strictly to `bound_host`'s domain family."""
    clean_bound = str(bound_host or "").strip().lower()
    if not clean_bound:
        raise TabScopeViolationError("Bound tab host is empty; refusing unscoped browser action.")
    try:
        safe_url = validate_open_tab_url(url)
    except ValueError as exc:
        raise TabScopeViolationError(str(exc)) from exc
    target_host = (urllib.parse.urlparse(safe_url).hostname or "").strip().lower()
    if not target_host or not _host_matches_domain_family(target_host, clean_bound, extra_hosts=extra_hosts):
        raise TabScopeViolationError(
            f"URL host {target_host!r} is outside bound tab domain scope {clean_bound!r} (tab_scope_violation)."
        )
    return safe_url


def _coerce_action_from_dict(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if "action" in entry and str(entry.get("action") or "").strip():
        return dict(entry)
    uri = str(entry.get("uri") or "").strip().lower()
    payload = dict(entry.get("payload") or {}) if isinstance(entry.get("payload"), dict) else {}
    for prefix in ("browser://cdp/page/", "browser://cdp/", "twinerd://tab/", "twinerd://", "kvm://", "proc://twinerd/"):
        if uri.startswith(prefix):
            act_name = uri[len(prefix) :].strip("/").replace("/", "_")
            if act_name:
                return {"action": act_name, **payload}
    cmd_str = str(entry.get("cmd") or payload.get("command") or "").strip()
    if cmd_str:
        return decode_twinerd_action_command(cmd_str)
    return None


def parse_twinerd_step_actions(step: TutorialStep) -> List[Dict[str, Any]]:
    """Extract ordered CDP/KVM actions from `step.actions`, `step.bang_commands`, or registry command slots."""
    parsed: List[Dict[str, Any]] = []
    seen_commands: set[str] = set()

    for entry in step.actions or []:
        if not isinstance(entry, dict):
            continue
        cmd_str = str(entry.get("cmd") or (entry.get("payload") or {}).get("command") or "").strip()
        act = _coerce_action_from_dict(entry)
        if act is not None:
            if cmd_str:
                seen_commands.add(cmd_str)
            parsed.append(act)

    for raw_cmd in step.bang_commands or []:
        text = str(raw_cmd or "").strip()
        if not text or text in seen_commands:
            continue
        act = decode_twinerd_action_command(text)
        if act is not None:
            seen_commands.add(text)
            parsed.append(act)

    return parsed


def infer_tutorial_tab_url(steps: Sequence[TutorialStep]) -> Optional[str]:
    """Infer an initial URL when the caller did not pass `--tab-url` or `--tab`."""
    for step in steps:
        for act in parse_twinerd_step_actions(step):
            if str(act.get("action") or "").strip().lower() == "navigate" and act.get("url"):
                return validate_open_tab_url(str(act["url"]))
        for link in step.bang_links or []:
            text = str(link or "").strip()
            if text.startswith(("http://", "https://")):
                return validate_open_tab_url(text)
    return None


def _cdp_fetch_targets(cdp_port: int, *, timeout: float = 2.5) -> List[Dict[str, Any]]:
    with urllib.request.urlopen(f"http://127.0.0.1:{int(cdp_port)}/json/list", timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    return [t for t in data if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


def _resolve_bound_cdp_target(
    targets: Sequence[Dict[str, Any]],
    *,
    bound_host: str,
    preferred_target_id: str = "",
) -> Dict[str, Any]:
    if preferred_target_id:
        for t in targets:
            if str(t.get("id") or "") == preferred_target_id:
                t_url = str(t.get("url") or "")
                t_host = (urllib.parse.urlparse(t_url).hostname or "").strip().lower()
                if t_url.startswith("about:blank") or (
                    t_host and _host_matches_domain_family(t_host, bound_host)
                ):
                    return dict(t)
                raise TabScopeViolationError(
                    f"Preferred CDP target {preferred_target_id!r} navigated to {t_url!r}, outside {bound_host!r}."
                )

    for t in targets:
        t_url = str(t.get("url") or "")
        t_host = (urllib.parse.urlparse(t_url).hostname or "").strip().lower()
        if t_host and _host_matches_domain_family(t_host, bound_host):
            return dict(t)

    raise TabScopeViolationError(
        f"No live CDP page tab matches bound domain scope {bound_host!r}; refusing to control unrelated tabs."
    )


def bind_scoped_tab_session(
    *,
    tab_url: Optional[str] = None,
    tab_index: Optional[int] = None,
    browser: str = "auto",
    vm: str = "default",
    novnc_url: Optional[str] = None,
    cdp_port: int = 0,
    transfer_session: bool = True,
    connector: str = "twinerd",
    opener: Optional[Callable[..., Dict[str, Any]]] = None,
    target_lister: Optional[Callable[[int], List[Dict[str, Any]]]] = None,
) -> BoundTabSession:
    """Open or attach a browser tab inside Twinerd noVNC bound to one domain family."""
    selected_browser = (browser or "auto").strip().lower()
    if tab_index is not None and not tab_url:
        snapshot = list_recent_browser_tabs(browser=selected_browser or "all", limit=max(10, int(tab_index)))
        sel = select_browser_and_tab(snapshot, browser=selected_browser or "all", tab_index=int(tab_index))
        safe_url = validate_open_tab_url(str(sel["url"]))
        selected_browser = str(sel.get("browser") or selected_browser)
    elif tab_url:
        safe_url = validate_open_tab_url(str(tab_url))
    else:
        raise ValueError("Pass --tab-url URL or --tab N (host recent browser tab) for --executor twinerd")

    bound_host = (urllib.parse.urlparse(safe_url).hostname or "").strip().lower()
    if not bound_host:
        raise ValueError(f"Could not extract hostname from tab URL: {safe_url!r}")

    eff_port = int(cdp_port) if int(cdp_port or 0) > 0 else 9224
    open_fn = opener or open_selected_tab_in_twinerd
    opened = open_fn(
        browser=selected_browser,
        url=safe_url,
        vm=vm,
        novnc_url=novnc_url,
        cdp_port=eff_port,
        transfer_session=bool(transfer_session),
        execute=True,
    )

    launch = opened.get("launch") if isinstance(opened.get("launch"), dict) else {}
    resolved_port = int(launch.get("cdp_port") or eff_port)
    sess_meta = opened.get("session_transfer") if isinstance(opened.get("session_transfer"), dict) else {}
    pref_target_id = str(sess_meta.get("target_id") or "")

    list_fn = target_lister or _cdp_fetch_targets
    targets = list_fn(resolved_port)
    chosen = _resolve_bound_cdp_target(targets, bound_host=bound_host, preferred_target_id=pref_target_id)

    sanitized_meta = {
        "transferred": bool(sess_meta.get("transferred", False)),
        "cookies_transferred": int(sess_meta.get("cookies_transferred") or 0),
        "session_storage_keys_count": int(sess_meta.get("session_storage_keys_count") or 0),
        "session_storage_origins": list(sess_meta.get("session_storage_origins") or []),
        "cookie_hosts": list(sess_meta.get("cookie_hosts") or []),
    }

    return BoundTabSession(
        scope=TabScopeConfig(
            bound_url=safe_url,
            bound_host=bound_host,
            browser=str(opened.get("browser") or selected_browser),
            vm=str(opened.get("vm_name") or vm),
            connector=connector,
            transfer_session=bool(transfer_session),
        ),
        display=str(opened.get("display") or launch.get("display") or ":100"),
        novnc_url=str(opened.get("novnc_url") or novnc_url or ""),
        cdp_port=resolved_port,
        target_id=str(chosen.get("id") or pref_target_id or ""),
        ws_url=str(chosen.get("webSocketDebuggerUrl") or ""),
        session_transfer_meta=sanitized_meta,
    )


def _cdp_rpc_session(ws_url: str, rpc_fn: Callable[[Callable[..., Dict[str, Any]]], Any], *, timeout: float = 15.0) -> Any:
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise TabScopeViolationError(f"CDP WebSocket host must stay on loopback, got {host!r}")
    port = int(parsed.port or 9222)
    path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    key = base64.b64encode(os.urandom(16)).decode("ascii")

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
            raise RuntimeError(f"CDP handshake failed: {banner[:120]!r}")

        seq = {"id": 1}

        def _call(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            mid = seq["id"]
            seq["id"] += 1
            send_masked(sock, json.dumps({"id": mid, "method": method, "params": params or {}}))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                msg = json.loads(_ws_read_frame(sock))
                if msg.get("id") == mid:
                    return msg
            raise TimeoutError(f"CDP timeout waiting for {method}")

        _call("Page.enable", {})
        _call("Runtime.enable", {})
        return rpc_fn(_call)


def _eval_value(rpc: Callable[..., Dict[str, Any]], expr: str) -> Any:
    res = rpc("Runtime.evaluate", {"expression": expr, "returnByValue": True})
    return ((res.get("result") or {}).get("result") or {}).get("value")


def _verify_live_tab_href(rpc: Callable[..., Dict[str, Any]], bound_host: str, *, allow_blank: bool = False) -> str:
    href = str(_eval_value(rpc, "String(window.location.href || '')") or "")
    if allow_blank and href.startswith("about:blank"):
        return href
    return assert_url_in_tab_scope(href, bound_host)


def _default_cdp_action_runner(
    ws_url: str,
    action: Dict[str, Any],
    *,
    bound_host: str,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    act = str(action.get("action") or "").strip().lower()
    if act not in CDP_ACTION_NAMES:
        raise ValueError(f"Unsupported CDP action: {act!r}")

    def _run(rpc: Callable[..., Dict[str, Any]]) -> Dict[str, Any]:
        if act == "navigate":
            target_u = assert_url_in_tab_scope(str(action.get("url") or ""), bound_host)
            rpc("Page.navigate", {"url": target_u})
            wait_s = max(0.05, min(15.0, float(action.get("wait_seconds") or 0.8)))
            time.sleep(wait_s)
            info = _eval_value(rpc, "({readyState: document.readyState, title: document.title, href: location.href})") or {}
            href = str(info.get("href") or target_u)
            assert_url_in_tab_scope(href, bound_host)
            return {
                "action": "navigate",
                "status": "passed",
                "result": _redact_obj({"readyState": info.get("readyState"), "title": info.get("title"), "href": href}),
            }

        # Every non-navigate action verifies the current tab is still inside bound_host.
        _verify_live_tab_href(rpc, bound_host, allow_blank=False)

        if act == "click":
            sel = str(action.get("selector") or "")
            txt = str(action.get("text") or "")
            if not sel and not txt:
                raise ValueError("click action requires 'selector' or 'text'")
            js = (
                "(() => {"
                f"const sel={json.dumps(sel)}, txt={json.dumps(txt)};"
                "let el = sel ? document.querySelector(sel) : null;"
                "if (!el && txt) {"
                "  const norm = txt.trim().toLowerCase();"
                "  for (const c of document.querySelectorAll('button,a,[role=\"button\"],input[type=\"submit\"]')) {"
                "    if (((c.innerText || c.value || '').trim().toLowerCase()).includes(norm)) { el = c; break; }"
                "  }"
                "}"
                "if (!el) return {found:false};"
                "el.scrollIntoView({block:'center',inline:'center'});"
                "el.click();"
                "return {found:true, tag:el.tagName, text:(el.innerText || el.value || '').trim().slice(0,120)};"
                "})()"
            )
            val = _eval_value(rpc, js) or {}
            time.sleep(max(0.05, min(10.0, float(action.get("wait_seconds") or 0.3))))
            ok = bool(val.get("found"))
            return {
                "action": "click",
                "selector": sel or txt,
                "status": "passed" if ok else "failed",
                "result": _redact_obj(val),
            }

        if act == "fill":
            sel = str(action.get("selector") or "")
            val_str = str(action.get("value") or "")
            if not sel:
                raise ValueError("fill action requires 'selector'")
            # Value goes directly to DOM over loopback CDP; NEVER echo or store raw value in result.
            js = (
                "(() => {"
                f"const el = document.querySelector({json.dumps(sel)});"
                "if (!el) return {found:false};"
                "el.focus();"
                f"el.value = {json.dumps(val_str)};"
                "el.dispatchEvent(new Event('input', {bubbles:true}));"
                "el.dispatchEvent(new Event('change', {bubbles:true}));"
                "return {found:true};"
                "})()"
            )
            val = _eval_value(rpc, js) or {}
            ok = bool(val.get("found"))
            return {
                "action": "fill",
                "selector": sel,
                "status": "passed" if ok else "failed",
                "result": {"found": ok, "value_length": len(val_str), "redacted": True},
            }

        if act == "press_key":
            key_name = str(action.get("key") or "Enter")
            rpc("Input.dispatchKeyEvent", {"type": "keyDown", "key": key_name})
            rpc("Input.dispatchKeyEvent", {"type": "keyUp", "key": key_name})
            return {"action": "press_key", "key": key_name, "status": "passed"}

        if act == "wait_selector":
            sel = str(action.get("selector") or "")
            if not sel:
                raise ValueError("wait_selector action requires 'selector'")
            wait_limit = max(0.2, min(30.0, float(action.get("timeout_seconds") or 8.0)))
            deadline = time.monotonic() + wait_limit
            found = False
            while time.monotonic() < deadline:
                val = _eval_value(rpc, f"Boolean(document.querySelector({json.dumps(sel)}))")
                if bool(val):
                    found = True
                    break
                time.sleep(0.2)
            return {
                "action": "wait_selector",
                "selector": sel,
                "status": "passed" if found else "failed",
                "result": {"found": found},
            }

        if act == "assert_text":
            contains = str(action.get("contains") or action.get("text") or "")
            sel = str(action.get("selector") or "")
            if not contains:
                raise ValueError("assert_text action requires 'contains'")
            js = (
                f"(() => {{ const root = {json.dumps(sel)} ? document.querySelector({json.dumps(sel)}) : document.body;"
                " if (!root) return {found:false, matched:false};"
                f" const txt = String(root.innerText || ''); return {{found:true, matched: txt.includes({json.dumps(contains)})}}; }})()"
            )
            val = _eval_value(rpc, js) or {}
            ok = bool(val.get("found")) and bool(val.get("matched"))
            return {
                "action": "assert_text",
                "selector": sel or "body",
                "status": "passed" if ok else "failed",
                "result": {"found": bool(val.get("found")), "matched": bool(val.get("matched"))},
            }

        if act == "wait":
            secs = max(0.05, min(30.0, float(action.get("seconds") or 0.5)))
            time.sleep(secs)
            return {"action": "wait", "status": "passed", "seconds": secs}

        if act == "screenshot":
            shot = rpc("Page.captureScreenshot", {"format": "png"})
            b64 = str((shot.get("result") or {}).get("data") or "")
            digest = hashlib.sha256(b64.encode("ascii")).hexdigest() if b64 else ""
            return {
                "action": "screenshot",
                "status": "passed" if b64 else "failed",
                "result": {"bytes": len(b64), "sha256": digest},
            }

        # eval
        js_expr = str(action.get("js") or "document.title")
        val = _eval_value(rpc, js_expr)
        return {"action": "eval", "status": "passed", "result": _redact_obj(val)}

    return _cdp_rpc_session(ws_url, _run, timeout=timeout)


def execute_cdp_tab_action(
    ws_url: str,
    action: Dict[str, Any],
    *,
    bound_host: str,
    timeout: float = 15.0,
    cdp_runner: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Execute one CDP action strictly within `bound_host`."""
    act = str(action.get("action") or "").strip().lower()
    if act == "navigate":
        assert_url_in_tab_scope(str(action.get("url") or ""), bound_host)
    runner_fn = cdp_runner or _default_cdp_action_runner
    return runner_fn(ws_url, action, bound_host=bound_host, timeout=timeout)


def _default_focus_and_verify_bound_tab(ws_url: str, bound_host: str, *, timeout: float = 10.0) -> str:
    def _run(rpc: Callable[..., Dict[str, Any]]) -> str:
        rpc("Page.bringToFront", {})
        return _verify_live_tab_href(rpc, bound_host, allow_blank=False)

    return str(_cdp_rpc_session(ws_url, _run, timeout=timeout))


def execute_kvm_tab_action(
    action: Dict[str, Any],
    *,
    session: BoundTabSession,
    mcp_client: Optional[TwinerdMcpClient] = None,
    kvm_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    tab_focus_verifier: Optional[Callable[[str, str], str]] = None,
    cdp_runner: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Focus/verify the scoped browser tab, acquire KVM control, execute one KVM action, and release."""
    act = str(action.get("action") or "").strip().lower()
    if act not in KVM_ACTION_NAMES:
        raise ValueError(f"Unsupported KVM action: {act!r}")

    verify_fn = tab_focus_verifier or (lambda w, h: _default_focus_and_verify_bound_tab(w, h))
    verified_url = verify_fn(session.ws_url, session.bound_host)
    assert_url_in_tab_scope(verified_url, session.bound_host)

    own_client = mcp_client is None and kvm_executor is None
    client = mcp_client or (None if kvm_executor is not None else TwinerdMcpClient())
    control_held = False

    def _call(tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if kvm_executor is not None:
            return kvm_executor(tool, args)
        assert client is not None
        return client.call_tool(tool, args)

    try:
        if own_client and client is not None:
            client.connect()
        _call("control_acquire", {"target_id": session.vm, "client_id": "cotutorial-twinerd-tab", "timeout": 120})
        control_held = True

        if act in ("kvm_observe", "desktop_observe"):
            obs = _call("desktop_observe", {"target_id": session.vm})
            imgs = obs.get("images") or []
            b64 = str(imgs[0].get("data") or "") if imgs and isinstance(imgs[0], dict) else ""
            digest = hashlib.sha256(b64.encode("ascii")).hexdigest() if b64 else ""
            return {
                "action": "kvm_observe",
                "status": "failed" if obs.get("isError") else "passed",
                "result": {"images": len(imgs), "bytes": len(b64), "sha256": digest},
            }

        if act in ("kvm_click", "desktop_click"):
            res = _call(
                "desktop_click",
                {
                    "target_id": session.vm,
                    "x": int(action.get("x") or 0),
                    "y": int(action.get("y") or 0),
                    "button": str(action.get("button") or "left"),
                },
            )
            return {"action": "kvm_click", "status": "failed" if res.get("isError") else "passed", "result": {"x": int(action.get("x") or 0), "y": int(action.get("y") or 0)}}

        if act in ("kvm_drag", "desktop_drag"):
            args = {
                "target_id": session.vm,
                "start_x": int(action.get("start_x") or 0),
                "start_y": int(action.get("start_y") or 0),
                "end_x": int(action.get("end_x") or 0),
                "end_y": int(action.get("end_y") or 0),
            }
            res = _call("desktop_drag", args)
            return {"action": "kvm_drag", "status": "failed" if res.get("isError") else "passed", "result": {"from": [args["start_x"], args["start_y"]], "to": [args["end_x"], args["end_y"]]}}

        if act in ("kvm_scroll", "desktop_scroll"):
            args = {
                "target_id": session.vm,
                "x": int(action.get("x") or 0),
                "y": int(action.get("y") or 0),
                "direction": str(action.get("direction") or "down"),
                "amount": int(action.get("amount") or 3),
            }
            res = _call("desktop_scroll", args)
            return {"action": "kvm_scroll", "status": "failed" if res.get("isError") else "passed", "result": {"direction": args["direction"], "amount": args["amount"]}}

        if act in ("kvm_type", "text_insert"):
            txt = str(action.get("text") or action.get("value") or "")
            res = _call("text_insert", {"target_id": session.vm, "text": txt})
            return {
                "action": "kvm_type",
                "status": "failed" if res.get("isError") else "passed",
                "result": {"text_length": len(txt), "redacted": True},
            }

        if act in ("kvm_key", "keyboard_press"):
            combo = str(action.get("combo") or action.get("key") or "Return")
            res = _call("keyboard_press", {"target_id": session.vm, "combo": combo})
            return {"action": "kvm_key", "status": "failed" if res.get("isError") else "passed", "result": {"combo": combo}}

        if act in ("kvm_wait", "desktop_wait"):
            secs = max(0.1, min(30.0, float(action.get("seconds") or 1.0)))
            res = _call("desktop_wait", {"target_id": session.vm, "seconds": secs})
            return {"action": "kvm_wait", "status": "failed" if res.get("isError") else "passed", "result": {"seconds": secs}}

        # kvm_plan: observe screen + plan via OQLLM vision/POA and run non-human actions
        obs = _call("desktop_observe", {"target_id": session.vm})
        imgs = obs.get("images") or []
        frame_b64 = str(imgs[0].get("data") or "") if imgs and isinstance(imgs[0], dict) else ""
        step_stub = TutorialStep(
            id="kvm-plan",
            title=str(action.get("goal") or "Scoped KVM Step"),
            actor="machine",
            kind="write",
            description=str(action.get("description") or action.get("goal") or "Execute UI goal inside scoped tab"),
        )
        planned = plan_kvm_demo_actions(step_stub, screenshot_b64=frame_b64 or None, novnc_url=session.novnc_url, use_llm=bool(action.get("use_llm", True)))
        sub_outcomes: List[Dict[str, Any]] = []
        for pact in planned:
            if pact.human_only:
                return {"action": "kvm_plan", "status": "failed", "error": "human_boundary_encountered", "description": redact_text_or_empty(pact.description)}
            r = execute_kvm_route(pact, connector=session.connector, target_id=session.vm, mcp_client=client, kvm_executor=kvm_executor)
            sub_outcomes.append({"tool": pact.mcp_tool, "ok": not r.get("isError", False)})
        return {"action": "kvm_plan", "status": "passed", "result": {"planned_count": len(planned), "executed": sub_outcomes}}
    finally:
        if control_held:
            try:
                _call("control_release", {"target_id": session.vm, "client_id": "cotutorial-twinerd-tab"})
            except Exception:
                pass
        if own_client and client is not None:
            client.close()


def redact_text_or_empty(text: str) -> str:
    from cotutorial import redact_secrets

    return redact_secrets(str(text or ""))


def execute_twinerd_step(
    step: TutorialStep,
    *,
    session: BoundTabSession,
    global_allowed: Sequence[str] = (),
    per_step: Optional[Dict[str, Sequence[str]]] = None,
    command_timeout: int = 30,
    mcp_client: Optional[TwinerdMcpClient] = None,
    cdp_runner: Optional[Callable[..., Dict[str, Any]]] = None,
    kvm_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    tab_focus_verifier: Optional[Callable[[str, str], str]] = None,
) -> Dict[str, Any]:
    """Execute one `TutorialStep` strictly within `session` (CDP/KVM actions, or allowlisted shell fallback)."""
    actions = parse_twinerd_step_actions(step)
    if not actions:
        from cotutorial.runner import _declared_step_commands, _execute_step_commands

        if _declared_step_commands(step):
            return _execute_step_commands(
                step,
                global_allowed=tuple(global_allowed),
                per_step=dict(per_step or {}),
                command_timeout=command_timeout,
            )
        return {
            "status": "passed",
            "executor": "twinerd",
            "novnc_url": session.novnc_url,
            "bound_url": session.bound_url,
            "target_id": session.target_id,
            "message": "No CDP/KVM or shell actions declared on step.",
            "actions": [],
        }

    outcomes: List[Dict[str, Any]] = []
    for idx, act in enumerate(actions):
        act_name = str(act.get("action") or "").strip().lower()
        try:
            if act_name in CDP_ACTION_NAMES:
                res = execute_cdp_tab_action(
                    session.ws_url,
                    act,
                    bound_host=session.bound_host,
                    cdp_runner=cdp_runner,
                )
            elif act_name in KVM_ACTION_NAMES:
                res = execute_kvm_tab_action(
                    act,
                    session=session,
                    mcp_client=mcp_client,
                    kvm_executor=kvm_executor,
                    tab_focus_verifier=tab_focus_verifier,
                    cdp_runner=cdp_runner,
                )
            else:
                res = {"action": act_name, "status": "failed", "error": f"unsupported_twinerd_action:{act_name}"}
        except TabScopeViolationError as exc:
            outcomes.append({"index": idx + 1, "action": act_name, "status": "failed", "error": "tab_scope_violation", "message": redact_text_or_empty(str(exc))})
            return {
                "status": "failed",
                "executor": "twinerd",
                "error": "tab_scope_violation",
                "message": redact_text_or_empty(str(exc)),
                "novnc_url": session.novnc_url,
                "bound_url": session.bound_url,
                "target_id": session.target_id,
                "actions": outcomes,
            }
        except Exception as exc:
            outcomes.append({"index": idx + 1, "action": act_name, "status": "failed", "error": type(exc).__name__, "message": redact_text_or_empty(str(exc))})
            return {
                "status": "failed",
                "executor": "twinerd",
                "error": type(exc).__name__,
                "message": redact_text_or_empty(str(exc)),
                "novnc_url": session.novnc_url,
                "bound_url": session.bound_url,
                "target_id": session.target_id,
                "actions": outcomes,
            }

        entry = {"index": idx + 1, **res}
        outcomes.append(entry)
        if res.get("status") != "passed":
            return {
                "status": "failed",
                "executor": "twinerd",
                "message": f"Twinerd action {act_name!r} did not pass.",
                "novnc_url": session.novnc_url,
                "bound_url": session.bound_url,
                "target_id": session.target_id,
                "actions": outcomes,
            }

    return {
        "status": "passed",
        "executor": "twinerd",
        "message": f"Executed {len(outcomes)} scoped-tab action(s) in {session.bound_host} ({session.display}).",
        "novnc_url": session.novnc_url,
        "bound_url": session.bound_url,
        "bound_host": session.bound_host,
        "display": session.display,
        "target_id": session.target_id,
        "session_transfer": session.session_transfer_meta,
        "actions": outcomes,
    }


def redact_twinerd_action_command(raw_command: str) -> str:
    """Redact sensitive input payloads from serialized `twinerd-action` strings without crashing."""
    try:
        parsed = decode_twinerd_action_command(raw_command)
    except ValueError:
        return raw_command
    if not parsed:
        return raw_command
    act_name = str(parsed.get("action") or "").strip().lower()
    if act_name in ("fill", "kvm_type", "text_insert"):
        clean = dict(parsed)
        if clean.get("value"):
            clean["value"] = "<redacted>"
        if clean.get("text"):
            clean["text"] = "<redacted>"
        return encode_twinerd_action_command(clean)
    return raw_command


def sanitize_tutorial_dict_for_display(tut_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Return a shallow copy of a tutorial dict with secret payloads redacted in twinerd-action commands."""
    out = dict(tut_dict)
    clean_steps: List[Dict[str, Any]] = []
    for st in tut_dict.get("steps") or []:
        if not isinstance(st, dict):
            continue
        sc = dict(st)
        if isinstance(sc.get("command"), str):
            sc["command"] = redact_twinerd_action_command(sc["command"])
        if isinstance(sc.get("bang_commands"), list):
            sc["bang_commands"] = [
                redact_twinerd_action_command(str(c)) if isinstance(c, str) else c for c in sc["bang_commands"]
            ]
        clean_steps.append(sc)
    out["steps"] = clean_steps
    return out


def parse_cli_action_json(raw: str) -> Dict[str, Any]:
    """Parse one `--action '{...}'` JSON string for `cotutorial registry save`."""
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"--action must be valid JSON: {exc}") from exc
    if not isinstance(parsed, dict) or not str(parsed.get("action") or "").strip():
        raise ValueError("--action JSON object must include non-empty 'action'")
    return dict(parsed)
