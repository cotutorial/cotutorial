"""Use a private Firefox page or attach to Chromium through curllm.

Install curllm with Playwright alongside cotutorial. Select the connection
with --executor twinerd --connector curllm --tab-url ORIGIN [--cdp-port PORT].
KVM coordinates in this mode are viewport CSS pixels, never desktop pixels.
"""

from __future__ import annotations

import http.client
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any
from urllib.parse import urlsplit

from cotutorial.twinerd_bridge import _resolve_vm_target_meta
from cotutorial.twinerd_executor import (
    BoundTabSession,
    TabScopeConfig,
    _resolve_lockerless_secret,
)


class AttachError(RuntimeError):
    """Report a safe connection error without browser or session data."""


_SYSTEM_CHROME_CANDIDATES = (
    "/opt/google/chrome/chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def find_system_chrome_executable() -> str | None:
    """Return an installed system Chromium/Chrome binary for Playwright fallback launches."""
    for candidate in _SYSTEM_CHROME_CANDIDATES:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _canonical_origin(url: str) -> str:
    """Normalize scheme://host[:port], rejecting credentials, backslashes, or control chars."""
    try:
        if not isinstance(url, str) or "\\" in url or any(ord(c) <= 32 for c in url):
            raise ValueError
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None:
            raise ValueError
        host = parts.hostname.encode("idna").decode("ascii").lower()
        if ":" in host:
            host = f"[{host}]"
        port = parts.port
        suffix = "" if port in (None, 443 if parts.scheme == "https" else 80) else f":{port}"
        return f"{parts.scheme}://{host}{suffix}"
    except ValueError:
        raise AttachError("invalid_url") from None


def _loopback_cdp_ws_url(port: int, timeout: float = 10.0) -> str:
    """Discover a validated loopback Chrome DevTools browser WebSocket URL without proxies."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise AttachError("invalid_port")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/json/version")
        response = connection.getresponse()
        if response.status != 200:
            raise AttachError("cdp_unavailable")
        import json as _json

        ws = _json.loads(response.read(65536))["webSocketDebuggerUrl"]
        if not re.fullmatch(rf"ws://127\.0\.0\.1:{port}/devtools/browser/[a-zA-Z0-9_-]+", str(ws)):
            raise AttachError("invalid_browser_endpoint")
        return str(ws)
    except AttachError:
        raise
    except Exception:  # noqa: BLE001 - never disclose driver or socket details
        raise AttachError("cdp_unavailable") from None
    finally:
        connection.close()


class _PlaywrightCDPFallbackTab:
    """Minimal origin-bound tab wrapper when `curllm_core.cdp` is not installed."""

    def __init__(self, page: Any, target_id: str, expected_origin: str) -> None:
        self._page = page
        self.target_id = target_id
        self.origin = expected_origin

    def check_scope(self) -> None:
        if _canonical_origin(str(self._page.url)) != self.origin:
            raise AttachError("origin_drift")

    def browser_pid(self) -> int:
        session = self._page.context.new_cdp_session(self._page)
        try:
            info = session.send("SystemInfo.getProcessInfo")
            for proc in info.get("processInfo") or []:
                if proc.get("type") == "browser" and isinstance(proc.get("id"), int):
                    return int(proc["id"])
        finally:
            session.detach()
        raise AttachError("browser_pid_unavailable")

    def obstructions(self, selector: str | None = None, *, element: Any = None, diagnose: bool = False) -> dict:
        self.check_scope()
        script = """(arg) => {
            const el = arg.el || (arg.sel ? document.querySelector(arg.sel) : null);
            const cookie = [...document.querySelectorAll('#mjp_cookie, [id*="cookie" i], [class*="cookie" i]')].filter(n => {
                const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0;
            }).length;
            if (!el) return {target: 'missing', cookie_dialogs: cookie, dialogs: 0, overlays: 0, popups: 0};
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) return {target: 'hidden', cookie_dialogs: cookie, dialogs: 0, overlays: 0, popups: 0};
            if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) {
                return {target: 'offscreen', cookie_dialogs: cookie, dialogs: 0, overlays: 0, popups: 0};
            }
            const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            const clear = !!top && (top === el || el.contains(top));
            return {target: clear ? 'clear' : 'covered', cookie_dialogs: cookie, dialogs: 0, overlays: clear ? 0 : 1, popups: 0};
        }"""
        return dict(self._page.evaluate(script, {"el": element, "sel": selector}))

    def preview(self) -> dict:
        self.check_scope()
        return {"dom_elements": [], "obstructions": self.obstructions()}

    def run(self, payload: dict[str, Any], *, allow_input: bool = False) -> dict[str, Any]:
        action = str(payload.get("action") or "").strip().lower()
        self.check_scope()
        if action == "wait":
            secs = min(max(float(payload.get("seconds") or 0.5), 0.0), 30.0)
            time.sleep(secs)
            return {"action": action, "status": "passed"}
        if action == "wait_selector":
            sel = str(payload.get("selector") or "")
            timeout_ms = int(min(max(float(payload.get("timeout_seconds") or 10.0), 0.1), 60.0) * 1000)
            self._page.locator(sel).first.wait_for(state="visible", timeout=timeout_ms)
            return {"action": action, "status": "passed"}
        if action == "assert_url":
            needle = str(payload.get("contains") or "")
            ok = bool(needle) and needle in str(self._page.url)
            return {"action": action, "status": "passed" if ok else "failed"}
        if action == "assert_text":
            needle = str(payload.get("contains") or "")
            text = str(self._page.inner_text("body") or "")
            ok = bool(needle) and needle in text
            return {"action": action, "status": "passed" if ok else "failed"}
        if not allow_input:
            raise AttachError("input_not_allowed")
        if action == "navigate":
            url = str(payload.get("url") or "")
            if _canonical_origin(url) != self.origin:
                raise AttachError("origin_drift")
            self._page.goto(url, wait_until="domcontentloaded", timeout=15000)
            self.check_scope()
            return {"action": action, "status": "passed"}
        if action == "click":
            sel = str(payload.get("selector") or "")
            rep = self.obstructions(sel)
            if rep["target"] != "clear":
                return {"action": action, "status": "failed", "error": rep["target"]}
            self._page.locator(sel).first.click(timeout=10000)
            self.check_scope()
            return {"action": action, "status": "passed"}
        if action == "fill":
            sel = str(payload.get("selector") or "")
            loc = self._page.locator(sel).first
            ftype = str(loc.get_attribute("type") or "").lower()
            ac = str(loc.get_attribute("autocomplete") or "").lower()
            if ftype == "password" or "one-time-code" in ac or "password" in ac:
                raise AttachError("secret_field_blocked")
            loc.fill(str(payload.get("value") or ""), timeout=10000)
            return {"action": action, "status": "passed"}
        return {"action": "unknown", "status": "failed", "error": "unsupported_action"}


@contextmanager
def _open_playwright_cdp_fallback(
    tab_url: str, *, cdp_port: int, target_id: str | None = None, timeout: float = 10.0
) -> Iterator[_PlaywrightCDPFallbackTab]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise AttachError(
            "Install curllm or Playwright in the cotutorial environment to attach over CDP."
        ) from None
    expected = _canonical_origin(tab_url)
    parts = urlsplit(tab_url)
    if parts.query or parts.fragment or not 0 < timeout <= 60:
        raise AttachError("invalid_tab_scope")
    ws_url = _loopback_cdp_ws_url(cdp_port, timeout=timeout)
    with sync_playwright() as driver:
        try:
            browser = driver.chromium.connect_over_cdp(ws_url, timeout=timeout * 1000)
            matches: list[tuple[str, Any]] = []
            for context in browser.contexts:
                for page in context.pages:
                    try:
                        if _canonical_origin(str(page.url)) != expected:
                            continue
                    except AttachError:
                        continue
                    if parts.path not in ("", "/") and urlsplit(str(page.url)).path != parts.path:
                        continue
                    sess = context.new_cdp_session(page)
                    try:
                        ident = str(sess.send("Target.getTargetInfo")["targetInfo"]["targetId"])
                    finally:
                        sess.detach()
                    if target_id is None or ident == target_id:
                        matches.append((ident, page))
            if len(matches) != 1:
                raise AttachError("ambiguous_tab" if matches else "tab_not_found")
            ident, page = matches[0]
            tab = _PlaywrightCDPFallbackTab(page, ident, expected)
            tab.check_scope()
        except AttachError:
            raise
        except Exception:  # noqa: BLE001 - never disclose browser data from driver errors
            raise AttachError("cdp_unavailable") from None
        yield tab


def _match_display(tab, display: str) -> None:
    # Older Twinerd inventories identify only the X display. A loopback port
    # alone could belong to the operator's desktop or another running VM.
    if not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?", display):
        raise AttachError("Expected a local Twinerd X display or registered CDP URL")
    try:
        found = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--pid", str(tab.browser_pid())],
            env={**os.environ, "DISPLAY": display},
            capture_output=True,
            check=False,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise AttachError("Could not match the Twinerd display using xdotool") from None
    if found.returncode or not found.stdout.strip():
        raise AttachError("CDP browser is not visible on the selected Twinerd display")


def open_viewer(session: BoundTabSession) -> None:
    """Open only the local noVNC service reported by the selected Twinerd target."""
    try:
        url = urlsplit(session.novnc_url)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or not url.port
            or url.username is not None
            or url.path != "/vnc.html"
        ):
            raise AttachError("Expected a loopback Twinerd noVNC viewer")
        connection = http.client.HTTPConnection("127.0.0.1", url.port, timeout=3)
        try:
            connection.request("GET", url.path)
            response = connection.getresponse()
            if response.status != 200 or b"novnc" not in response.read(65536).lower():
                raise AttachError("Twinerd noVNC viewer is unavailable")
        finally:
            connection.close()
        if not webbrowser.open_new(session.novnc_url):
            raise AttachError("No desktop browser accepted the noVNC URL")
    except (ValueError, OSError, http.client.HTTPException, webbrowser.Error):
        raise AttachError("Cannot open the local Twinerd noVNC viewer") from None


def watch_preview(session: BoundTabSession, *, once: bool, refresh: float) -> None:
    """Render a read-only terminal view even while the runner waits for a human."""
    try:
        from curllm_core.cdp import CDPError

        from cotutorial.graph_view import render_gui_preview_panel
    except ImportError:
        raise AttachError(
            "Install twinerd-tui and curllm for browser preview"
        ) from None

    live = sys.stdout.isatty() and not once
    try:
        if live:
            print("\033[?1049h\033[?25l", end="", flush=True)
        while True:
            cols, rows = shutil.get_terminal_size()
            frame = session.curllm_tab.preview()
            panel = render_gui_preview_panel(
                {"steps": [{"id": "preview", "status": "running"}]},
                active_step_id="preview",
                gui_state=dict(frame, url=session.bound_url, display=session.display),
                width=min(cols, 240),
                height=min(rows - 2, 80),
                gui_mode="semantic",
                use_ansi=live,
            )
            header = (
                time.strftime(" %H:%M:%S")
                + "  cotutorial / "
                + ("CDP" if session.cdp_port else "Firefox")
            )
            if live:
                header += "    Ctrl+C"
            info = frame.get("obstructions", {})
            header += "\n " + (
                f"Dialogi {info['dialogs']} · cookies {info['cookie_dialogs']} · "
                f"warstwy {info['overlays']} · okna {info['popups']}"
                if info
                else "Brak diagnostyki okien"
            )
            print(
                ("\033[H\033[2J" if live else "") + "\n".join([header, *panel]),
                end="" if live else "\n",
                flush=True,
            )
            if not live:
                return
            time.sleep(refresh)
    except KeyboardInterrupt:
        return
    except CDPError as exc:
        raise AttachError(str(exc)) from None
    finally:
        if live:
            print("\033[?25h\033[?1049l", end="", flush=True)


def with_preview(tab, emit):
    """Add geometry to live TUI events only. Preview failures never replay a step."""

    def handle(event):
        if event.get("event") in {"run_start", "step_finish"}:
            try:
                preview = tab.preview()
            except Exception:  # noqa: BLE001 - redact driver and vault diagnostics at the boundary
                preview = {"dom_elements": []}
            event = dict(event, gui_preview=preview)
        emit(event)

    return handle


_ALIASES = {
    "kvm_observe": "screenshot",
    "desktop_observe": "screenshot",
    "desktop_click": "kvm_click",
    "desktop_drag": "kvm_drag",
    "desktop_scroll": "kvm_scroll",
    "text_insert": "kvm_type",
    "kvm_key": "press_key",
    "keyboard_press": "press_key",
    "kvm_wait": "wait",
    "desktop_wait": "wait",
}


@contextmanager
def browser_session(
    *,
    tab_url: str,
    port: int | None,
    vm: str,
    target_id: str | None = None,
    novnc_url: str | None = None,
) -> Iterator[BoundTabSession]:
    """Use only the requested transport on the selected Twinerd display."""
    curllm_open = None
    cdp_err_cls: type[BaseException] = ()
    try:
        from curllm_core.cdp import CDPError, open_browser

        curllm_open = open_browser
        cdp_err_cls = CDPError
    except ImportError:
        if port is None:
            raise AttachError(
                "Install curllm with curllm_core.cdp for Firefox mode, or pass --cdp-port for Playwright CDP attach."
            ) from None

    with ExitStack() as stack:
        try:
            display, viewer, endpoint = _resolve_vm_target_meta(vm, None)
            if not display or not viewer:
                raise AttachError("Twinerd display or noVNC URL unavailable")
            if novnc_url and novnc_url != viewer:
                raise AttachError(
                    "noVNC URL does not match the selected Twinerd target"
                )
            if port is not None and endpoint and endpoint != f"http://127.0.0.1:{port}":
                raise AttachError(
                    "CDP endpoint does not match the selected Twinerd target"
                )
            if curllm_open is not None:
                tab = stack.enter_context(
                    curllm_open(
                        tab_url,
                        cdp_port=port,
                        target_id=target_id,
                        display=display if port is None else None,
                    )
                )
            else:
                assert port is not None
                tab = stack.enter_context(
                    _open_playwright_cdp_fallback(tab_url, cdp_port=port, target_id=target_id)
                )
            if port is not None and not endpoint:
                _match_display(tab, display)
        except AttachError:
            raise
        except Exception as exc:  # noqa: BLE001 - redact driver and vault diagnostics at the boundary
            if cdp_err_cls and isinstance(exc, cdp_err_cls):
                raise AttachError(str(exc)) from None
            raise AttachError(
                "Unable to attach curllm to the selected Twinerd browser"
            ) from None
        yield BoundTabSession(
            scope=TabScopeConfig(
                bound_url=tab.origin,
                bound_host=urlsplit(tab.origin).hostname or "",
                vm=vm,
                connector="curllm",
                browser="firefox" if port is None else "chromium",
                transfer_session=False,
            ),
            display=display,
            novnc_url=viewer,
            cdp_port=port or 0,
            target_id=tab.target_id,
            ws_url="",
            curllm_tab=tab,
        )


def execute_action(
    session: BoundTabSession, action: dict[str, Any], *, lockerless_leaser=None
) -> dict:
    """Run only the browser-scoped subset. Never retry a failed input via the desktop."""
    tab = session.curllm_tab
    if (
        tab is None
        or session.target_id != tab.target_id
        or session.bound_url != tab.origin
    ):
        raise AttachError("Unbound curllm page")
    name = str(action.get("action") or "").strip().lower()
    if name == "premium_access":
        if set(action) != {"action"} or not session.premium_domain:
            raise AttachError("premium_access requires a separate domain authorization")
        domain, session.premium_domain = session.premium_domain, None
        status = premium_access(session, domain, lockerless_leaser=lockerless_leaser)
        if status != "verified":
            return {"action": name, "status": "failed", "error": status}
        return {
            "action": name,
            "status": "passed",
            "result": {
                "access": status,
                "obstructions": premium_obstructions(session, domain),
            },
        }
    if name == "lockerless_login":
        if action.get("grant") is not True:
            raise AttachError("lockerless_login requires explicit grant=True")
        status = lockerless_login(
            session,
            entry=str(action.get("entry") or ""),
            origin=str(action.get("origin") or ""),
            login_url=str(action.get("login_url") or ""),
            username_selector=str(action.get("username_selector") or ""),
            password_selector=str(action.get("password_selector") or ""),
            username_field=str(action.get("username_field") or "") or None,
            lockerless_leaser=lockerless_leaser,
        )
        if status != "submitted":
            return {"action": name, "status": "failed", "error": status}
        return {"action": name, "status": "passed", "result": {"login": status}}
    payload = dict(action, action=_ALIASES.get(name, name))
    if "lockerless" in payload:
        spec = payload.pop("lockerless")
        if (
            payload["action"] != "fill"
            or not isinstance(spec, dict)
            or spec.get("origin") not in (tab.origin, tab.origin + "/")
            or not tab.origin.startswith("https://")
        ):
            raise AttachError(
                "Lockerless requires a fill action and the exact HTTPS origin"
            )
        if spec.get("field") not in ("username", "email", "login"):
            raise AttachError(
                "Only explicit account identifiers can use Lockerless fill"
            )
        tab.check_scope()
        try:
            payload["value"] = _resolve_lockerless_secret(
                spec,
                bound_host=session.bound_host,
                lockerless_leaser=lockerless_leaser,
            )
        except Exception:  # noqa: BLE001 - redact driver and vault diagnostics at the boundary
            raise AttachError("Lockerless lease unavailable") from None
    result = tab.run(payload, allow_input=True)
    if result["action"] != "unknown":
        result["action"] = name
    return result


_PREMIUM = "https://premium.pl"
_DOMAINS = _PREMIUM + "/domain/list.html"
_LOGIN = _PREMIUM + "/account/login.html"


def premium_obstructions(
    session: BoundTabSession, domain: str, *, diagnose: bool = False
) -> dict:
    """Check only the DNS view link in this tab, without interacting with the site."""
    tab = session.curllm_tab
    if (
        not tab
        or session.target_id != tab.target_id
        or tab.origin != _PREMIUM
        or session.bound_url != _PREMIUM
    ):
        return {}
    try:
        tab.check_scope()
        options = {"diagnose": True} if diagnose else {}
        # The list and DNS views can contain several identical navigation links.
        # Prefer the exact account row and do not scroll an observation into view.
        row = (
            tab._page.locator("tr")
            .get_by_text(domain, exact=True)
            .locator("xpath=ancestor::tr[1]")
        )
        edit = row.get_by_text("Edit DNS", exact=True).or_(
            row.get_by_text("Edytuj DNS", exact=True)
        )
        if edit.count() == 1:
            element = edit.element_handle(timeout=1500)
            try:
                return tab.obstructions(element=element, **options)
            finally:
                element.dispose()
        return tab.obstructions(
            'a[href*="viewtype=dns"]:text-is("DNS"):visible', **options
        )
    except Exception:  # noqa: BLE001 - optional evidence must not repeat a login
        return {}


def _login_blocker(tab) -> str | None:
    for selector in ("#premiumpllogin", "#premiumplpasswd"):
        report = tab.obstructions(selector)
        if report["target"] == "covered":
            return "cookie_dialog" if report["cookie_dialogs"] else "target_covered"
        if report["target"] not in ("clear", "offscreen"):
            return "form_unverified"
    return None


def _premium_entry():
    """Only a single exact HTTPS origin can supply the account for this operation."""
    from cotutorial.auth import list_lockerless_metadata

    data = list_lockerless_metadata()
    if not data.get("available"):
        return "vault_unavailable", None
    entries = [
        item
        for item in data["entries"]
        if any(o in (_PREMIUM, _PREMIUM + "/") for o in item["origins"])
    ]
    if len(entries) != 1:
        return ("account_ambiguous" if entries else "account_missing"), None
    item = entries[0]
    identifiers = set(item["fields"]) & {"login", "username", "email"}
    if (
        len(identifiers) != 1
        or "password" not in item["fields"]
        or not item["name"]
        or item["name"].strip() != item["name"]
    ):
        return "account_incomplete", None
    return "ready", (item["name"], identifiers.pop())


def _challenge(page):
    return (
        page.locator(
            'input[autocomplete~="one-time-code" i]:visible, input[name*="otp" i]:visible, '
            'iframe[src*="captcha" i]:visible, input[name*="captcha" i]:visible'
        ).count()
        > 0
    )


def _premium_form(page):
    """Pin the approved document and form before requesting a lease."""
    if page.url != _LOGIN:
        return None
    forms = page.locator("form:has(input#premiumplpasswd[type=password])")
    if forms.count() != 1 or not forms.is_visible():
        return None
    form = forms.element_handle(timeout=1500)
    if not form or not form.evaluate(_FORM_OK, _LOGIN):
        return None
    return form


_FORM_OK = """(f, url) => {
    const user = f.querySelectorAll('input#premiumpllogin[name=premiumpllogin][type=text]');
    const pass = f.querySelectorAll('input#premiumplpasswd[name=premiumplpasswd][type=password]');
    return window === top && location.href === url && f.isConnected &&
        f.method === 'post' && f.action === url && (!f.target || f.target === '_self') &&
        !document.querySelector('base[target]') && user.length === 1 && pass.length === 1 &&
        f.querySelectorAll('#premiumpllogin, #premiumplpasswd').length === 2 &&
        [...f.elements].filter(e => ['premiumpllogin','premiumplpasswd'].includes(e.name)).length === 2 &&
        [...user, ...pass].every(e => e.form === f && !e.disabled && !e.readOnly &&
            e.getClientRects().length && !e.value);
}"""


_GENERIC_FORM_OK = """(f, args) => {
    const [url, expectedOrigin, userSel, passSel] = args;
    const users = f.querySelectorAll(userSel);
    const passes = f.querySelectorAll(passSel);
    if (window !== top || location.href !== url || !f.isConnected) return false;
    if ((f.method || '').toLowerCase() !== 'post') return false;
    try {
        if (new URL(f.getAttribute('action') || location.href, location.href).origin !== expectedOrigin) return false;
    } catch (_err) { return false; }
    if ((f.target && f.target !== '_self') || document.querySelector('base[target]')) return false;
    if (users.length !== 1 || passes.length !== 1) return false;
    const u = users[0], p = passes[0];
    if ((p.type || '').toLowerCase() !== 'password') return false;
    return [u, p].every(e => e.form === f && !e.disabled && !e.readOnly && e.getClientRects().length && !e.value);
}"""


def _resolve_origin_entry(entry: str, origin: str, username_field: str | None = None):
    from cotutorial.auth import list_lockerless_metadata

    data = list_lockerless_metadata()
    if not data.get("available"):
        return "vault_unavailable", None
    clean = entry.strip()
    if not clean or clean != entry:
        return "account_missing", None
    matches = [
        item for item in data["entries"]
        if item.get("name") == clean and any(o in (origin, origin + "/") for o in item.get("origins", ()))
    ]
    if len(matches) != 1:
        return "account_missing", None
    item = matches[0]
    fields = set(item.get("fields") or ())
    if "password" not in fields:
        return "account_incomplete", None
    if username_field:
        if username_field not in {"login", "username", "email"} or username_field not in fields:
            return "account_incomplete", None
        return "ready", (clean, username_field)
    identifiers = fields & {"login", "username", "email"}
    if len(identifiers) != 1:
        return "account_incomplete", None
    return "ready", (clean, identifiers.pop())


def lockerless_login(
    session: BoundTabSession,
    *,
    entry: str,
    origin: str,
    login_url: str,
    username_selector: str,
    password_selector: str,
    username_field: str | None = None,
    lockerless_leaser=None,
) -> str:
    """Grant-gated, origin-bound single-submission login with in-memory Lockerless fields."""
    tab = session.curllm_tab
    if not tab or session.target_id != tab.target_id or not tab.origin.startswith("https://"):
        return "scope_mismatch"
    if origin.rstrip("/") != tab.origin or session.bound_url != tab.origin:
        return "scope_mismatch"
    target_url = login_url.strip() or tab.origin
    parsed_login = urlsplit(target_url)
    parsed_origin = urlsplit(tab.origin)
    if parsed_login.scheme != "https" or parsed_login.netloc != parsed_origin.netloc:
        return "scope_mismatch"
    if (
        not username_selector
        or not password_selector
        or len(username_selector) > 160
        or len(password_selector) > 160
    ):
        return "form_unverified"
    try:
        tab.check_scope()
        page = tab._page
        if _challenge(page):
            return "challenge"
        if page.url != target_url:
            page.goto(target_url, wait_until="domcontentloaded", timeout=10000)
            tab.check_scope()
        if _challenge(page):
            return "challenge"
        forms = page.locator(f"form:has({password_selector})")
        if forms.count() != 1 or not forms.is_visible():
            return "form_unverified"
        form = forms.element_handle(timeout=1500)
        if not form or not form.evaluate(
            _GENERIC_FORM_OK, [target_url, tab.origin, username_selector, password_selector]
        ):
            return "form_unverified"
        for sel in (username_selector, password_selector):
            report = tab.obstructions(sel)
            if report["target"] == "covered":
                return "cookie_dialog" if report["cookie_dialogs"] else "target_covered"
            if report["target"] not in ("clear", "offscreen"):
                return "form_unverified"
        state, resolved = _resolve_origin_entry(entry, tab.origin, username_field=username_field)
        if resolved is None:
            return state
        entry_name, id_field = resolved
        try:
            values = [
                _resolve_lockerless_secret(
                    {"name": entry_name, "origin": tab.origin, "field": field},
                    bound_host=session.bound_host,
                    lockerless_leaser=lockerless_leaser,
                )
                for field in (id_field, "password")
            ]
        except Exception:  # noqa: BLE001 - never serialize vault diagnostics
            return "lease_denied"
        try:
            tab.check_scope()
            if _challenge(page):
                return "challenge"
            with page.expect_navigation(wait_until="domcontentloaded", timeout=10000):
                form.evaluate(
                    """(f, args) => {
                    const [url, expectedOrigin, userSel, passSel, user, pass] = args;
                    if (!(%s)(f, [url, expectedOrigin, userSel, passSel])) throw Error('form_changed');
                    const u = f.querySelector(userSel);
                    const p = f.querySelector(passSel);
                    u.value = user;
                    p.value = pass;
                    try { HTMLFormElement.prototype.requestSubmit.call(f); }
                    finally { u.value = ''; p.value = ''; }
                }""" % _GENERIC_FORM_OK,
                    [target_url, tab.origin, username_selector, password_selector, *values],
                )
        finally:
            values.clear()
        tab.check_scope()
        if _challenge(page):
            return "challenge"
        return "login_unverified" if page.url == target_url else "submitted"
    except Exception:  # noqa: BLE001 - never leak page or driver diagnostics
        return "access_unverified"


def _verify_domain(page, domain):
    if page.url != _DOMAINS or _challenge(page):
        return False
    # Match the entire cell or link. A search box, title or a substring is insufficient.
    rows = page.locator("tr").get_by_text(domain, exact=True)
    return rows.count() == 1 and rows.is_visible() and page.url == _DOMAINS


def premium_access(
    session: BoundTabSession, domain: str, *, lockerless_leaser=None
) -> str:
    """Check one domain, using at most one origin-bound login. Return only a fixed code."""
    tab = session.curllm_tab
    if (
        not tab
        or session.target_id != tab.target_id
        or session.bound_url != _PREMIUM
        or tab.origin != _PREMIUM
        or session.bound_host != urlsplit(_PREMIUM).hostname
        or not isinstance(domain, str)
        or len(domain) > 253
        or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain
        )
    ):
        return "scope_mismatch"
    try:
        tab.check_scope()
        page = tab._page
        if _challenge(page):
            return "challenge"
        if page.url == _LOGIN and _premium_form(page) is None:
            return "form_unverified"
        page.goto(_DOMAINS, wait_until="domcontentloaded", timeout=10000)
        tab.check_scope()
        if _challenge(page):
            return "challenge"
        if page.url == _DOMAINS:
            return "verified" if _verify_domain(page, domain) else "domain_unverified"
        form = _premium_form(page)
        if form is None:
            return "form_unverified"
        if blocker := _login_blocker(tab):
            return blocker
        state, entry = _premium_entry()
        if entry is None:
            return state
        name, identifier = entry
        try:
            values = [
                _resolve_lockerless_secret(
                    {"name": name, "origin": _PREMIUM, "field": field},
                    bound_host=session.bound_host,
                    lockerless_leaser=lockerless_leaser,
                )
                for field in (identifier, "password")
            ]
        except Exception:  # noqa: BLE001 - never include a vault diagnostic
            return "lease_denied"
        try:
            tab.check_scope()
            if _challenge(page):
                return "challenge"
            if blocker := _login_blocker(tab):
                return blocker
            # One synchronous submission in the original document. Never replay if
            # navigation times out. The driver receives no field values as output.
            with page.expect_navigation(wait_until="domcontentloaded", timeout=10000):
                form.evaluate(
                    """(f, args) => {
                    const [url, user, pass] = args;
                    if (!(%s)(f, url)) throw Error('form_changed');
                    f.querySelector('#premiumpllogin').value = user;
                    f.querySelector('#premiumplpasswd').value = pass;
                    try { HTMLFormElement.prototype.requestSubmit.call(f); }
                    finally {
                        f.querySelector('#premiumpllogin').value = '';
                        f.querySelector('#premiumplpasswd').value = '';
                    }
                }"""
                    % _FORM_OK,
                    [_LOGIN, *values],
                )
        finally:
            values.clear()
        tab.check_scope()
        if _challenge(page):
            return "challenge"
        if page.url == _LOGIN:
            return "login_unverified"
        if page.url != _DOMAINS:
            page.goto(_DOMAINS, wait_until="domcontentloaded", timeout=10000)
            tab.check_scope()
        if _challenge(page):
            return "challenge"
        return "verified" if _verify_domain(page, domain) else "domain_unverified"
    except Exception:  # noqa: BLE001 - never serialize page or driver exceptions
        return "access_unverified"


# One audited Heyasa adapter supplies the registrar form checks, DNS, ACME and
# attempt journal. Pin its bytes before use, including when a checkout moves.
_CUTOVER_SHA256 = "5077ef8412213dc10ac55bd98437744af0d5568d40b0b32ec7ec156c1260da1a"
_PL_DOMAIN = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.pl"
_CUTOVER_URI = "proc://cotutorial/dns/cutover/v1"


def cutover_request(query: str) -> dict | None:
    """Accept an entire imperative, never a suggestive substring or model vote."""
    import unicodedata

    text = " ".join(query.lower().split()).rstrip(".")
    folded = unicodedata.normalize("NFKD", text.replace("ł", "l"))
    text = "".join(c for c in folded if not unicodedata.combining(c))
    if not re.search(r"\b(?:dns|ns|nameservers|delegacj\w*)\b", text) or not (
        "premium.pl" in text
        or ("plesk" in text and re.search(r"\b[a-z0-9-]+\.pl\b", text))
    ):
        return None
    if re.search(r"\b(?:nie|bez|nigdy|not|never|without|don't|stop|anuluj)\b", text):
        return {"state": "negated"}
    if (
        len(text) > 512
        or "?" in text
        or any(ord(c) > 127 for c in query if c.lower() not in "ąćęłńóśźż")
    ):
        return {"state": "clarify"}
    text = re.sub(r",\s*", " ", text)
    text = re.sub(
        r"^zaloguj sie (?:do |na )?premium\.pl (?:i )?", "w premium.pl ", text
    )
    text = re.sub(r"^w premium\.pl (zmien|przelacz|ustaw) ", r"\1 w premium.pl ", text)
    # Registrar and panel must each occur exactly once, in a known role.
    if text.split().count("premium.pl") != 1:
        return {"state": "clarify"}
    text = re.sub(r"\b(?:w|na|at|in) premium\.pl(?: |$)", "", text).strip()
    match = re.fullmatch(
        rf"(?P<verb>zmien|przelacz|ustaw|sprawdz|change|switch|check) "
        rf"(?:delegacje dns|dns|ns|nameservers|dns i tls|dns and tls) "
        rf"(?:(?:dla |for )?(?:domeny |domain )?)?(?P<domain>{_PL_DOMAIN}) "
        rf"(?:(?:zgodnie ze? |wedlug |wg )?(?:(?:konfiguracja|ustawieniami|strefa) )?(?:na )?"
        rf"|according to |to |using |from )plesk(?:a|u)? (?:na |at |on )?"
        rf"(?P<panel>{_PL_DOMAIN})"
        r"(?P<tls> (?:a |i |and |then )?(?:po potwierdzeniu delegacji |potem )?"
        r"(?:wystaw|issue)(?: i sprawdz| and verify)? (?:certyfikat |a )?(?:tls|ssl)"
        r"(?: dla (?:domeny i )?www| for (?:the )?domain and www| i sprawdz dzialanie strony)?)?",
        text,
    )
    if not match:
        return {"state": "clarify"}
    domain, panel = match["domain"], match["panel"]
    inspect = match["verb"] in ("sprawdz", "check")
    if (
        len({domain, panel, "premium.pl"}) != 3
        or (inspect and match["tls"])
        or (not inspect and re.search(r"dns (?:i|and) tls", text))
    ):
        return {"state": "clarify"}
    return {
        "domain": domain,
        "panel": panel,
        "inspect": inspect,
        "tls": inspect or bool(match["tls"]),
    }


def _cutover_adapter(path):
    import hashlib
    import types
    from pathlib import Path

    source = Path(path)
    if (
        not source.is_absolute()
        or not source.is_file()
        or source.stat().st_size > 100_000
    ):
        raise AttachError("adapter_unavailable")
    code = source.read_bytes()
    if hashlib.sha256(code).hexdigest() != _CUTOVER_SHA256:
        raise AttachError("adapter_mismatch")
    adapter = types.ModuleType("heyasa_dns_cutover")
    exec(compile(code, str(source), "exec"), adapter.__dict__)  # noqa: S102 - verified bytes, no second file read
    return adapter


def _cutover_grant(uri, token):
    from cotutorial.auth import (
        _parse_expiry_epoch,
        lease_tellmesh_grant_hmac,
        verify_grant_receipt,
    )

    if not token:
        raise AttachError("grant_required")
    secret = lease_tellmesh_grant_hmac()
    if not secret:
        raise AttachError("grant_required")
    try:
        grant = verify_grant_receipt(
            token,
            required_uri=uri,
            required_effect="exec",
            hmac_secret=secret,
            require_hmac=True,
        )
        expiry = _parse_expiry_epoch(grant.get("expires_at"))
        if (
            not expiry
            or expiry <= time.time()
            or not str(grant.get("approved_by") or "").strip()
            or grant.get("principal") != "cotutorial-cli"
            or (grant.get("uri_pattern") or grant.get("uri")) != uri
        ):
            raise AttachError("grant_required")
    except (ValueError, TypeError, OverflowError) as exc:
        raise AttachError("grant_required") from exc
    return expiry


def _public_dns(domain, address):
    """Report each resolver independently without following a parked domain."""
    import socket

    import dns.exception
    import dns.resolver

    results = {}
    for server in ("system", "1.1.1.1", "8.8.8.8", "9.9.9.9"):
        resolver = dns.resolver.Resolver(configure=False)
        if server != "system":
            resolver.nameservers = [server]
        results[server] = {}
        for name in (domain, "www." + domain):
            try:
                if server == "system":
                    ips = set(socket.gethostbyname_ex(name)[2])
                else:
                    ips = {
                        rr.address
                        for rr in resolver.resolve(
                            name + ".", "A", search=False, lifetime=3
                        )
                    }
                state = "match" if ips == {address} else "different"
            except (OSError, dns.exception.DNSException):
                state = "unavailable"
            results[server][name] = state
    return results


def _cutover_web(domain, address):
    """Check both public names with verified hostnames and no redirect following."""
    import socket

    for name in (domain, "www." + domain):
        if set(socket.gethostbyname_ex(name)[2]) != {address}:
            return False
        conn = http.client.HTTPSConnection(name, timeout=6)
        try:
            conn.request("GET", "/")
            reply = conn.getresponse()
            if 200 <= reply.status < 300:
                continue
            if (
                reply.status not in (301, 302, 307, 308)
                or name == domain
                or reply.getheader("Location") != f"https://{domain}/"
            ):
                return False
        finally:
            conn.close()
    return True


def _observe_delegation(engine, domain, address):
    """Retry only transient transport errors on the read-only DNS probes."""
    import dns.exception

    for delay in (0, 1, 2):
        if delay:
            time.sleep(delay)
        try:
            return engine.delegation(domain, address)
        except (OSError, dns.exception.Timeout):
            continue
    raise AttachError("dns_timeout")


def _register_cutover(engine, cfg, directory, authorize):
    domain, address = cfg["domain"], cfg["address"]
    authorize()
    with browser_session(
        tab_url=_PREMIUM, vm=cfg["vm"], port=cfg.get("cdp_port")
    ) as session:
        state = premium_access(session, domain)
        if state != "verified":
            return state
        tab = session.curllm_tab
        if engine.readback(tab, domain, address, ["delegate"]):
            return "dns_pending"
        for action in ("ns1", "ns2", "delegate"):
            if action != "delegate" and engine.readback(tab, domain, address, [action]):
                continue
            if action == "delegate" and not engine.readback(
                tab, domain, address, ["ns1", "ns2"]
            ):
                return "glue_unverified"
            if not _original(engine, _observe_delegation(engine, domain, address)):
                return "dns_pending"
            authorize()
            result = engine.registrar(tab, directory, domain, address, action)
            if result["state"] != "registrar_verified":
                return "reconcile"
    return "dns_pending"


def _original(engine, status):
    return len(status["parents"]) == 2 and all(
        row["names"] == list(engine.OLD_NS) for row in status["parents"]
    )


def _cutover_steps(engine, cfg, directory, request, authorize, deadline, evidence):
    domain, address = cfg["domain"], cfg["address"]
    observed = _observe_delegation(engine, domain, address)
    evidence["delegation"] = observed["confirmed"]
    target = set(cfg["target"])
    if not observed["confirmed"] and not request["inspect"]:
        if _original(engine, observed):
            state = _register_cutover(engine, cfg, directory, authorize)
            if state != "dns_pending":
                return state
        elif any(
            set(row["names"]) not in (target, set(engine.OLD_NS))
            for row in observed["parents"]
        ):
            return "unexpected_delegation"
    while not observed["confirmed"]:
        if request["inspect"] or time.monotonic() >= deadline:
            return "dns_pending"
        time.sleep(15)
        observed = _observe_delegation(engine, domain, address)
    evidence["delegation"] = True
    if not request["tls"]:
        return "dns_verified"

    def attempted(action):
        return (directory / f"{domain}.{action}.attempt").exists()

    while True:
        evidence["tls_trusted"] = engine.trusted(engine.tls_status(domain, address))
        if evidence["tls_trusted"]:
            results = evidence["public_dns"] = _public_dns(domain, address)
            ready = all(
                state == "match" for row in results.values() for state in row.values()
            )
            evidence["https_verified"] = False
            if all(state == "match" for state in results["system"].values()):
                try:
                    evidence["https_verified"] = _cutover_web(domain, address)
                except (OSError, http.client.HTTPException):
                    pass
            if ready and evidence["https_verified"]:
                return "verified"
            if request["inspect"] or time.monotonic() >= deadline:
                return "https_pending" if ready else "propagation_pending"
            time.sleep(30)
            continue
        if request["inspect"] or time.monotonic() >= deadline:
            return "tls_pending"
        if not attempted("issue"):
            step = "issue"
        elif not attempted("dns-accepted"):
            return "reconcile"
        elif not attempted("continue"):
            step = "continue"
        else:
            time.sleep(10)
            continue
        authorize()
        try:
            result = engine.run(cfg, directory, step, f"{step}:{domain}:{address}")
        except engine.CutoverError as exc:
            if str(exc) not in {"challenge_pending", "unexpected_challenge"}:
                raise
        except Exception as exc:
            # DNS resolvers may negatively cache TXT during publication. Only
            # retry the read if continuation has not reached its write marker.
            import dns.exception

            if (
                not isinstance(exc, dns.exception.DNSException)
                or step != "continue"
                or attempted("continue")
            ):
                raise
        else:
            if result["state"] == "issuance_unverified":
                return "reconcile"
        time.sleep(10)


def run_cutover(request: dict, *, plan_only: bool) -> dict:
    """One local entrypoint for CLI and the Heyasa runner. No grant in a prompt."""
    import ipaddress
    import json
    import socket

    from cotutorial.auth import config_dir

    out = {
        "matched_template": "plesk-domain-dns-tls",
        "selected_uri": _CUTOVER_URI,
        "negated": request.get("state") == "negated",
        "execution_allowed": False,
        "slots": {},
        "steps": [],
        "risk_score": 3,
        "decision_source": "local-deterministic",
    }
    if "state" in request:
        return dict(out, state=request["state"])
    domain, panel = request["domain"], request["panel"]
    scope = (
        "inspect" if request["inspect"] else "dns-www-tls" if request["tls"] else "dns"
    )
    names = [f"ns{i}.{domain}" for i in (1, 2)]
    out["slots"] = {
        "domain": domain,
        "registrar": "premium.pl",
        "panel": panel,
        "ns": names,
        "scope": scope,
    }
    if not request["inspect"]:
        out["steps"] = ["TellMesh", "Plesk DNS", "premium.pl", "glue", "NS"]
    out["steps"].append("DNS .pl")
    if request["tls"]:
        out["steps"].extend(["TLS", "HTTPS"])
    out["selected_uri"] = f"{_CUTOVER_URI}/{domain}/{panel}/{scope}"
    base = config_dir()
    try:
        profile = json.loads((base / "dns-cutover.json").read_text())
        address = str(ipaddress.IPv4Address(profile["address"]))
        if (
            profile["panel"] != panel
            or not ipaddress.IPv4Address(address).is_global
            or ipaddress.IPv4Address(address).is_multicast
            or not all(
                isinstance(profile[key], str) and profile[key]
                for key in ("entry", "vm", "adapter")
            )
            or (
                profile.get("cdp_port") is not None
                and (
                    type(profile["cdp_port"]) is not int
                    or not 1 <= profile["cdp_port"] <= 65535
                )
            )
        ):
            raise ValueError
        out["slots"]["address"] = address
        out["selected_uri"] += "/" + address
    except (OSError, KeyError, ValueError, TypeError):
        return dict(out, state="plan" if plan_only else "profile_required")
    if plan_only:
        return dict(out, state="plan")
    try:
        expiry = 0
        if not request["inspect"]:
            token = os.environ.get("COTUTORIAL_DNS_GRANT", "").strip()
            grant_path = base / "dns-grants" / (domain + ".tmrcpt")
            if (
                not token
                and grant_path.is_file()
                and grant_path.stat().st_size <= 16384
            ):
                token = grant_path.read_text(encoding="utf-8").strip()
            expiry = _cutover_grant(out["selected_uri"], token)
            out["execution_allowed"] = True

        def authorize():
            if request["inspect"] or time.time() >= expiry:
                raise AttachError("grant_required")

        engine = _cutover_adapter(profile["adapter"])
        engine.domains_valid(domain, address)
        if set(socket.gethostbyname_ex(panel)[2]) != {address}:
            return dict(out, state="panel_address_mismatch")
        cfg = {
            "domain": domain,
            "panel": panel,
            "address": address,
            "target": names,
            "original": list(engine.OLD_NS),
            "challenge": "dns",
            "entry": profile["entry"],
            "tls": [domain, "www." + domain],
            "vm": profile["vm"],
            "cdp_port": profile.get("cdp_port"),
        }
        directory = base / "runs" / "dns-cutover" / domain
        if not request["inspect"]:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            state = _cutover_steps(
                engine, cfg, directory, request, authorize, time.monotonic() + 1200, out
            )
        except engine.CutoverError as exc:
            # Only the pinned adapter's fixed public codes may leave this process.
            state = str(exc) if re.fullmatch("[a-z_]{3,48}", str(exc)) else "unverified"
        return dict(out, state=state)
    except FileExistsError:
        return dict(out, state="reconcile")
    except AttachError as exc:
        code = str(exc)
        if code == "grant_required":
            out["execution_allowed"] = False
        return dict(
            out,
            state=code
            if code
            in {
                "dns_timeout",
                "adapter_unavailable",
                "adapter_mismatch",
                "grant_required",
            }
            else "browser_unavailable",
        )
    except ImportError:
        return dict(out, state="dependency_missing")
    except Exception:  # noqa: BLE001 - drivers and API errors can include credentials
        return dict(out, state="unverified")
