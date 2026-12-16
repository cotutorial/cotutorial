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
                height=min(rows - 1, 80),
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
    try:
        from curllm_core.cdp import CDPError, open_browser
    except ImportError:
        raise AttachError(
            "Install curllm with curllm_core.cdp and Playwright in the cotutorial environment."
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
            tab = stack.enter_context(
                open_browser(
                    tab_url,
                    cdp_port=port,
                    target_id=target_id,
                    display=display if port is None else None,
                )
            )
            if port is not None and not endpoint:
                _match_display(tab, display)
        except CDPError as exc:
            raise AttachError(str(exc)) from None
        except AttachError:
            raise
        except Exception:  # noqa: BLE001 - redact driver and vault diagnostics at the boundary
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
            raise AttachError("Only explicit account identifiers can use Lockerless fill")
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
