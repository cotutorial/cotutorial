"""Hybrid Plesk Obsidian REST/CLI/Panel-UI automation helpers for CoTutorial.

Provides secret-redacted, dry-run-by-default helpers for:
- Idempotent subdomain creation/update (`api` REST v2 or `panel-ui` CDP) + DNS A sync
- Exact-SAN Let's Encrypt issuance (`cli-rest` `sslit` or `panel-ui`) with `PLS-TLS-003` DNS guard
- Plesk Panel `Apache & nginx Settings` additional nginx directives via Chrome CDP + readback
- Release ZIP staging, SHA-256 + verifier execution, and atomic docroot activation with rollback info

Credentials are read exclusively from the process environment (e.g. via `lockerless exec`)
and are never accepted as CLI arguments or emitted in outputs.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import http.cookiejar
import json
import os
import re
import shlex
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from cotutorial.portal_sync import _ws_read_frame
from cotutorial.ws import send_masked

_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_SUB_LABEL_RE = re.compile(r"^(?=.{1,63}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
_RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_SECRET_KEY_PARTS = ("password", "passwd", "secret", "token", "api_key", "apikey", "session_id", "plesksessid")
_SECRET_VALUE_PATTERNS = (
    re.compile(r"(PLESKSESSID=)[^\s;&\"']+"),
    re.compile(r"(forgery_protection_token[\"'\s:=]+)[^\s\"',;<>]+", re.IGNORECASE),
    re.compile(r"(X-API-Key:\s*)[^\s\"']+", re.IGNORECASE),
)


class PleskPanelError(RuntimeError):
    """Structured error carrying an optional diagnostic code (e.g. PLS-TLS-003)."""

    def __init__(self, message: str, *, code: str = "PLS-PANEL-ERR") -> None:
        super().__init__(message)
        self.code = code


def validate_domain(name: str) -> str:
    """Validate and normalize a lowercase DNS domain name (no wildcards or shell chars)."""
    norm = str(name or "").strip().rstrip(".").lower()
    if not norm or "*" in norm or not _DOMAIN_RE.match(norm):
        raise PleskPanelError(f"Invalid domain name: {name!r}", code="PLS-INPUT-DOMAIN")
    return norm


def validate_subdomain_label(label: str, parent_domain: str) -> Tuple[str, str]:
    """Validate *label* (either relative label like 'app' or full FQDN) against *parent_domain*."""
    parent = validate_domain(parent_domain)
    raw = str(label or "").strip().rstrip(".").lower()
    if not raw or "*" in raw:
        raise PleskPanelError(f"Invalid subdomain: {label!r}", code="PLS-INPUT-SUBDOMAIN")
    suffix = "." + parent
    if raw.endswith(suffix):
        rel = raw[: -len(suffix)]
        fqdn = raw
    else:
        rel = raw
        fqdn = f"{rel}.{parent}"
    if not _SUB_LABEL_RE.match(rel) or not _DOMAIN_RE.match(fqdn):
        raise PleskPanelError(f"Invalid subdomain {label!r} for parent {parent!r}", code="PLS-INPUT-SUBDOMAIN")
    return rel, fqdn


def validate_relative_docroot(path: str) -> str:
    """Validate a relative Plesk docroot path (no leading '/', no '..', no control/shell chars)."""
    raw = str(path or "").strip()
    if not raw or raw.startswith("/") or "\x00" in raw or "\\" in raw:
        raise PleskPanelError(f"Invalid relative docroot: {path!r}", code="PLS-INPUT-DOCROOT")
    if any(ch in raw for ch in (";", "&", "|", "`", "$", "'", '"', "<", ">", "\n", "\r")):
        raise PleskPanelError(f"Unsafe characters in docroot: {path!r}", code="PLS-INPUT-DOCROOT")
    parts = [p for p in raw.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise PleskPanelError(f"Path traversal not allowed in docroot: {path!r}", code="PLS-INPUT-DOCROOT")
    return "/".join(parts)


def validate_release_id(release_id: str) -> str:
    raw = str(release_id or "").strip()
    if not _RELEASE_ID_RE.match(raw):
        raise PleskPanelError(f"Invalid release_id: {release_id!r}", code="PLS-INPUT-RELEASE")
    return raw


def validate_https_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise PleskPanelError(f"Release zip_url must use https://: {url!r}", code="PLS-INPUT-URL")
    return raw


def validate_sha256(digest: str) -> str:
    norm = str(digest or "").strip().lower()
    if not _SHA256_RE.match(norm):
        raise PleskPanelError(f"Invalid SHA-256 digest: {digest!r}", code="PLS-INPUT-SHA256")
    return norm


def redact_plesk_output(value: Any, *, extra_secrets: Sequence[str] = ()) -> Any:
    """Recursively redact sensitive fields, session URLs, forgery tokens, and explicit secrets."""
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).strip().lower()
            if any(part in kl for part in _SECRET_KEY_PARTS):
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = redact_plesk_output(v, extra_secrets=extra_secrets)
        return out
    if isinstance(value, list):
        return [redact_plesk_output(item, extra_secrets=extra_secrets) for item in value]
    if isinstance(value, str):
        text = value
        for secret in extra_secrets:
            if secret:
                text = text.replace(secret, "[REDACTED]")
        for pat in _SECRET_VALUE_PATTERNS:
            text = pat.sub(r"\1[REDACTED]", text)
        return text
    return value


def _sha256_text(text: str) -> str:
    normalized = (text or "").replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _normalize_nginx_directives(text: str) -> str:
    """Canonicalize whitespace so Plesk's space-to-tab & trailing-newline normalization matches."""
    lines = [(line.lstrip(" \t").rstrip(" \t")) for line in (text or "").replace("\r\n", "\n").splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _extract_json_after_key(html: str, key: str) -> Optional[Dict[str, Any]]:
    """Decode a JSON object immediately following `"<key>":` in HTML/JS props."""
    decoder = json.JSONDecoder()
    marker = f'"{key}":'
    start = 0
    while True:
        idx = html.find(marker, start)
        if idx < 0:
            return None
        pos = idx + len(marker)
        while pos < len(html) and html[pos].isspace():
            pos += 1
        if pos < len(html) and html[pos] == "{":
            try:
                obj, _ = decoder.raw_decode(html, pos)
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                pass
        start = idx + len(marker)


def _parse_web_server_settings_html(html: str) -> Dict[str, Any]:
    """Extract sanitized nginx + additionalNginx settings JSON from Plesk SPA HTML."""
    out: Dict[str, Any] = {
        "nginxProxyMode": None,
        "nginxServeStatic": None,
        "additionalNginxSettings": "",
        "additionalNginxSettingsSha256": _sha256_text(""),
        "additionalNginxSettingsNormalizedSha256": _sha256_text(""),
        "additionalNginxSettingsBytes": 0,
    }
    nginx_obj = _extract_json_after_key(html, "nginx")
    if isinstance(nginx_obj, dict):
        out["nginxProxyMode"] = nginx_obj.get("nginxProxyMode")
        out["nginxServeStatic"] = nginx_obj.get("nginxServeStatic")
        out["nginxTransparentMode"] = nginx_obj.get("nginxTransparentMode")
        out["nginxClientMaxBodySize"] = nginx_obj.get("nginxClientMaxBodySize")
    add_obj = _extract_json_after_key(html, "additionalNginx")
    if isinstance(add_obj, dict) and "additionalNginxSettings" in add_obj:
        directives = str(add_obj.get("additionalNginxSettings") or "")
        out["additionalNginxSettings"] = directives
        out["additionalNginxSettingsSha256"] = _sha256_text(directives)
        out["additionalNginxSettingsNormalizedSha256"] = _sha256_text(_normalize_nginx_directives(directives))
        out["additionalNginxSettingsBytes"] = len(directives.encode("utf-8"))
    else:
        m_add = re.search(r'"additionalNginxSettings":"((?:\\.|[^"\\])*)"', html)
        if m_add:
            try:
                directives = json.loads('"' + m_add.group(1) + '"')
                out["additionalNginxSettings"] = directives
                out["additionalNginxSettingsSha256"] = _sha256_text(directives)
                out["additionalNginxSettingsNormalizedSha256"] = _sha256_text(_normalize_nginx_directives(directives))
                out["additionalNginxSettingsBytes"] = len(directives.encode("utf-8"))
            except ValueError:
                pass
    return out


class PleskClient:
    """Thin Plesk Obsidian REST API v2 + CLI + Panel session client."""

    def __init__(
        self,
        host: str,
        *,
        port: int = 8443,
        api_key_env: str = "PLESK_KEY",
        api_key: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.host = validate_domain(host)
        self.port = int(port)
        self.base_url = f"https://{self.host}:{self.port}"
        self.api_base = f"{self.base_url}/api/v2"
        self.timeout = float(timeout)
        key = api_key if api_key is not None else os.environ.get(api_key_env, "")
        if not key.strip():
            raise PleskPanelError(
                f"Missing Plesk API key in environment variable {api_key_env!r} (use lockerless exec).",
                code="PLS-AUTH-MISSING",
            )
        self._api_key = key.strip()

    def request_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Tuple[int, Any]:
        url = self.api_base + (path if path.startswith("/") else "/" + path)
        headers = {"X-API-Key": self._api_key, "Accept": "application/json"}
        body: Optional[bytes] = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
        effective_timeout = self.timeout if timeout is None else float(timeout)
        try:
            with urllib.request.urlopen(req, timeout=effective_timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = {"raw": raw[:1500]}
            raise PleskPanelError(
                f"Plesk API {method} {path} failed with HTTP {exc.code}: {redact_plesk_output(parsed, extra_secrets=[self._api_key])}",
                code=f"PLS-HTTP-{exc.code}",
            ) from exc

    def call_cli(self, command: str, params: Sequence[str]) -> Dict[str, Any]:
        _, res = self.request_json("POST", f"/cli/{command}/call", {"params": list(params)})
        return res if isinstance(res, dict) else {"result": res}

    def create_panel_session(self, *, login: str = "admin", skip_mfa: bool = True) -> str:
        _, res = self.request_json("POST", "/server/session", {"login": login, "skip_mfa": bool(skip_mfa)})
        sid = str((res or {}).get("id") or "").strip()
        if not sid:
            raise PleskPanelError("Plesk /server/session did not return a session id.", code="PLS-SESSION-ERR")
        return sid

    def open_panel_opener(self, session_id: Optional[str] = None) -> urllib.request.OpenerDirector:
        sid = session_id or self.create_panel_session()
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        init_url = f"{self.base_url}/enterprise/rsession_init.php?PLESKSESSID={urllib.parse.quote(sid, safe='')}"
        with opener.open(init_url, timeout=self.timeout) as resp:
            resp.read()
        return opener

    def read_web_server_settings(self, domain_id: int) -> Dict[str, Any]:
        opener = self.open_panel_opener()
        with opener.open(f"{self.base_url}/smb/web/web-server-settings/id/{int(domain_id)}", timeout=self.timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        return _parse_web_server_settings_html(html)

    def get_domain(self, name: str) -> Optional[Dict[str, Any]]:
        norm = validate_domain(name)
        _, res = self.request_json("GET", f"/domains?name={urllib.parse.quote(norm, safe='')}")
        if isinstance(res, list):
            for item in res:
                if isinstance(item, dict) and str(item.get("name", "")).lower() == norm:
                    return item
        return None

    def get_mail_safe(self, domain_id: int) -> Dict[str, Any]:
        """Read domain mail settings, degrading gracefully on Plesk 18.0.83 subdomain HTTP 500."""
        try:
            _, res = self.request_json("GET", f"/domains/{int(domain_id)}/mail")
            return {"available": True, "domain_id": int(domain_id), "mail": res}
        except PleskPanelError as exc:
            if exc.code == "PLS-HTTP-500":
                return {
                    "available": False,
                    "domain_id": int(domain_id),
                    "reason": "plesk_subdomain_mail_endpoint_500",
                }
            raise

    def _cf_session_headers(self) -> Tuple[urllib.request.OpenerDirector, Dict[str, str]]:
        opener = self.open_panel_opener()
        with opener.open(f"{self.base_url}/modules/cloudflaredns/index.php/", timeout=self.timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        m = re.search(r'name="forgery_protection_token"[^>]*content="([^"]+)"', html)
        headers: Dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        if m:
            headers["X-Forgery-Protection-Token"] = m.group(1)
            headers["X-Requested-With"] = "XMLHttpRequest"
        return opener, headers

    def list_cloudflaredns_domains(self) -> List[Dict[str, Any]]:
        """Read Plesk Cloudflare DNS module domain rows (module state is never public DNS proof)."""
        opener, _ = self._cf_session_headers()
        with opener.open(f"{self.base_url}/modules/cloudflaredns/index.php/api/domain", timeout=self.timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        rows = raw if isinstance(raw, list) else raw.get("data", raw.get("domains", []))
        return [
            {
                k: row.get(k)
                for k in (
                    "uuid",
                    "name",
                    "isImported",
                    "isSyncEnabled",
                    "nameServers",
                    "lastOperationName",
                    "lastOperationStatus",
                    "CFStatus",
                )
                if isinstance(row, dict) and k in row
            }
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict)
        ]

    def export_cloudflaredns_domain(self, domain: str) -> Dict[str, Any]:
        """Export a Plesk zone via the Cloudflare DNS module and return redacted module status."""
        norm = validate_domain(domain)
        opener, headers = self._cf_session_headers()
        req = urllib.request.Request(
            f"{self.base_url}/modules/cloudflaredns/index.php/api/domain/export",
            data=json.dumps({"domainNameList": [norm]}).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with opener.open(req, timeout=max(self.timeout, 45.0)) as resp:
            resp.read()
        rows = self.list_cloudflaredns_domains()
        match = next((r for r in rows if str(r.get("name") or "").lower() == norm), None)
        return redact_plesk_output(
            {
                "ok": match is not None,
                "domain": norm,
                "module_state": match,
                "note": "Module state is not authoritative DNS proof; verify both assigned NS with aa flag over TCP.",
            }
        )


class PleskPanelCdpSession:
    """Scoped Chrome CDP automation for Plesk Panel UI flows."""

    def __init__(self, *, cdp_port: int = 9223, timeout: float = 35.0) -> None:
        self.cdp_port = int(cdp_port)
        self.timeout = float(timeout)

    def _cdp_http(self, method: str, path: str) -> Any:
        url = f"http://127.0.0.1:{self.cdp_port}{path}"
        req = urllib.request.Request(url, method=method.upper())
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw

    def _run_ws(self, ws_url: str, callback: Callable[[Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]]], Any]) -> Any:
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = int(parsed.port or self.cdp_port)
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        with socket.create_connection((host, port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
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
                raise PleskPanelError(f"CDP WebSocket handshake failed: {banner[:120]!r}", code="PLS-CDP-HANDSHAKE")

            next_id = [1]

            def rpc(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
                msg_id = next_id[0]
                next_id[0] += 1
                send_masked(sock, json.dumps({"id": msg_id, "method": method, "params": params or {}}))
                deadline = time.monotonic() + self.timeout
                while time.monotonic() < deadline:
                    raw = _ws_read_frame(sock)
                    msg = json.loads(raw)
                    if msg.get("id") == msg_id:
                        if "error" in msg:
                            raise PleskPanelError(f"CDP {method} error: {msg['error']}", code="PLS-CDP-RPC")
                        return msg.get("result") or {}
                raise PleskPanelError(f"CDP timeout waiting for {method}", code="PLS-CDP-TIMEOUT")

            rpc("Page.enable", {})
            rpc("Runtime.enable", {})
            return callback(rpc)

    def _with_authenticated_tab(
        self,
        client: PleskClient,
        fn: Callable[[Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]], str], Any],
    ) -> Any:
        sid = client.create_panel_session()
        tab = self._cdp_http("PUT", "/json/new?about:blank")
        target_id = tab["id"]
        ws_url = tab["webSocketDebuggerUrl"]
        try:
            def _runner(rpc: Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]]) -> Any:
                def eval_js(expr: str) -> Any:
                    res = rpc("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                    exc = res.get("exceptionDetails")
                    if exc:
                        raise PleskPanelError(f"CDP JS exception: {exc}", code="PLS-CDP-JS")
                    return (res.get("result") or {}).get("value")

                init_url = f"{client.base_url}/enterprise/rsession_init.php?PLESKSESSID={urllib.parse.quote(sid, safe='')}"
                rpc("Page.navigate", {"url": init_url})
                deadline = time.monotonic() + 25.0
                while time.monotonic() < deadline:
                    state = eval_js("({href: location.href, ready: document.readyState})")
                    if isinstance(state, dict) and "rsession_init" not in str(state.get("href", "")) and state.get("ready") == "complete":
                        break
                    time.sleep(0.4)
                return fn(rpc, client.base_url)

            return self._run_ws(ws_url, _runner)
        finally:
            try:
                self._cdp_http("GET", f"/json/close/{target_id}")
            except Exception:
                pass

    def apply_nginx_directives(self, client: PleskClient, domain_id: int, directives_text: str) -> Dict[str, Any]:
        """Set Additional nginx directives in Plesk Panel UI and confirm normalized readback SHA-256."""
        expected_raw_sha = _sha256_text(directives_text)
        expected_norm_sha = _sha256_text(_normalize_nginx_directives(directives_text))

        def _action(rpc: Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]], base_url: str) -> Dict[str, Any]:
            def eval_js(expr: str) -> Any:
                res = rpc("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                exc = res.get("exceptionDetails")
                if exc:
                    raise PleskPanelError(f"CDP JS exception: {exc}", code="PLS-CDP-JS")
                return (res.get("result") or {}).get("value")

            settings_url = f"{base_url}/smb/web/web-server-settings/id/{int(domain_id)}"
            rpc("Page.navigate", {"url": settings_url})
            deadline = time.monotonic() + 25.0
            found = False
            while time.monotonic() < deadline:
                chk = eval_js("""(() => {
                    const ta = document.querySelector('textarea[name="additionalNginx[additionalNginxSettings]"], textarea[name*="additionalNginxSettings"], textarea[id*="additionalNginxSettings"]');
                    return {ready: document.readyState, found: !!ta, href: location.href};
                })()""")
                if isinstance(chk, dict) and chk.get("found"):
                    found = True
                    break
                time.sleep(0.5)
            if not found:
                raise PleskPanelError(
                    "Could not find additionalNginxSettings textarea on Plesk web-server-settings page.",
                    code="PLS-CDP-SELECTOR",
                )

            payload_json = json.dumps(directives_text)
            set_res = eval_js(f"""(() => {{
                const ta = document.querySelector('textarea[name="additionalNginx[additionalNginxSettings]"], textarea[name*="additionalNginxSettings"], textarea[id*="additionalNginxSettings"]');
                if (!ta) return {{ok: false, reason: 'missing_textarea'}};
                const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                setter.call(ta, {payload_json});
                ta.dispatchEvent(new Event('input', {{bubbles: true}}));
                ta.dispatchEvent(new Event('change', {{bubbles: true}}));
                const form = ta.closest('form');
                const btn = (form && (form.querySelector('button[type="submit"], input[type="submit"], button[name="send"], button[data-action="ok"], button.pul-button--primary')))
                    || Array.from(document.querySelectorAll('button')).find(b => /^(ok|zapisz|apply|save|zastosuj)$/i.test((b.textContent || '').trim()));
                if (!btn) return {{ok: false, reason: 'missing_submit_button'}};
                btn.click();
                return {{ok: true, clicked: (btn.textContent || btn.value || '').trim()}};
            }})()""")
            if not isinstance(set_res, dict) or not set_res.get("ok"):
                raise PleskPanelError(f"Failed to submit Plesk nginx directives form: {set_res}", code="PLS-CDP-SUBMIT")

            # Wait for save feedback or navigation settle
            time.sleep(2.5)
            save_deadline = time.monotonic() + 25.0
            errors_seen: List[str] = []
            while time.monotonic() < save_deadline:
                status_info = eval_js("""(() => {
                    const errs = Array.from(document.querySelectorAll('.msg-error, .pul-alert--danger, .field-errors, .error-msg, [role="alert"]'))
                        .map(el => (el.textContent || '').trim()).filter(Boolean);
                    const okMsg = Array.from(document.querySelectorAll('.msg-info, .pul-alert--success, .pul-toast'))
                        .map(el => (el.textContent || '').trim()).filter(Boolean);
                    const busy = !!document.querySelector('.pul-spinner, .loading, [aria-busy="true"]');
                    return {errs, okMsg, busy, href: location.href};
                })()""")
                if isinstance(status_info, dict):
                    if status_info.get("errs"):
                        errors_seen = [str(e) for e in status_info["errs"]]
                        break
                    if not status_info.get("busy") and (status_info.get("okMsg") or "/web-server-settings" not in str(status_info.get("href", ""))):
                        break
                time.sleep(0.6)
            if errors_seen:
                raise PleskPanelError(f"Plesk Panel reported error saving nginx directives: {errors_seen}", code="PLS-NGINX-INVALID")
            return {"submitted": True, "button": set_res.get("clicked")}

        cdp_meta = self._with_authenticated_tab(client, _action)
        readback = client.read_web_server_settings(domain_id)
        actual_norm_sha = readback.get("additionalNginxSettingsNormalizedSha256")
        if actual_norm_sha != expected_norm_sha:
            raise PleskPanelError(
                f"Nginx directives readback SHA-256 mismatch: expected normalized {expected_norm_sha}, got {actual_norm_sha} (raw {readback.get('additionalNginxSettingsSha256')})",
                code="PLS-NGINX-VERIFY",
            )
        return {
            "ok": True,
            "mode": "panel-ui-cdp",
            "domain_id": domain_id,
            "cdp": cdp_meta,
            "readback": {
                "nginxProxyMode": readback.get("nginxProxyMode"),
                "nginxServeStatic": readback.get("nginxServeStatic"),
                "additionalNginxSettingsSha256": readback.get("additionalNginxSettingsSha256"),
                "additionalNginxSettingsNormalizedSha256": actual_norm_sha,
                "expectedRawSha256": expected_raw_sha,
                "expectedNormalizedSha256": expected_norm_sha,
                "additionalNginxSettingsBytes": readback.get("additionalNginxSettingsBytes"),
            },
        }

    def add_subdomain_ui(self, client: PleskClient, subdomain_label: str, parent_domain: str, docroot: str) -> Dict[str, Any]:
        """Create a subdomain via the Plesk Panel `/smb/web/add-subdomain` form."""
        rel, fqdn = validate_subdomain_label(subdomain_label, parent_domain)
        rel_root = validate_relative_docroot(docroot)

        def _action(rpc: Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]], base_url: str) -> Dict[str, Any]:
            def eval_js(expr: str) -> Any:
                res = rpc("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                if res.get("exceptionDetails"):
                    raise PleskPanelError(f"CDP JS exception: {res['exceptionDetails']}", code="PLS-CDP-JS")
                return (res.get("result") or {}).get("value")

            rpc("Page.navigate", {"url": f"{base_url}/smb/web/add-subdomain"})
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                ready = eval_js("!!document.querySelector('input[name=\"domainName[name]\"]')")
                if ready:
                    break
                time.sleep(0.5)
            else:
                raise PleskPanelError("Could not load /smb/web/add-subdomain form", code="PLS-CDP-SELECTOR")

            res = eval_js(f"""(() => {{
                const setVal = (sel, val) => {{
                    const el = document.querySelector(sel);
                    if (!el) return false;
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input', {{bubbles: true}}));
                    el.dispatchEvent(new Event('change', {{bubbles: true}}));
                    return true;
                }};
                if (!setVal('input[name="domainName[name]"]', {json.dumps(rel)})) return {{ok: false, reason: 'missing_name'}};
                setVal('input[name="hostingSettings[root]"]', {json.dumps(rel_root)});
                const sel = document.querySelector('select[name*="parent"], select[name*="domain"]');
                if (sel) {{
                    const opt = Array.from(sel.options).find(o => o.text.trim().toLowerCase() === {json.dumps(parent_domain.lower())});
                    if (opt) {{ sel.value = opt.value; sel.dispatchEvent(new Event('change', {{bubbles: true}})); }}
                }}
                const btn = document.querySelector('button[type="submit"], input[type="submit"], button.pul-button--primary');
                if (!btn) return {{ok: false, reason: 'missing_submit'}};
                btn.click();
                return {{ok: true}};
            }})()""")
            if not isinstance(res, dict) or not res.get("ok"):
                raise PleskPanelError(f"Failed to submit add-subdomain UI: {res}", code="PLS-CDP-SUBMIT")
            time.sleep(3.0)
            return {"submitted": True, "fqdn": fqdn}

        return self._with_authenticated_tab(client, _action)

    def issue_letsencrypt_ui(self, client: PleskClient, domain_id: int, domain: str, *, include_www: bool = False) -> Dict[str, Any]:
        """Request Let's Encrypt via SSL It! panel UI while explicitly deselecting wildcard/mail."""
        norm = validate_domain(domain)

        def _action(rpc: Callable[[str, Optional[Dict[str, Any]]], Dict[str, Any]], base_url: str) -> Dict[str, Any]:
            def eval_js(expr: str) -> Any:
                res = rpc("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                if res.get("exceptionDetails"):
                    raise PleskPanelError(f"CDP JS exception: {res['exceptionDetails']}", code="PLS-CDP-JS")
                return (res.get("result") or {}).get("value")

            rpc("Page.navigate", {"url": f"{base_url}/modules/sslit/index.php/index/certificate/id/{int(domain_id)}"})
            time.sleep(2.5)
            res = eval_js(f"""(() => {{
                const setCheck = (sel, checked) => {{
                    const el = document.querySelector(sel);
                    if (el && el.type === 'checkbox' && el.checked !== checked) el.click();
                }};
                setCheck('input[name="validateDomain"]', true);
                setCheck('input[name="validateWww"]', {json.dumps(bool(include_www))});
                setCheck('input[name="validateWildcard"]', false);
                setCheck('input[name="validateMail"]', false);
                setCheck('input[name="validateWebMail"]', false);
                const btn = Array.from(document.querySelectorAll('button')).find(b => /get it free|install|issue|odnów|uzyskaj/i.test(b.textContent || ''));
                if (!btn) return {{ok: false, reason: 'missing_sslit_submit'}};
                btn.click();
                return {{ok: true, button: (btn.textContent || '').trim()}};
            }})()""")
            if not isinstance(res, dict) or not res.get("ok"):
                raise PleskPanelError(f"SSL It! UI trigger unavailable: {res}", code="PLS-SSLIT-UI")
            time.sleep(4.0)
            return {"submitted": True, "domain": norm, "ui": res}

        return self._with_authenticated_tab(client, _action)


def query_dns_a(host: str, *, nameserver: Optional[str] = None) -> List[str]:
    """Query DNS A records using `dig` if available, falling back to `socket.getaddrinfo`."""
    norm = validate_domain(host)
    try:
        cmd = ["dig", "+short"]
        if nameserver:
            cmd.append(f"@{nameserver}")
        cmd.extend([norm, "A"])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
        if proc.returncode == 0:
            ips = [line.strip() for line in proc.stdout.splitlines() if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", line.strip())]
            if ips or nameserver:
                return sorted(set(ips))
    except FileNotFoundError:
        pass
    if nameserver:
        return []
    try:
        infos = socket.getaddrinfo(norm, None, socket.AF_INET)
        return sorted({info[4][0] for info in infos})
    except OSError:
        return []


def query_delegated_ns(domain: str) -> List[str]:
    norm = validate_domain(domain)
    try:
        proc = subprocess.run(["dig", "+short", "NS", norm], capture_output=True, text=True, timeout=10, check=False)
        if proc.returncode == 0:
            return sorted({line.strip().rstrip(".").lower() for line in proc.stdout.splitlines() if line.strip()})
    except FileNotFoundError:
        pass
    return []


def _parse_dig_ds_output(text: str) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith(";") or not line.strip():
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[2] == "IN" and parts[3] == "DS":
            ttl = int(parts[1]) if parts[1].isdigit() else 0
            records.append({"ttl": ttl, "rdata": " ".join(parts[4:])})
    return records


def query_dns_ds(
    domain: str,
    *,
    nameservers: Sequence[str] = ("a-dns.pl", "f-dns.pl"),
) -> Dict[str, Any]:
    """Query parent DS records over TCP (+norec) before any NS delegation change (PLS-DNS-005)."""
    norm = validate_domain(domain)
    servers: Dict[str, Dict[str, Any]] = {}
    max_ttl = 0
    has_ds = False
    for ns in nameservers:
        proc = subprocess.run(
            ["dig", "+tcp", "+norec", "DS", norm, f"@{ns}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        ds_rows = _parse_dig_ds_output(proc.stdout) if proc.returncode == 0 else []
        aa = bool(re.search(r";;\s*flags:.*\baa\b", proc.stdout or ""))
        if ds_rows:
            has_ds = True
            max_ttl = max(max_ttl, *(r["ttl"] for r in ds_rows))
        servers[str(ns)] = {
            "ok": proc.returncode == 0,
            "aa": aa,
            "ds_count": len(ds_rows),
            "ds": ds_rows,
        }
    return {
        "domain": norm,
        "has_ds": has_ds,
        "max_ttl": max_ttl,
        "safe_to_delegate": all(v["ok"] and v["aa"] and v["ds_count"] == 0 for v in servers.values()),
        "servers": servers,
    }


def query_authoritative_tcp(
    host: str,
    record_type: str,
    nameserver: str,
) -> Dict[str, Any]:
    """Query an authoritative nameserver over TCP (+norec) and check the aa flag (PLS-DNS-006)."""
    norm = validate_domain(host)
    rtype = str(record_type or "A").strip().upper()
    if rtype not in ("A", "AAAA", "CNAME", "NS", "MX", "TXT", "SOA"):
        raise PleskPanelError(f"Unsupported DNS record type: {record_type!r}", code="PLS-INPUT-DNS-TYPE")
    proc = subprocess.run(
        ["dig", "+tcp", "+norec", f"@{nameserver}", norm, rtype],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    text = proc.stdout or ""
    aa = bool(re.search(r";;\s*flags:.*\baa\b", text))
    answers: List[str] = []
    in_answer = False
    for line in text.splitlines():
        if ";; ANSWER SECTION:" in line:
            in_answer = True
            continue
        if in_answer:
            if not line.strip() or line.startswith(";"):
                in_answer = False
                continue
            parts = line.split(None, 4)
            if len(parts) == 5 and parts[3].upper() == rtype:
                answers.append(parts[4].strip())
    return {
        "host": norm,
        "record_type": rtype,
        "nameserver": str(nameserver),
        "ok": proc.returncode == 0,
        "aa": aa,
        "answers": sorted(answers),
    }


def _reusable_tls_dns_preflight(domain: str, origin_ip: Optional[str]) -> Optional[Dict[str, Any]]:
    """Reuse urirun-connector-plesk's DoH+system preflight contract when installed."""
    try:
        from urirun_connector_plesk.dns_providers import tls_dns_preflight
    except ImportError:
        return None
    try:
        return tls_dns_preflight(domain, origin_ip or "")
    except Exception:
        return None


def probe_tls(domain: str, *, port: int = 443, timeout: float = 10.0) -> Dict[str, Any]:
    """Inspect live TLS certificate subject, issuer, expiry, and SANs."""
    norm = validate_domain(domain)
    ctx = ssl.create_default_context()
    with socket.create_connection((norm, port), timeout=timeout) as raw_sock:
        with ctx.wrap_socket(raw_sock, server_hostname=norm) as tls_sock:
            cert = tls_sock.getpeercert() or {}
    subject = {k: v for rdn in cert.get("subject", ()) for k, v in rdn}
    issuer = {k: v for rdn in cert.get("issuer", ()) for k, v in rdn}
    sans = [val for kind, val in cert.get("subjectAltName", ()) if kind == "DNS"]
    not_after = str(cert.get("notAfter") or "")
    days_remaining: Optional[int] = None
    if not_after:
        try:
            exp = dt.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=dt.timezone.utc)
            days_remaining = int((exp - dt.datetime.now(dt.timezone.utc)).total_seconds() // 86400)
        except ValueError:
            pass
    return {
        "host": norm,
        "port": port,
        "subject_cn": subject.get("commonName"),
        "issuer_cn": issuer.get("commonName"),
        "issuer_org": issuer.get("organizationName"),
        "not_after": not_after,
        "days_remaining": days_remaining,
        "sans": sans,
        "covers_host": norm in [s.lower() for s in sans],
    }


def _validate_probe_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https" and parsed.netloc:
        return raw
    if scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        return raw
    raise PleskPanelError(f"Probe URL must use https:// (or loopback http://): {url!r}", code="PLS-INPUT-URL")


def probe_http_compression(
    url: str,
    *,
    require_encoding: bool = False,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Probe public HTTP response headers and verify Content-Encoding under Accept-Encoding."""
    target = _validate_probe_url(url)

    def _fetch(method: str, extra_headers: Optional[Dict[str, str]] = None):
        headers = {"Accept-Encoding": "gzip, br", "User-Agent": "cotutorial-plesk-probe/1.0"}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(target, method=method, headers=headers)
        return urllib.request.urlopen(req, timeout=timeout)

    try:
        resp = _fetch("HEAD")
    except urllib.error.HTTPError as exc:
        if exc.code == 405:
            resp = _fetch("GET", {"Range": "bytes=0-0"})
        else:
            raise PleskPanelError(f"HTTP probe failed for {target}: HTTP {exc.code}", code="PLS-HTTP-PROBE") from exc
    except urllib.error.URLError as exc:
        raise PleskPanelError(f"HTTP probe failed for {target}: {exc.reason}", code="PLS-HTTP-PROBE") from exc

    with resp:
        raw_headers = {str(k).lower(): str(v).strip() for k, v in resp.headers.items()}
        status = int(getattr(resp, "status", 200) or 200)

    content_encoding = raw_headers.get("content-encoding", "")
    compressed = bool(content_encoding)
    warning = None if compressed else "Response was served uncompressed despite Accept-Encoding: gzip, br"
    if require_encoding and not compressed:
        raise PleskPanelError(
            f"Expected compressed response for {target}, got no Content-Encoding",
            code="PLS-HTTP-UNCOMPRESSED",
        )
    content_len_raw = raw_headers.get("content-length", "")
    content_length = int(content_len_raw) if content_len_raw.isdigit() else None
    return redact_plesk_output(
        {
            "ok": True,
            "url": target,
            "status": status,
            "content_type": raw_headers.get("content-type", ""),
            "content_length": content_length,
            "content_encoding": content_encoding,
            "compressed": compressed,
            "vary": raw_headers.get("vary", ""),
            "coop": raw_headers.get("cross-origin-opener-policy", ""),
            "coep": raw_headers.get("cross-origin-embedder-policy", ""),
            "corp": raw_headers.get("cross-origin-resource-policy", ""),
            "cache_control": raw_headers.get("cache-control", ""),
            "warning": warning,
        }
    )


def ensure_subdomain(
    client: PleskClient,
    *,
    subdomain: str,
    parent_domain: str,
    docroot: str,
    origin_ip: Optional[str] = None,
    ensure_dns: bool = True,
    mode: str = "api",
    cdp_port: int = 9223,
    apply: bool = False,
) -> Dict[str, Any]:
    """Plan (default) or idempotently ensure a subdomain + optional Plesk DNS A record."""
    if mode not in ("api", "panel-ui"):
        raise PleskPanelError(f"Unsupported subdomain mode: {mode!r}", code="PLS-INPUT-MODE")
    parent = validate_domain(parent_domain)
    rel, fqdn = validate_subdomain_label(subdomain, parent)
    rel_docroot = validate_relative_docroot(docroot)

    parent_obj = client.get_domain(parent)
    if not parent_obj:
        raise PleskPanelError(f"Parent domain {parent!r} not found in Plesk.", code="PLS-DOMAIN-MISSING")
    parent_id = int(parent_obj["id"])
    existing = client.get_domain(fqdn)

    _, dns_records = client.request_json("GET", f"/dns/records?domain={urllib.parse.quote(parent, safe='')}")
    fqdn_dot = fqdn + "."
    matching_a = [
        rec for rec in (dns_records if isinstance(dns_records, list) else [])
        if str(rec.get("type", "")).upper() == "A" and str(rec.get("host", "")).lower() in (fqdn, fqdn_dot)
    ]
    delegated_ns = query_delegated_ns(parent)

    plan = {
        "ok": True,
        "applied": False,
        "mode": mode,
        "parent_domain": parent,
        "parent_domain_id": parent_id,
        "subdomain": fqdn,
        "relative_label": rel,
        "desired_docroot": rel_docroot,
        "existing_domain": existing,
        "existing_dns_a_records": matching_a,
        "delegated_ns": delegated_ns,
        "origin_ip": origin_ip,
    }
    if not apply:
        return redact_plesk_output(plan)

    if mode == "api":
        if existing is None:
            _, created = client.request_json(
                "POST",
                "/domains",
                {
                    "name": fqdn,
                    "description": f"Subdomain {fqdn}",
                    "hosting_type": "virtual",
                    "parent_domain": {"id": parent_id},
                    "hosting_settings": {"www_root": rel_docroot},
                },
            )
            plan["action"] = "created"
            plan["domain"] = created
        else:
            dom_id = int(existing["id"])
            expected_abs = f"/var/www/vhosts/{parent}/{rel_docroot}"
            if str(existing.get("www_root", "")) not in (rel_docroot, expected_abs):
                _, updated = client.request_json(
                    "PUT",
                    f"/domains/{dom_id}",
                    {"hosting_type": "virtual", "hosting_settings": {"www_root": rel_docroot}},
                )
                plan["action"] = "updated_docroot"
                plan["domain"] = updated
            else:
                plan["action"] = "unchanged"
                plan["domain"] = existing
    else:
        if existing is None:
            ui_res = PleskPanelCdpSession(cdp_port=cdp_port).add_subdomain_ui(client, rel, parent, rel_docroot)
            plan["ui"] = ui_res
            plan["action"] = "created_ui"
        else:
            plan["action"] = "unchanged"
        plan["domain"] = client.get_domain(fqdn)

    if ensure_dns and origin_ip:
        ip = origin_ip.strip()
        if not re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", ip):
            raise PleskPanelError(f"Invalid IPv4 origin_ip: {origin_ip!r}", code="PLS-INPUT-IP")
        if not matching_a:
            _, rec = client.request_json(
                "POST",
                f"/dns/records?domain={urllib.parse.quote(parent, safe='')}",
                {"type": "A", "host": rel, "value": ip, "ttl": 300},
            )
            plan["dns_action"] = "created"
            plan["dns_record"] = rec
        elif len(matching_a) == 1 and matching_a[0].get("value") != ip:
            rec_id = int(matching_a[0]["id"])
            _, rec = client.request_json(
                "PUT",
                f"/dns/records/{rec_id}",
                {"type": "A", "host": rel, "value": ip, "ttl": 300},
            )
            plan["dns_action"] = "updated"
            plan["dns_record"] = rec
        else:
            plan["dns_action"] = "unchanged"
        plan["authoritative_a"] = {ns: query_dns_a(fqdn, nameserver=ns) for ns in delegated_ns[:2]}

    plan["applied"] = True
    return redact_plesk_output(plan)


def delete_subdomain(
    client: PleskClient,
    *,
    subdomain: str,
    parent_domain: str,
    delete_dns: bool = True,
    apply: bool = False,
) -> Dict[str, Any]:
    """Plan (default) or idempotently remove a subdomain and optional DNS A record."""
    parent = validate_domain(parent_domain)
    if str(subdomain or "").strip().rstrip(".").lower() == parent:
        raise PleskPanelError(f"Refusing to delete parent domain {parent!r}", code="PLS-INPUT-SUBDOMAIN")
    rel, fqdn = validate_subdomain_label(subdomain, parent)
    if fqdn == parent:
        raise PleskPanelError(f"Refusing to delete parent domain {parent!r}", code="PLS-INPUT-SUBDOMAIN")

    existing = client.get_domain(fqdn)
    _, dns_records = client.request_json("GET", f"/dns/records?domain={urllib.parse.quote(parent, safe='')}")
    fqdn_dot = fqdn + "."
    matching_a = [
        rec for rec in (dns_records if isinstance(dns_records, list) else [])
        if str(rec.get("type", "")).upper() == "A"
        and str(rec.get("host", "")).lower() in (fqdn, fqdn_dot, rel)
    ]

    plan: Dict[str, Any] = {
        "ok": True,
        "applied": False,
        "parent_domain": parent,
        "subdomain": fqdn,
        "relative_label": rel,
        "exists": existing is not None,
        "domain_id": int(existing["id"]) if existing and "id" in existing else None,
        "delete_dns": delete_dns,
        "matching_dns_a_records": matching_a,
    }
    if not apply:
        return redact_plesk_output(plan)

    deleted_id: Optional[int] = None
    if existing is not None:
        dom_id = int(existing["id"])
        client.request_json("DELETE", f"/domains/{dom_id}")
        deleted_id = dom_id

    deleted_dns: List[int] = []
    if delete_dns:
        for rec in matching_a:
            if rec.get("id") is not None:
                rec_id = int(rec["id"])
                client.request_json("DELETE", f"/dns/records/{rec_id}")
                deleted_dns.append(rec_id)

    remaining = client.get_domain(fqdn)
    plan.update(
        {
            "applied": True,
            "deleted": deleted_id is not None,
            "deleted_domain_id": deleted_id,
            "deleted_dns_record_ids": deleted_dns,
            "verified_absent": remaining is None,
        }
    )
    return redact_plesk_output(plan)


def _probe_tls_after_issue(domain: str, *, attempts: int = 8, delay_seconds: float = 2.0) -> Dict[str, Any]:
    """Poll `probe_tls` briefly after `sslit` returns so async nginx reload finishes cleanly."""
    last: Dict[str, Any] = {"host": domain, "error": "tls_probe_not_run"}
    for idx in range(max(1, attempts)):
        try:
            obs = probe_tls(domain)
            if obs.get("covers_host"):
                return obs
            last = obs
        except OSError as exc:
            last = {"host": domain, "error": str(exc)}
        if idx + 1 < attempts and delay_seconds > 0:
            time.sleep(delay_seconds)
    return last


def issue_letsencrypt(
    client: PleskClient,
    *,
    domain: str,
    origin_ip: Optional[str] = None,
    challenge: str = "http",
    include_www: bool = False,
    mode: str = "cli-rest",
    cdp_port: int = 9223,
    apply: bool = False,
) -> Dict[str, Any]:
    """Check or issue an exact-SAN Let's Encrypt certificate (never implicit wildcard/mail)."""
    norm = validate_domain(domain)
    if challenge not in ("http", "dns"):
        raise PleskPanelError(f"Unsupported challenge: {challenge!r}", code="PLS-INPUT-CHALLENGE")
    if mode not in ("cli-rest", "panel-ui"):
        raise PleskPanelError(f"Unsupported TLS mode: {mode!r}", code="PLS-INPUT-MODE")

    dom_obj = client.get_domain(norm)
    if not dom_obj:
        raise PleskPanelError(f"Domain {norm!r} not found in Plesk.", code="PLS-DOMAIN-MISSING")
    dom_id = int(dom_obj["id"])

    cert_list = client.call_cli("certificate", ["--list", "-domain", norm])
    public_a = query_dns_a(norm)
    delegated_ns = query_delegated_ns(norm)
    tls_before: Optional[Dict[str, Any]] = None
    try:
        tls_before = probe_tls(norm)
    except OSError as exc:
        tls_before = {"host": norm, "error": str(exc)}

    dns_preflight = _reusable_tls_dns_preflight(norm, origin_ip) if challenge == "http" else None
    dns_aligned = True
    if challenge == "http" and origin_ip:
        if isinstance(dns_preflight, dict):
            dns_aligned = bool(dns_preflight.get("ready"))
        else:
            dns_aligned = origin_ip.strip() in public_a

    # Exact-SAN CLI arguments: never add -wildcard, -secure-mail, or -secure-webmail.
    sslit_params = ["--call", "sslit", "--certificate", "-issue", "-domain", norm, "-secure-domain"]
    if include_www:
        sslit_params.append("-secure-www")
    sslit_params.extend(["-challenge", challenge])

    result: Dict[str, Any] = {
        "ok": True,
        "applied": False,
        "mode": mode,
        "domain": norm,
        "domain_id": dom_id,
        "challenge": challenge,
        "include_www": bool(include_www),
        "origin_ip": origin_ip,
        "public_a": public_a,
        "delegated_ns": delegated_ns,
        "dns_aligned": dns_aligned,
        "dns_preflight": dns_preflight,
        "sslit_params": sslit_params,
        "plesk_certificates_stdout": str(cert_list.get("stdout") or "").strip(),
        "tls_before": tls_before,
    }
    if not apply:
        return redact_plesk_output(result)

    if challenge == "http" and origin_ip and not dns_aligned:
        raise PleskPanelError(
            f"PLS-TLS-003: Public DNS A for {norm} is {public_a}, expected {origin_ip.strip()} before HTTP-01 issuance.",
            code="PLS-TLS-003",
        )

    if mode == "cli-rest":
        cli_res = client.call_cli("extension", sslit_params)
        result["cli_result"] = cli_res
        if int(cli_res.get("code", 0)) != 0:
            raise PleskPanelError(
                f"Plesk sslit CLI failed (code={cli_res.get('code')}): {cli_res.get('stderr') or cli_res.get('stdout')}",
                code="PLS-SSLIT-CLI",
            )
    else:
        result["ui_result"] = PleskPanelCdpSession(cdp_port=cdp_port).issue_letsencrypt_ui(
            client, dom_id, norm, include_www=include_www
        )

    result["tls_after"] = _probe_tls_after_issue(norm)
    result["applied"] = True
    return redact_plesk_output(result)


def manage_nginx_directives(
    client: PleskClient,
    *,
    domain: str,
    directives_text: Optional[str] = None,
    cdp_port: int = 9223,
    apply: bool = False,
) -> Dict[str, Any]:
    """Inspect current Apache & nginx Settings or apply additional nginx directives via CDP."""
    norm = validate_domain(domain)
    dom_obj = client.get_domain(norm)
    if not dom_obj:
        raise PleskPanelError(f"Domain {norm!r} not found in Plesk.", code="PLS-DOMAIN-MISSING")
    dom_id = int(dom_obj["id"])
    current = client.read_web_server_settings(dom_id)
    summary: Dict[str, Any] = {
        "ok": True,
        "applied": False,
        "domain": norm,
        "domain_id": dom_id,
        "current": {
            "nginxProxyMode": current.get("nginxProxyMode"),
            "nginxServeStatic": current.get("nginxServeStatic"),
            "additionalNginxSettingsSha256": current.get("additionalNginxSettingsSha256"),
            "additionalNginxSettingsNormalizedSha256": current.get("additionalNginxSettingsNormalizedSha256"),
            "additionalNginxSettingsBytes": current.get("additionalNginxSettingsBytes", 0),
        },
    }
    if directives_text is not None:
        desired_norm = _sha256_text(_normalize_nginx_directives(directives_text))
        summary["desired_sha256"] = _sha256_text(directives_text)
        summary["desired_normalized_sha256"] = desired_norm
        summary["normalized_matches"] = current.get("additionalNginxSettingsNormalizedSha256") == desired_norm
        summary["desired_bytes"] = len(directives_text.encode("utf-8"))
    if not apply:
        return redact_plesk_output(summary)
    if directives_text is None:
        raise PleskPanelError("--directives-file is required with --apply.", code="PLS-INPUT-DIRECTIVES")
    applied = PleskPanelCdpSession(cdp_port=cdp_port).apply_nginx_directives(client, dom_id, directives_text)
    summary["applied"] = True
    summary["result"] = applied
    return redact_plesk_output(summary)


def stage_and_activate_zip(
    client: PleskClient,
    *,
    domain: str,
    release_id: str,
    zip_url: str,
    zip_sha256: str,
    docroot_subpath: str,
    verify_cmd: Optional[str] = None,
    apply: bool = False,
) -> Dict[str, Any]:
    """Stage a release ZIP in `/var/www/vhosts/<domain>/releases/<release_id>`, verify, and activate."""
    norm = validate_domain(domain)
    rel_id = validate_release_id(release_id)
    url = validate_https_url(zip_url)
    expected_sha = validate_sha256(zip_sha256)
    subpath = validate_relative_docroot(docroot_subpath)

    dom_obj = client.get_domain(norm)
    if not dom_obj:
        raise PleskPanelError(f"Domain {norm!r} not found in Plesk.", code="PLS-DOMAIN-MISSING")
    dom_id = int(dom_obj["id"])
    previous_www_root = str(dom_obj.get("www_root") or f"/var/www/vhosts/{norm}/httpdocs")
    rel_target_docroot = f"releases/{rel_id}/{subpath}"
    abs_release_dir = f"/var/www/vhosts/{norm}/releases/{rel_id}"
    abs_target_docroot = f"/var/www/vhosts/{norm}/{rel_target_docroot}"

    result: Dict[str, Any] = {
        "ok": True,
        "applied": False,
        "domain": norm,
        "domain_id": dom_id,
        "release_id": rel_id,
        "zip_url": url,
        "zip_sha256": expected_sha,
        "previous_www_root": previous_www_root,
        "target_www_root_relative": rel_target_docroot,
        "target_www_root_absolute": abs_target_docroot,
        "rollback_payload": {
            "method": "PUT",
            "path": f"/api/v2/domains/{dom_id}",
            "body": {"hosting_type": "virtual", "hosting_settings": {"www_root": previous_www_root.replace(f"/var/www/vhosts/{norm}/", "")}},
        },
    }
    if not apply:
        return redact_plesk_output(result)

    q_dir = shlex.quote(abs_release_dir)
    q_url = shlex.quote(url)
    q_sha = shlex.quote(f"{expected_sha}  release.zip")
    q_sub = shlex.quote(subpath)
    verify_snippet = f"({verify_cmd}) && " if verify_cmd else ""
    script = (
        "set -euo pipefail; "
        f"mkdir -p {q_dir} && cd {q_dir} && "
        f"curl -fsSL -o release.zip {q_url} && "
        f"printf '%s\\n' {q_sha} | sha256sum -c - && "
        "unzip -oq release.zip && "
        f"{verify_snippet}"
        f"test -d {q_sub} && "
        f"chmod a+rx /var/www/vhosts/{shlex.quote(norm)}/releases {q_dir} && "
        f"chmod -R a+rX {q_dir}"
    )
    _, exec_res = client.request_json(
        "POST",
        f"/domains/{dom_id}/exec",
        {"command": ["bash", "-lc", script], "fail_on_error": True},
        timeout=max(client.timeout, 180.0),
    )
    result["stage_exec"] = {
        "code": exec_res.get("code"),
        "stdout": str(exec_res.get("stdout") or "")[-2000:],
        "stderr": str(exec_res.get("stderr") or "")[-1000:],
    }
    _, updated = client.request_json(
        "PUT",
        f"/domains/{dom_id}",
        {"hosting_type": "virtual", "hosting_settings": {"www_root": rel_target_docroot}},
    )
    verified_dom = client.get_domain(norm) or updated
    result["activated_domain"] = verified_dom
    result["applied"] = True
    return redact_plesk_output(result)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sub = sub.add_parser("subdomain-ensure", help="Plan or ensure a subdomain and optional DNS A record.")
    p_sub.add_argument("--host", required=True)
    p_sub.add_argument("--parent-domain", required=True)
    p_sub.add_argument("--subdomain", required=True)
    p_sub.add_argument("--docroot", required=True)
    p_sub.add_argument("--origin-ip")
    p_sub.add_argument("--no-dns", action="store_true")
    p_sub.add_argument("--mode", choices=("api", "panel-ui"), default="api")
    p_sub.add_argument("--cdp-port", type=int, default=9223)
    p_sub.add_argument("--api-key-env", default="PLESK_KEY")
    p_sub.add_argument("--apply", action="store_true")

    p_sub_del = sub.add_parser("subdomain-delete", help="Plan or remove a subdomain and optional DNS A record.")
    p_sub_del.add_argument("--host", required=True)
    p_sub_del.add_argument("--parent-domain", required=True)
    p_sub_del.add_argument("--subdomain", required=True)
    p_sub_del.add_argument("--no-dns", action="store_true")
    p_sub_del.add_argument("--api-key-env", default="PLESK_KEY")
    p_sub_del.add_argument("--apply", action="store_true")

    p_le = sub.add_parser("letsencrypt-issue", help="Inspect or issue an exact-SAN Let's Encrypt certificate.")
    p_le.add_argument("--host", required=True)
    p_le.add_argument("--domain", required=True)
    p_le.add_argument("--origin-ip")
    p_le.add_argument("--challenge", choices=("http", "dns"), default="http")
    p_le.add_argument("--include-www", action="store_true")
    p_le.add_argument("--mode", choices=("cli-rest", "panel-ui"), default="cli-rest")
    p_le.add_argument("--cdp-port", type=int, default=9223)
    p_le.add_argument("--api-key-env", default="PLESK_KEY")
    p_le.add_argument("--apply", action="store_true")

    p_ngx = sub.add_parser("nginx-directives", help="Inspect or apply additional nginx directives via Plesk Panel.")
    p_ngx.add_argument("--host", required=True)
    p_ngx.add_argument("--domain", required=True)
    p_ngx.add_argument("--directives-file", type=Path)
    p_ngx.add_argument("--cdp-port", type=int, default=9223)
    p_ngx.add_argument("--api-key-env", default="PLESK_KEY")
    p_ngx.add_argument("--apply", action="store_true")

    p_stage = sub.add_parser("site-stage-activate", help="Stage a release ZIP, verify, and activate docroot.")
    p_stage.add_argument("--host", required=True)
    p_stage.add_argument("--domain", required=True)
    p_stage.add_argument("--release-id", required=True)
    p_stage.add_argument("--zip-url", required=True)
    p_stage.add_argument("--zip-sha256", required=True)
    p_stage.add_argument("--docroot-subpath", required=True)
    p_stage.add_argument("--verify-cmd")
    p_stage.add_argument("--api-key-env", default="PLESK_KEY")
    p_stage.add_argument("--apply", action="store_true")

    p_tls = sub.add_parser("probe-tls", help="Inspect public TLS certificate for a domain.")
    p_tls.add_argument("--domain", required=True)
    p_tls.add_argument("--port", type=int, default=443)

    p_http = sub.add_parser("probe-http", help="Probe public HTTP compression and isolation headers.")
    p_http.add_argument("--url", required=True)
    p_http.add_argument("--require-encoding", action="store_true")
    p_http.add_argument("--timeout", type=float, default=20.0)

    p_ds = sub.add_parser("dns-ds", help="Check parent DS records over TCP (+norec) before changing NS (PLS-DNS-005).")
    p_ds.add_argument("--domain", required=True)
    p_ds.add_argument("--ns", action="append", dest="nameservers")

    p_auth = sub.add_parser("dns-auth", help="Query an authoritative nameserver over TCP (+norec) and verify aa flag.")
    p_auth.add_argument("--host", required=True)
    p_auth.add_argument("--type", dest="record_type", default="A")
    p_auth.add_argument("--ns", required=True)

    p_cfl = sub.add_parser("cf-list", help="List domains in Plesk Cloudflare DNS module (read-only).")
    p_cfl.add_argument("--host", required=True)
    p_cfl.add_argument("--api-key-env", default="PLESK_KEY")

    p_cfe = sub.add_parser("cf-export", help="Export a Plesk zone via the Cloudflare DNS module.")
    p_cfe.add_argument("--host", required=True)
    p_cfe.add_argument("--domain", required=True)
    p_cfe.add_argument("--api-key-env", default="PLESK_KEY")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "probe-tls":
            out = probe_tls(args.domain, port=args.port)
        elif args.command == "probe-http":
            out = probe_http_compression(
                args.url,
                require_encoding=args.require_encoding,
                timeout=args.timeout,
            )
        elif args.command == "dns-ds":
            out = query_dns_ds(
                args.domain,
                nameservers=tuple(args.nameservers) if args.nameservers else ("a-dns.pl", "f-dns.pl"),
            )
        elif args.command == "dns-auth":
            out = query_authoritative_tcp(args.host, args.record_type, args.ns)
        else:
            client = PleskClient(args.host, api_key_env=args.api_key_env)
            if args.command == "cf-list":
                out = {"ok": True, "domains": client.list_cloudflaredns_domains()}
            elif args.command == "cf-export":
                out = client.export_cloudflaredns_domain(args.domain)
            elif args.command == "subdomain-ensure":
                out = ensure_subdomain(
                    client,
                    subdomain=args.subdomain,
                    parent_domain=args.parent_domain,
                    docroot=args.docroot,
                    origin_ip=args.origin_ip,
                    ensure_dns=not args.no_dns,
                    mode=args.mode,
                    cdp_port=args.cdp_port,
                    apply=args.apply,
                )
            elif args.command == "subdomain-delete":
                out = delete_subdomain(
                    client,
                    subdomain=args.subdomain,
                    parent_domain=args.parent_domain,
                    delete_dns=not args.no_dns,
                    apply=args.apply,
                )
            elif args.command == "letsencrypt-issue":
                out = issue_letsencrypt(
                    client,
                    domain=args.domain,
                    origin_ip=args.origin_ip,
                    challenge=args.challenge,
                    include_www=args.include_www,
                    mode=args.mode,
                    cdp_port=args.cdp_port,
                    apply=args.apply,
                )
            elif args.command == "nginx-directives":
                text = args.directives_file.read_text(encoding="utf-8") if args.directives_file else None
                out = manage_nginx_directives(
                    client,
                    domain=args.domain,
                    directives_text=text,
                    cdp_port=args.cdp_port,
                    apply=args.apply,
                )
            elif args.command == "site-stage-activate":
                out = stage_and_activate_zip(
                    client,
                    domain=args.domain,
                    release_id=args.release_id,
                    zip_url=args.zip_url,
                    zip_sha256=args.zip_sha256,
                    docroot_subpath=args.docroot_subpath,
                    verify_cmd=args.verify_cmd,
                    apply=args.apply,
                )
            else:
                raise PleskPanelError(f"Unknown command: {args.command}")
        print(json.dumps(redact_plesk_output(out), ensure_ascii=False, indent=2))
        return 0
    except PleskPanelError as exc:
        print(json.dumps({"ok": False, "code": exc.code, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
