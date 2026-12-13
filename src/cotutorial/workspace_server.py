"""Loopback-only split-screen Co-Execution Workspace server (VM noVNC + Redacted Chat + Host Lockerless Relay)."""

from __future__ import annotations

import html
import json
import re
import secrets
import shutil
import subprocess
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from cotutorial import __version__, redact_secrets
from cotutorial.browser_picker import open_selected_tab_in_twinerd, validate_open_tab_url
from cotutorial.oqllm_bridge import resolve_oqllm_token
from cotutorial.secret_relay import (
    build_browser_clone_plan,
    build_seal_clipboard_plan,
    build_service_share_plan,
    create_ephemeral_secret_relay,
    execute_seal_clipboard,
    list_recent_browser_tabs,
)
from cotutorial.models import TutorialStep
from cotutorial.portal_sync import _redact_obj, execute_browser_scenario_cdp, list_local_runs, save_executed_run_to_portal
from cotutorial.runner import run_tutorial
from cotutorial.tab_share import share_browser_tab_session
from cotutorial.twinerd_bridge import discover_twinerd_targets
from cotutorial.twinerd_executor import (
    TabScopeViolationError,
    bind_scoped_tab_session,
    encode_twinerd_action_command,
    execute_twinerd_step,
    parse_cli_action_json,
)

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
    <div style="display:flex;gap:8px;align-items:center;">
      <input id="novnc" type="url" value="{safe_novnc}">
      <button type="button" style="white-space:nowrap;" onclick="connectNoVnc()">Połącz noVNC</button>
    </div>
    <iframe id="frame" src="{safe_novnc}" title="Twinerd noVNC"></iframe>
    <button type="button" onclick="planClone()">1. Clone Host Browser Tabs + Lockerless Passwords</button>
    <div style="margin-top:10px;padding-top:10px;border-top:1px solid #253052;">
      <h4>2. Wybierz przeglądarkę i jedną z 10 ostatnich zakładek</h4>
      <select id="browser-select" onchange="onBrowserChange()">
        <option value="all">Wszystkie przeglądarki (top 10)</option>
      </select>
      <select id="tab-select">
        <option value="">Ładowanie 10 ostatnich zakładek...</option>
      </select>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;align-items:center;">
        <button type="button" onclick="loadBrowserTabs()">Odśwież zakładki</button>
        <button type="button" onclick="openSelectedTab()">Otwórz wybraną zakładkę w Twinerd</button>
        <button type="button" onclick="planSelectedDomainClone()">Zaplanuj klonowanie wybranej domeny</button>
        <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;"><input id="transfer-session" type="checkbox" checked style="width:auto;margin:0;"> Przenieś sesję z przeglądarki (cookies/sessionStorage tylko dla tej domeny)</label>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr auto auto;gap:8px;margin-top:8px;align-items:center;">
        <input id="share-scope" type="text" placeholder="Zakres (np. twinerd.com/heyasa/subactor-ops)">
        <input id="share-users" type="text" placeholder="Odbiorcy (e-mail lub pa_..., po przecinku)">
        <select id="share-access" style="width:auto;"><option value="view">view (podgląd)</option><option value="interactive">interactive</option></select>
        <button type="button" onclick="shareSelectedTab()">Udostępnij w TellMesh -&gt; url.twinerd.com</button>
      </div>
      <div style="margin-top:8px;">
        <label style="font-size:13px;display:block;margin-bottom:4px;">Scenariusz CDP + KVM dla wybranej zakładki (tylko domena tej karty; zero sekretów w odpowiedzi):</label>
        <textarea id="tab-scenario-actions" rows="3" style="width:100%;font-family:monospace;font-size:12px;" placeholder='[{{"action":"wait_selector","selector":"main","timeout_ms":5000}},{{"action":"kvm_observe","reason":"Sprawdź stan strony"}}]'></textarea>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;align-items:center;">
          <input id="tab-scenario-target" type="text" placeholder="Opcjonalnie: URL lub template registry cotutorial.com" style="flex:1;min-width:220px;">
          <label style="display:inline-flex;align-items:center;gap:4px;font-size:13px;"><input id="tab-scenario-dry-run" type="checkbox" style="width:auto;margin:0;"> dry-run</label>
          <button type="button" onclick="runTabScenario()">Uruchom scenariusz CDP/KVM w tej karcie</button>
        </div>
      </div>
    </div>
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
  const d = await postLocal("/local/clone-plan", {{browser: selectedBrowser(), vm_name:"{safe_vm}"}});
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
let BROWSER_TABS_STATE = null;
function selectedBrowser() {{
  const el = document.getElementById("browser-select");
  return el ? (el.value || "all") : "all";
}}
function selectedTabItem() {{
  const sel = document.getElementById("tab-select");
  if (!sel || !sel.value) return null;
  const parts = sel.value.split("|");
  const idx = parseInt(parts[0], 10);
  const b = selectedBrowser();
  const list = (b === "all")
    ? (BROWSER_TABS_STATE && BROWSER_TABS_STATE.tabs) || []
    : ((BROWSER_TABS_STATE && BROWSER_TABS_STATE.tabs_by_browser && BROWSER_TABS_STATE.tabs_by_browser[b]) || []);
  return list[idx] || null;
}}
function renderTabOptions() {{
  const tabSel = document.getElementById("tab-select");
  if (!tabSel) return;
  const b = selectedBrowser();
  const list = (b === "all")
    ? (BROWSER_TABS_STATE && BROWSER_TABS_STATE.tabs) || []
    : ((BROWSER_TABS_STATE && BROWSER_TABS_STATE.tabs_by_browser && BROWSER_TABS_STATE.tabs_by_browser[b]) || []);
  tabSel.innerHTML = "";
  if (!list.length) {{
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Brak wykrytych ostatnich zakładek";
    tabSel.appendChild(opt);
    return;
  }}
  list.forEach((t, i) => {{
    const opt = document.createElement("option");
    opt.value = String(i) + "|" + t.browser;
    const labelTitle = t.title ? (t.title + " — ") : "";
    opt.textContent = "[" + (i + 1) + "] [" + t.browser + "] " + labelTitle + t.url;
    tabSel.appendChild(opt);
  }});
}}
function onBrowserChange() {{
  renderTabOptions();
}}
async function loadBrowserTabs() {{
  const r = await fetch("/local/browser-tabs?browser=all&limit=10");
  BROWSER_TABS_STATE = await r.json();
  const bSel = document.getElementById("browser-select");
  const prev = bSel.value || "all";
  bSel.innerHTML = "";
  const allOpt = document.createElement("option");
  allOpt.value = "all";
  allOpt.textContent = "Wszystkie przeglądarki (top " + ((BROWSER_TABS_STATE.tabs || []).length) + ")";
  bSel.appendChild(allOpt);
  (BROWSER_TABS_STATE.browsers || []).forEach((b) => {{
    const opt = document.createElement("option");
    opt.value = b.browser;
    opt.textContent = b.browser + " (" + (b.tab_count || 0) + " zakładek)";
    bSel.appendChild(opt);
  }});
  bSel.value = Array.from(bSel.options).some((o) => o.value === prev) ? prev : "all";
  renderTabOptions();
}}
function connectNoVnc() {{
  const inp = document.getElementById("novnc");
  const frm = document.getElementById("frame");
  if (inp && frm && inp.value) frm.src = inp.value;
}}
async function openSelectedTab() {{
  const item = selectedTabItem();
  if (!item) {{
    document.getElementById("clone-out").textContent = "Wybierz najpierw zakładkę z listy.";
    return;
  }}
  const novncInp = document.getElementById("novnc");
  const trChk = document.getElementById("transfer-session");
  const d = await postLocal("/local/open-tab", {{
    browser: item.browser,
    url: item.url,
    vm_name: "{safe_vm}",
    novnc_url: novncInp ? novncInp.value : "",
    transfer_session: trChk ? Boolean(trChk.checked) : true,
    execute: true
  }});
  if (d && d.novnc_url) {{
    if (novncInp) novncInp.value = d.novnc_url;
    const frm = document.getElementById("frame");
    if (frm && frm.src !== d.novnc_url) frm.src = d.novnc_url;
  }}
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
async function planSelectedDomainClone() {{
  const item = selectedTabItem();
  const domains = item && item.domain ? [item.domain] : [];
  const d = await postLocal("/local/clone-plan", {{
    browser: item ? item.browser : selectedBrowser(),
    domains: domains,
    vm_name: "{safe_vm}"
  }});
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
async function shareSelectedTab() {{
  const item = selectedTabItem();
  if (!item) {{
    document.getElementById("clone-out").textContent = "Wybierz najpierw zakładkę z listy.";
    return;
  }}
  const novncInp = document.getElementById("novnc");
  const trChk = document.getElementById("transfer-session");
  const d = await postLocal("/local/share-tab", {{
    browser: item.browser,
    url: item.url,
    title: item.title || "",
    scope: (document.getElementById("share-scope") || {{value: ""}}).value,
    allowed_users: (document.getElementById("share-users") || {{value: ""}}).value,
    access_level: (document.getElementById("share-access") || {{value: "view"}}).value,
    vm_name: "{safe_vm}",
    novnc_url: novncInp ? novncInp.value : "",
    store_session: trChk ? Boolean(trChk.checked) : true
  }});
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
async function runTabScenario() {{
  const sel = document.getElementById("tab-select");
  const opt = sel && sel.selectedOptions && sel.selectedOptions[0];
  const targetVal = (document.getElementById("tab-scenario-target").value || "").trim();
  if ((!opt || !opt.value) && !targetVal) {{ alert("Wybierz zakładkę lub podaj template cotutorial."); return; }}
  const rawActions = (document.getElementById("tab-scenario-actions").value || "").trim();
  let actions = [];
  if (rawActions) {{
    try {{
      const parsed = JSON.parse(rawActions);
      actions = Array.isArray(parsed) ? parsed : [parsed];
    }} catch (err) {{
      alert("Niepoprawny JSON akcji: " + err);
      return;
    }}
  }}
  const trChk = document.getElementById("transfer-session");
  const dryChk = document.getElementById("tab-scenario-dry-run");
  const d = await postLocal("/local/run-tab-scenario", {{
    url: (opt && opt.value) || "",
    browser: (opt && opt.dataset && opt.dataset.browser) || "auto",
    tab_index: (opt && opt.dataset && opt.dataset.index) ? Number(opt.dataset.index) : null,
    target: targetVal,
    actions: actions,
    transfer_session: trChk ? Boolean(trChk.checked) : true,
    dry_run: dryChk ? Boolean(dryChk.checked) : false,
    yes: true
  }});
  document.getElementById("clone-out").textContent = JSON.stringify(d, null, 2);
}}
loadBrowserTabs();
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


_HUMAN_INPUT_FIELDS = {"token", "password", "api_key", "client_secret", "private_key", "username"}
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


def _safe_vault_name(name: str) -> str:
    value = (name or "").strip()
    if not _SAFE_NAME_RE.match(value):
        raise ValueError("vault_name must match [A-Za-z0-9._:-]{1,80}")
    return value


def _safe_vault_origin(origin: str) -> str:
    value = (origin or "").strip().rstrip("/")
    if value.startswith("https://"):
        return value
    if value.startswith(("http://127.0.0.1", "http://localhost")):
        return value
    raise ValueError("origin must be an https URL (or loopback http)")


def _safe_vault_field(field: str) -> str:
    value = (field or "token").strip()
    if value not in _HUMAN_INPUT_FIELDS:
        raise ValueError(f"field must be one of: {', '.join(sorted(_HUMAN_INPUT_FIELDS))}")
    return value


def store_human_input(*, name: str, origin: str, field: str, secret_value: str) -> Dict[str, Any]:
    """Store operator-supplied data in Lockerless without logging or echoing it.

    The caller (automation) later uses ``lockerless lease --name ... --origin ... --field ...``.
    The value is passed to Lockerless over stdin, never through argv or the HTTP response.
    """
    if not secret_value:
        raise ValueError("secret_value is required")
    vault_name = _safe_vault_name(name)
    vault_origin = _safe_vault_origin(origin)
    vault_field = _safe_vault_field(field)
    binary = shutil.which("lockerless") or "lockerless"
    try:
        proc = subprocess.run(
            [binary, "put", "--name", vault_name, "--origin", vault_origin,
             "--field", vault_field, "--value-stdin"],
            input=secret_value + "\n",
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "error": "lockerless_unavailable"}
    if proc.returncode != 0:
        return {"ok": False, "error": "lockerless_put_failed", "returncode": proc.returncode}
    return {
        "schema": "cotutorial.human-input/v1",
        "ok": True,
        "stored": True,
        "name": vault_name,
        "origin": vault_origin,
        "field": vault_field,
        "secret_plane": "lockerless",
        "control_plane_redacted": True,
    }


def render_human_input_html(
    *,
    csrf_token: str,
    vm_name: str = "default",
    title: str = "Human input required",
    vault_name: str = "human-input",
    origin: str = "",
    field: str = "token",
    kind: str = "otp",
) -> str:
    safe_title = html.escape(title or "Human input required")
    safe_name = html.escape(vault_name)
    safe_origin = html.escape(origin)
    safe_field = html.escape(field)
    safe_csrf = html.escape(csrf_token)
    kind_options = "".join(
        f'<option value="{value}"{" selected" if value == kind else ""}>{label}</option>'
        for value, label in (
            ("otp", "Email / phone code (OTP)"),
            ("password", "Password"),
            ("api_key", "API key"),
            ("token", "Token"),
        )
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{safe_title} — cotutorial</title>
  <style>
    body {{ margin:0; font-family:system-ui,sans-serif; background:#0b1020; color:#e8eefc; padding:24px; }}
    .card {{ max-width:620px; margin:0 auto; background:#131a2e; border:1px solid #253052; border-radius:12px; padding:20px; }}
    h1 {{ font-size:20px; margin:0 0 8px; }}
    p {{ color:#aab6d6; line-height:1.45; }}
    .meta {{ background:#080d1b; border:1px solid #253052; border-radius:8px; padding:10px; font-size:13px; color:#aab6d6; }}
    label {{ display:block; margin:14px 0 6px; font-weight:600; }}
    input, select {{ width:100%; box-sizing:border-box; padding:10px; background:#080d1b; color:#e8eefc; border:1px solid #253052; border-radius:8px; }}
    button {{ margin-top:16px; padding:10px 16px; border-radius:8px; border:1px solid #4f8cff; background:#4f8cff; color:#fff; cursor:pointer; font-weight:700; }}
    button:disabled {{ opacity:.25; cursor:not-allowed; }}
    #result {{ margin-top:14px; }}
    .ok {{ color:#67e8a5; }}
    .err {{ color:#ff8a8a; }}
  </style>
</head>
<body>
  <div class="card sec">
    <h1>{safe_title}</h1>
    <p>This value goes <strong>directly to Lockerless</strong> over stdin. It is not sent to AI chat, not written to URLs, and not echoed back.</p>
    <div class="meta">
      <div>Vault name: <code>{safe_name}</code></div>
      <div>Origin: <code>{safe_origin or "(none)"}</code></div>
      <div>Field: <code>{safe_field}</code></div>
    </div>
    <label for="sec-kind">Kind</label>
    <select id="sec-kind">{kind_options}</select>
    <label for="sec-val">Value</label>
    <input id="sec-val" type="password" inputmode="numeric" autocomplete="one-time-code" placeholder="Paste the code here..." oninput="toggle()">
    <button id="sec-send" type="button" disabled onclick="sendValue()">Send to Lockerless</button>
    <div id="result"></div>
    <p style="font-size:12px;margin-top:18px">After storing, the automation leases the value by vault name, origin and field. Close this page when done.</p>
  </div>
<script>
const CSRF = {json.dumps(safe_csrf)};
const CFG = {json.dumps({"name": vault_name, "origin": origin, "field": field, "vm_name": vm_name})};
function toggle() {{
  const v = document.getElementById("sec-val").value.trim();
  document.getElementById("sec-send").disabled = !v;
}}
async function sendValue() {{
  const inp = document.getElementById("sec-val");
  const res = document.getElementById("result");
  res.textContent = "Sending...";
  try {{
    const r = await fetch("/local/human-input", {{
      method: "POST",
      headers: {{"Content-Type": "application/json", "X-Cotutorial-Token": CSRF}},
      body: JSON.stringify({{
        secret_value: inp.value,
        kind: document.getElementById("sec-kind").value,
        name: CFG.name,
        origin: CFG.origin,
        field: CFG.field,
        vm_name: CFG.vm_name
      }})
    }});
    const d = await r.json();
    inp.value = "";
    toggle();
    res.className = d.ok ? "ok" : "err";
    res.textContent = d.ok
      ? "Stored in Lockerless as " + d.name + " (" + d.field + "). Automation can lease it now."
      : "Failed: " + (d.error || "unknown error");
  }} catch (e) {{
    res.className = "err";
    res.textContent = "Failed to reach cotutorial workspace.";
  }}
}}
</script>
</body>
</html>"""


class WorkspaceAppState:
    def __init__(
        self,
        *,
        vm_name: str = "default",
        novnc_url: str = "",
        csrf_token: Optional[str] = None,
        form_only: bool = False,
        form_title: str = "Human input required",
        vault_name: str = "human-input",
        vault_origin: str = "",
        vault_field: str = "token",
        form_kind: str = "otp",
    ) -> None:
        self.vm_name = vm_name
        self.novnc_url = novnc_url
        self.csrf_token = csrf_token or secrets.token_urlsafe(24)
        self.form_only = bool(form_only)
        self.form_title = form_title
        self.vault_name = vault_name
        self.vault_origin = vault_origin
        self.vault_field = vault_field
        self.form_kind = form_kind


def dispatch_workspace_request(
    state: WorkspaceAppState,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    csrf_header: str = "",
) -> tuple[int, str, bytes]:
    m = method.upper()
    parsed = urllib.parse.urlsplit(path)
    p = parsed.path
    query = urllib.parse.parse_qs(parsed.query)
    payload = body or {}

    if m == "GET" and p == "/":
        if state.form_only:
            doc = render_human_input_html(
                csrf_token=state.csrf_token,
                vm_name=state.vm_name,
                title=state.form_title,
                vault_name=state.vault_name,
                origin=state.vault_origin,
                field=state.vault_field,
                kind=state.form_kind,
            )
        else:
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

    if m == "GET" and p == "/local/browser-tabs":
        browser_arg = str((query.get("browser") or ["all"])[0] or "all")
        raw_limit = (query.get("limit") or ["10"])[0]
        try:
            limit_val = int(raw_limit)
            snapshot = list_recent_browser_tabs(browser=browser_arg, limit=limit_val)
        except ValueError as exc:
            return 400, "application/json", json.dumps({"ok": False, "error": "invalid_request", "message": str(exc)}, ensure_ascii=False).encode("utf-8")
        return 200, "application/json", json.dumps(snapshot, ensure_ascii=False).encode("utf-8")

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

    if p == "/local/open-tab":
        try:
            safe_url = validate_open_tab_url(str(payload.get("url") or ""))
            cdp_port = int(payload.get("cdp_port") or 9224)
            req_novnc = str(payload.get("novnc_url") or state.novnc_url or "").strip() or None
            res = open_selected_tab_in_twinerd(
                browser=str(payload.get("browser") or "auto"),
                url=safe_url,
                vm=str(payload.get("vm_name") or state.vm_name),
                display=str(payload["display"]) if payload.get("display") else None,
                novnc_url=req_novnc,
                cdp_port=cdp_port,
                clone_domain=bool(payload.get("clone_domain", False)),
                transfer_session=bool(payload.get("transfer_session", True)),
                execute=bool(payload.get("execute", False)),
            )
        except ValueError as exc:
            return 400, "application/json", json.dumps({"ok": False, "error": "invalid_request", "message": str(exc)}, ensure_ascii=False).encode("utf-8")
        return 200, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/share-tab":
        try:
            ttl_raw = int(payload.get("ttl_s") or 3600)
            res = share_browser_tab_session(
                url=str(payload.get("url") or ""),
                browser=str(payload.get("browser") or "all"),
                title=str(payload.get("title") or ""),
                scope=str(payload.get("scope") or ""),
                allowed_users=payload.get("allowed_users") or "",
                access_level=str(payload.get("access_level") or "view"),
                open_mode=str(payload.get("open_mode") or "both"),
                ttl_s=ttl_raw,
                vm=str(payload.get("vm_name") or state.vm_name),
                novnc_url=str(payload.get("novnc_url") or state.novnc_url or "").strip() or None,
                display=str(payload["display"]) if payload.get("display") else None,
                store_session=bool(payload.get("store_session", True)),
                dry_run=bool(payload.get("dry_run", False)),
            )
        except (ValueError, RuntimeError) as exc:
            return 400, "application/json", json.dumps({"ok": False, "error": "invalid_request", "message": redact_secrets(str(exc))}, ensure_ascii=False).encode("utf-8")
        status = 200 if res.get("status") in ("shared", "dry_run") else 502
        return status, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

    if p == "/local/run-tab-scenario":
        tab_url = str(payload.get("url") or payload.get("tab_url") or "").strip()
        tab_match = str(payload.get("tab_match") or "").strip() or None
        target = str(payload.get("target") or payload.get("template_id") or "").strip()
        template_id = str(payload.get("template_id") or "").strip() or None
        browser = str(payload.get("browser") or "auto")
        tab_index = int(payload["tab_index"]) if payload.get("tab_index") not in (None, "") else None
        vm_name = str(payload.get("vm_name") or state.vm_name)
        novnc_url = str(payload.get("novnc_url") or state.novnc_url or "").strip() or None
        connector = str(payload.get("connector") or "twinerd")
        cdp_port = int(payload.get("cdp_port") or 0)
        transfer_session = bool(payload.get("transfer_session", payload.get("store_session", True)))
        dry_run = bool(payload.get("dry_run", False))
        yes = bool(payload.get("yes", True))

        if target:
            try:
                _tut, run = run_tutorial(
                    target,
                    template_id=template_id,
                    dry_run=dry_run,
                    yes=yes,
                    executor="twinerd",
                    tab_url=tab_url or None,
                    tab_index=tab_index,
                    tab_match=tab_match,
                    browser=browser,
                    novnc_url=novnc_url,
                    transfer_session=transfer_session,
                    vm=vm_name,
                    connector=connector,
                    cdp_port=cdp_port,
                )
            except TabScopeViolationError as exc:
                return 403, "application/json", json.dumps({"ok": False, "error": "tab_scope_violation", "message": redact_secrets(str(exc))}, ensure_ascii=False).encode("utf-8")
            except (ValueError, RuntimeError) as exc:
                return 400, "application/json", json.dumps({"ok": False, "error": "invalid_request", "message": redact_secrets(str(exc))}, ensure_ascii=False).encode("utf-8")
            status = 200 if run.overall_status in ("completed", "dry_run") else 502
            return status, "application/json", json.dumps(
                _redact_obj(
                    {
                        "ok": run.overall_status in ("completed", "dry_run"),
                        "schema": "cotutorial.twinerd-tab-scenario/v1",
                        "status": run.overall_status,
                        "run_id": run.run_id,
                        "step_results": run.step_results,
                    }
                ),
                ensure_ascii=False,
            ).encode("utf-8")

        if not tab_url and not tab_match:
            return 400, "application/json", json.dumps({"ok": False, "error": "missing_tab_url", "message": "Provide `url`, `tab_match`, or `target`/`template_id`."}).encode("utf-8")

        if tab_url:
            try:
                tab_url = validate_open_tab_url(tab_url)
            except ValueError as exc:
                return 400, "application/json", json.dumps({"ok": False, "error": "invalid_tab_url", "message": redact_secrets(str(exc))}).encode("utf-8")
            bound_host = (urllib.parse.urlparse(tab_url).hostname or "").strip().lower()
        else:
            bound_host = ""

        raw_actions = payload.get("actions")
        if isinstance(raw_actions, str):
            try:
                decoded = json.loads(raw_actions)
                raw_actions = decoded if isinstance(decoded, list) else [decoded]
            except ValueError as exc:
                return 400, "application/json", json.dumps({"ok": False, "error": "invalid_actions_json", "message": redact_secrets(str(exc))}).encode("utf-8")
        if not isinstance(raw_actions, list) or not raw_actions:
            return 400, "application/json", json.dumps({"ok": False, "error": "missing_actions", "message": "Provide non-empty `actions` list or `target`."}).encode("utf-8")

        parsed_actions = []
        try:
            for item in raw_actions:
                if isinstance(item, str):
                    parsed_actions.append(parse_cli_action_json(item))
                elif isinstance(item, dict) and str(item.get("action") or "").strip():
                    parsed_actions.append(dict(item))
                else:
                    raise ValueError("Each action must be an object with non-empty 'action'.")
        except ValueError as exc:
            return 400, "application/json", json.dumps({"ok": False, "error": "invalid_action", "message": redact_secrets(str(exc))}).encode("utf-8")

        if dry_run:
            return 200, "application/json", json.dumps(
                {
                    "ok": True,
                    "schema": "cotutorial.twinerd-tab-scenario/v1",
                    "status": "dry_run",
                    "bound_url": tab_url,
                    "bound_host": bound_host,
                    "action_count": len(parsed_actions),
                    "actions": [{"index": i + 1, "action": str(a.get("action") or "")} for i, a in enumerate(parsed_actions)],
                },
                ensure_ascii=False,
            ).encode("utf-8")

        if not yes:
            return 409, "application/json", json.dumps(
                {"ok": False, "error": "awaiting_human", "message": "Pass yes=true to execute scoped-tab actions."}
            ).encode("utf-8")

        try:
            session = bind_scoped_tab_session(
                tab_url=tab_url or None,
                tab_index=tab_index,
                tab_match=tab_match,
                browser=browser,
                vm=vm_name,
                novnc_url=novnc_url,
                cdp_port=cdp_port,
                transfer_session=transfer_session,
                connector=connector,
            )
            step = TutorialStep(
                id="tab-scenario-1",
                title=str(payload.get("title") or "Scoped Tab Scenario"),
                description=str(payload.get("description") or "Scoped CDP and KVM browser tab scenario."),
                actor="machine",
                kind="write",
                bang_commands=[encode_twinerd_action_command(a) for a in parsed_actions],
            )
            step_res = execute_twinerd_step(step, session=session)
        except TabScopeViolationError as exc:
            return 403, "application/json", json.dumps({"ok": False, "error": "tab_scope_violation", "message": redact_secrets(str(exc))}, ensure_ascii=False).encode("utf-8")
        except (ValueError, RuntimeError) as exc:
            return 502, "application/json", json.dumps({"ok": False, "error": "twinerd_exec_failed", "message": redact_secrets(str(exc))}, ensure_ascii=False).encode("utf-8")

        if step_res.get("error") == "tab_scope_violation":
            status = 403
        elif step_res.get("status") == "passed":
            status = 200
        else:
            status = 502
        return status, "application/json", json.dumps(
            _redact_obj(
                {
                    "ok": step_res.get("status") == "passed",
                    "schema": "cotutorial.twinerd-tab-scenario/v1",
                    **step_res,
                }
            ),
            ensure_ascii=False,
        ).encode("utf-8")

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

    if p == "/local/human-input":
        try:
            res = store_human_input(
                name=str(payload.get("name") or state.vault_name),
                origin=str(payload.get("origin") or state.vault_origin),
                field=str(payload.get("field") or state.vault_field),
                secret_value=str(payload.get("secret_value") or ""),
            )
        except ValueError as exc:
            return 400, "application/json", json.dumps({"ok": False, "error": "invalid_request", "message": str(exc)}).encode("utf-8")
        status = 200 if res.get("ok") else 502
        return status, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8")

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
    form_only: bool = False,
    form_title: str = "Human input required",
    vault_name: str = "human-input",
    vault_origin: str = "",
    vault_field: str = "token",
    form_kind: str = "otp",
) -> ThreadingHTTPServer:
    safe_host = assert_loopback_host(host)
    state = WorkspaceAppState(
        vm_name=vm_name,
        novnc_url=novnc_url,
        form_only=form_only,
        form_title=form_title,
        vault_name=vault_name,
        vault_origin=vault_origin,
        vault_field=vault_field,
        form_kind=form_kind,
    )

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
