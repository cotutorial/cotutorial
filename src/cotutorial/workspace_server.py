"""Loopback-only split-screen Co-Execution Workspace server (VM noVNC + Redacted Chat + Host Lockerless Relay)."""

from __future__ import annotations

import html
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from cotutorial import __version__, redact_secrets
from cotutorial.oqllm_bridge import resolve_oqllm_token
from cotutorial.secret_relay import (
    build_browser_clone_plan,
    build_seal_clipboard_plan,
    build_service_share_plan,
    create_ephemeral_secret_relay,
    execute_seal_clipboard,
)
from cotutorial.portal_sync import execute_browser_scenario_cdp, list_local_runs, save_executed_run_to_portal
from cotutorial.twinerd_bridge import discover_twinerd_targets

_FORBIDDEN_CHAT_KEYS = (
    "password",
    "otp",
    "totp",
    "secret_value",
    "api_key",
    "private_key",
    "passphrase",
    "raw_secret",
    "token_value",
)


def assert_loopback_host(host: str) -> str:
    h = (host or "127.0.0.1").strip()
    if h not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"Workspace server must bind strictly to loopback, refused host={h!r}")
    return h


def render_workspace_html(*, csrf_token: str, vm_name: str = "default", novnc_url: str = "") -> str:
    safe_vm = html.escape(vm_name)
    safe_novnc = html.escape(novnc_url or "http://127.0.0.1:56791/vnc.html?autoconnect=true&resize=scale")
    safe_csrf = html.escape(csrf_token)
    return f"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <title>cotutorial Workspace ({safe_vm}) — Split-Screen VM + Chat + Lockerless</title>
  <style>
    body {{ margin:0; font-family:system-ui,sans-serif; background:#0b1020; color:#e8eefc; padding:16px; }}
    .card {{ background:#131a2e; border:1px solid #253052; border-radius:10px; padding:12px; margin-bottom:12px; }}
    .split {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
    @media (max-width:900px) {{ .split {{ grid-template-columns:1fr; }} }}
    iframe {{ width:100%; height:440px; border:1px solid #253052; border-radius:8px; background:#050811; }}
    input, select {{ width:100%; box-sizing:border-box; padding:8px; background:#080d1b; color:#e8eefc; border:1px solid #253052; border-radius:8px; margin:4px 0; }}
    button {{ padding:8px 12px; border-radius:8px; border:1px solid #4f8cff; background:#4f8cff; color:#fff; cursor:pointer; font-weight:600; }}
    .sec {{ border-color:#8b5cf6; }}
    pre {{ background:#080d1b; padding:8px; border-radius:8px; overflow-x:auto; font-size:12px; }}
  </style>
</head>
<body>
  <div class="card">
    <h2>Twinerd VM Monitor ({safe_vm}) — Local Loopback Workspace</h2>
    <input id="novnc" type="url" value="{safe_novnc}">
    <iframe id="frame" src="{safe_novnc}" title="Twinerd noVNC"></iframe>
    <button type="button" onclick="planClone()">1. Clone Host Browser Tabs + Lockerless Passwords</button>
    <pre id="clone-out"></pre>
  </div>
  <div class="split">
    <div class="card">
      <h3>Co-Execution Chat (Redacted Control Plane)</h3>
      <div id="chat-log"></div>
      <input id="chat-msg" type="text" placeholder="Wpisz pytanie / stan w VM (nigdy 2FA/hasla!)...">
      <button type="button" onclick="sendChat()">Send Chat</button>
    </div>
    <div class="card sec">
      <h3>Security Data Relay (Direct Lockerless Secret Plane)</h3>
      <select id="sec-kind"><option value="otp">Phone 2FA / OTP</option><option value="password">Extra Password</option><option value="api_key">API Key</option></select>
      <input id="sec-origin" type="url" value="https://openrouter.ai">
      <input id="sec-val" type="password" autocomplete="off" placeholder="Maskowany kod 2FA / haslo...">
      <button type="button" onclick="sendSecret()">Send Direct to Lockerless (1-use)</button>
      <div id="sec-res"></div>
      <hr>
      <button type="button" onclick="sealClipboard()">Seal VM Clipboard -&gt; Lockerless</button>
      <button type="button" onclick="shareCodex()">Share OQLLM -&gt; Codex (TellMesh)</button>
      <pre id="share-out"></pre>
    </div>
  </div>
<script>
const CSRF = "{safe_csrf}";
async function postLocal(path, body) {{
  const r = await fetch(path, {{
    method: "POST",
    headers: {{"Content-Type": "application/json", "X-Cotutorial-Token": CSRF}},
    body: JSON.stringify(body)
  }});
  return r.json();
}}
async function planClone() {{
  const d = await postLocal("/local/clone-plan", {{browser:"auto", vm_name:"{safe_vm}"}});
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
async function sendChat() {{
  const inp = document.getElementById("chat-msg");
  const d = await postLocal("/local/chat", {{message: inp.value}});
  inp.value = "";
  const p = document.createElement("pre");
  p.textContent = JSON.stringify(d, null, 2);
  document.getElementById("chat-log").appendChild(p);
  if (d.requires_security_input) document.getElementById("sec-val").focus();
}}
async function sendSecret() {{
  const inp = document.getElementById("sec-val");
  const d = await postLocal("/local/secret-relay", {{
    secret_value: inp.value,
    kind: document.getElementById("sec-kind").value,
    origin: document.getElementById("sec-origin").value,
    vm_name: "{safe_vm}",
    dry_run: false
  }});
  inp.value = "";
  document.getElementById("sec-res").textContent = JSON.stringify(d);
}}
async function sealClipboard() {{
  const d = await postLocal("/local/seal-clipboard", {{vault_name:"openrouter", origin:document.getElementById("sec-origin").value, vm_name:"{safe_vm}"}});
  document.getElementById("share-out").textContent = JSON.stringify(d, null, 2);
}}
async function shareCodex() {{
  const d = await postLocal("/local/share-service", {{service:"oqllm", target_agent:"codex", secret_name:"openrouter", vm_name:"{safe_vm}"}});
  document.getElementById("share-out").textContent = JSON.stringify(d, null, 2);
}}
</script>
</body>
</html>"""


class WorkspaceAppState:
    def __init__(self, *, vm_name: str = "default", novnc_url: str = "", csrf_token: Optional[str] = None) -> None:
        self.vm_name = vm_name
        self.novnc_url = novnc_url
        self.csrf_token = csrf_token or secrets.token_urlsafe(24)


def dispatch_workspace_request(
    state: WorkspaceAppState,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    csrf_header: str = "",
) -> tuple[int, str, bytes]:
    m = method.upper()
    p = path.split("?", 1)[0]
    payload = body or {}

    if m == "GET" and p == "/":
        doc = render_workspace_html(csrf_token=state.csrf_token, vm_name=state.vm_name, novnc_url=state.novnc_url)
        return 200, "text/html; charset=utf-8", doc.encode("utf-8")

    if m == "GET" and p == "/local/status":
        out = {
            "schema": "cotutorial.workspace-status/v1",
            "ok": True,
            "version": __version__,
            "vm_name": state.vm_name,
            "twinerd": discover_twinerd_targets(),
            "oqllm_configured": bool(resolve_oqllm_token()),
        }
        return 200, "application/json", json.dumps(out, ensure_ascii=False).encode("utf-8")

    if m == "GET" and p == "/local/runs":
        return 200, "application/json", json.dumps({"schema": "cotutorial.local-runs/v1", "runs": list_local_runs()}, ensure_ascii=False).encode("utf-8")

    if m != "POST":
        return 404, "application/json", json.dumps({"error": "not_found"}).encode("utf-8")

    if not hmac_eq(csrf_header, state.csrf_token):
        return 403, "application/json", json.dumps({"error": "csrf_token_required"}).encode("utf-8")

    if p == "/local/clone-plan":
        domains = payload.get("domains") or []
        plan = build_browser_clone_plan(
            browser=str(payload.get("browser") or "auto"),
            vm_name=str(payload.get("vm_name") or state.vm_name),
            domains=[str(d) for d in domains] if isinstance(domains, list) else None,
        )
        return 200, "application/json", json.dumps(plan, ensure_ascii=False).encode("utf-8")

    if p == "/local/chat":
        for bad in _FORBIDDEN_CHAT_KEYS:
            if bad in payload and str(payload[bad]).strip():
                return 400, "application/json", json.dumps(
                    {"error": "secret_plane_violation", "message": f"Never send `{bad}` to /local/chat; use /local/secret-relay."}
                ).encode("utf-8")
        msg = redact_secrets(str(payload.get("message") or ""))
        lower = msg.lower()
        needs_sec = any(k in lower for k in ("2fa", "otp", "totp", "sms", "telefon", "phone", "haslo", "hasło", "password", "pin", "api key", "klucz api"))
        res = {
            "schema": "cotutorial.twinerd-chat/v1",
            "redacted_message": msg,
            "requires_security_input": needs_sec,
            "security_input_kind": "otp" if any(k in lower for k in ("2fa", "otp", "totp", "sms", "telefon", "phone")) else ("password" if needs_sec else None),
            "reply": "Use Security Data drawer (direct Lockerless relay)." if needs_sec else "Workspace ready.",
        }
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/secret-relay":
        sec = str(payload.get("secret_value") or "")
        if not sec:
            return 400, "application/json", json.dumps({"error": "secret_value_required"}).encode("utf-8")
        res = create_ephemeral_secret_relay(
            sec,
            kind=str(payload.get("kind") or "otp"),
            origin=str(payload.get("origin") or ""),
            ttl=int(payload.get("ttl") or 90),
            target_vm=str(payload.get("vm_name") or state.vm_name),
            dry_run=bool(payload.get("dry_run", False)),
        )
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/seal-clipboard":
        vname = str(payload.get("vault_name") or "openrouter")
        origin = str(payload.get("origin") or "https://openrouter.ai")
        if payload.get("execute"):
            res = execute_seal_clipboard(vname, origin, field=str(payload.get("field") or "api_key"))
        else:
            res = build_seal_clipboard_plan(vault_name=vname, origin=origin, vm_name=str(payload.get("vm_name") or state.vm_name))
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/share-service":
        res = build_service_share_plan(
            service=str(payload.get("service") or "oqllm"),
            target_agent=str(payload.get("target_agent") or "codex"),
            secret_name=str(payload.get("secret_name") or "openrouter"),
            origin=str(payload.get("origin") or "https://openrouter.ai"),
            vm_name=str(payload.get("vm_name") or state.vm_name),
        )
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/browser/scenario":
        url = str(payload.get("url") or "https://user.cotutorial.com")
        res = execute_browser_scenario_cdp(
            url,
            steps=payload.get("steps") if isinstance(payload.get("steps"), list) else None,
            title=str(payload.get("title") or ""),
            scenario_id=str(payload.get("scenario_id") or ""),
            cdp_port=int(payload.get("cdp_port") or 0),
            headless=bool(payload.get("headless", True)),
            save_portal=bool(payload.get("save_portal", False)),
            api_base=payload.get("api_base"),
            vm_name=str(payload.get("vm_name") or state.vm_name),
        )
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/runs/save":
        tut = payload.get("tutorial") if isinstance(payload.get("tutorial"), dict) else {"id": str(payload.get("template_id") or "custom"), "title": str(payload.get("title") or "Saved Scenario"), "steps": []}
        res = save_executed_run_to_portal(
            tut,
            run_state=payload.get("run") if isinstance(payload.get("run"), dict) else None,
            api_base=payload.get("api_base"),
            source=str(payload.get("source") or "cotutorial-workspace"),
            vm_name=str(payload.get("vm_name") or state.vm_name),
        )
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    return 404, "application/json", json.dumps({"error": "not_found"}).encode("utf-8")


def hmac_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


def create_workspace_server(
    *,
    host: str = "127.0.0.1",
    port: int = 18442,
    vm_name: str = "default",
    novnc_url: str = "",
) -> ThreadingHTTPServer:
    safe_host = assert_loopback_host(host)
    state = WorkspaceAppState(vm_name=vm_name, novnc_url=novnc_url)

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # suppress default HTTP access logs on workspace server

        def _write_cors(self) -> None:
            origin = str(self.headers.get("Origin") or "")
            if origin.startswith(("http://127.0.0.1", "http://localhost", "https://user.cotutorial.com")):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Cotutorial-Token")

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._write_cors()
            self.end_headers()

        def do_GET(self) -> None:
            status, ctype, raw = dispatch_workspace_request(state, "GET", self.path)
            self.send_response(status)
            self._write_cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            length = min(65536, max(0, int(self.headers.get("Content-Length") or "0")))
            raw_body = self.rfile.read(length) if length else b"{}"
            try:
                parsed = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                parsed = {}
            csrf = str(self.headers.get("X-Cotutorial-Token") or "")
            status, ctype, raw = dispatch_workspace_request(state, "POST", self.path, parsed if isinstance(parsed, dict) else {}, csrf)
            self.send_response(status)
            self._write_cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer((safe_host, int(port)), _Handler)
    setattr(srv, "workspace_state", state)
    return srv
