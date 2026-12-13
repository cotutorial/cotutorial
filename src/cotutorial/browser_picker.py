"""Interactive and programmatic multi-browser + top-10 recent tabs picker for Twinerd & TellMesh."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial.secret_relay import (
    build_browser_clone_plan,
    execute_browser_clone_snapshot,
    list_recent_browser_tabs,
)
from cotutorial.twinerd_bridge import discover_twinerd_targets

TELLMESH_TWINERD_CONNECT_URL = (
    "https://tellmesh.com/login/connect.html?portal=user-cotutorial-com&scope=resources&ttl=7d&group=twinerd"
)


def validate_open_tab_url(url: str) -> str:
    """Validate that a selected tab URL is an HTTP(S) URL with a non-empty host."""
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Tab URL must be http(s) with a valid host, got: {url!r}")
    return cleaned


def _tabs_for_browser(snapshot: Dict[str, Any], browser: str) -> List[Dict[str, Any]]:
    norm = (browser or "all").strip().lower()
    if norm == "all":
        return list(snapshot.get("tabs") or [])
    if norm == "auto":
        sel = str(snapshot.get("selected_browser") or "").strip().lower()
        if sel and sel in (snapshot.get("tabs_by_browser") or {}):
            return list((snapshot.get("tabs_by_browser") or {}).get(sel) or [])
        return list(snapshot.get("tabs") or [])
    by_browser = snapshot.get("tabs_by_browser") or {}
    if norm in by_browser:
        return list(by_browser[norm] or [])
    return [t for t in (snapshot.get("tabs") or []) if str(t.get("browser") or "").lower() == norm]


def format_browser_tab_menu(snapshot: Dict[str, Any], *, browser: Optional[str] = None) -> str:
    """Render a concise numbered summary of detected browsers and recent tabs."""
    lines: List[str] = []
    browsers = snapshot.get("browsers") or []
    if browsers:
        summary = ", ".join(f"{b['browser']} ({b.get('tab_count', 0)})" for b in browsers)
        lines.append(f"Browsers: {summary}")
    tabs = _tabs_for_browser(snapshot, browser or str(snapshot.get("browser_filter") or "all"))
    if not tabs:
        lines.append("No recent HTTP(S) tabs detected.")
        return "\n".join(lines)
    lines.append(f"Recent tabs ({len(tabs)}):")
    for idx, tab in enumerate(tabs, 1):
        title = str(tab.get("title") or "").strip()
        label = f"{title} — {tab['url']}" if title else str(tab["url"])
        src = "history" if tab.get("source") == "history" else "open"
        lines.append(f"  {idx:2d}. [{tab['browser']}/{src}] {label}")
    return "\n".join(lines)


def select_browser_and_tab(
    snapshot: Dict[str, Any],
    *,
    browser: Optional[str] = None,
    tab_index: Optional[int] = None,
    url: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve the chosen browser and 1-based tab entry (or explicit HTTP(S) URL)."""
    browsers = snapshot.get("browsers") or []
    known = {str(b["browser"]).lower() for b in browsers}
    chosen_browser = (browser or snapshot.get("browser_filter") or "all").strip().lower() or "all"
    if chosen_browser not in ("all", "auto") and known and chosen_browser not in known:
        raise ValueError(f"Browser {chosen_browser!r} was not detected; available: {', '.join(sorted(known))}")

    if url is not None and str(url).strip():
        safe_url = validate_open_tab_url(url)
        domain = urllib.parse.urlparse(safe_url).hostname or ""
        return {
            "browser": chosen_browser,
            "url": safe_url,
            "domain": domain,
            "title": "",
            "index": None,
            "source": "explicit_url",
        }

    tabs = _tabs_for_browser(snapshot, chosen_browser)
    if not tabs:
        raise ValueError(f"No tabs available for browser {chosen_browser!r}.")
    idx = 1 if tab_index is None else int(tab_index)
    if idx < 1 or idx > len(tabs):
        raise ValueError(f"Tab index {idx} out of range (1..{len(tabs)}).")
    chosen = tabs[idx - 1]
    safe_url = validate_open_tab_url(str(chosen.get("url") or ""))
    return {
        "browser": str(chosen.get("browser") or chosen_browser),
        "url": safe_url,
        "domain": str(chosen.get("domain") or urllib.parse.urlparse(safe_url).hostname or ""),
        "title": str(chosen.get("title") or ""),
        "index": idx,
        "source": str(chosen.get("source") or "open_tab"),
    }


def interactive_pick_browser_and_tab(
    *,
    home: Optional[Path] = None,
    limit: int = 10,
    browser: Optional[str] = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], Any] = print,
) -> Dict[str, Any]:
    """Prompt the user to pick a browser and one of up to `limit` most-recent tabs."""
    snapshot = list_recent_browser_tabs(browser="all", home=home, limit=limit)
    browsers_with_tabs = [b for b in (snapshot.get("browsers") or []) if int(b.get("tab_count") or 0) > 0]
    chosen_browser = (browser or "").strip().lower()

    if not chosen_browser:
        if len(browsers_with_tabs) > 1:
            output_fn("Wybierz przeglądarkę:")
            output_fn(f"  0. all (top {snapshot['limit']} ze wszystkich)")
            for i, row in enumerate(browsers_with_tabs, 1):
                output_fn(f"  {i}. {row['browser']} ({row['tab_count']} zakładek)")
            raw_b = input_fn("Przeglądarka [0]: ").strip().lower()
            if not raw_b or raw_b in ("0", "all"):
                chosen_browser = "all"
            elif raw_b.isdigit():
                pos = int(raw_b)
                if pos < 1 or pos > len(browsers_with_tabs):
                    raise ValueError(f"Browser choice {pos} out of range (0..{len(browsers_with_tabs)}).")
                chosen_browser = str(browsers_with_tabs[pos - 1]["browser"])
            else:
                chosen_browser = raw_b
        elif len(browsers_with_tabs) == 1:
            chosen_browser = str(browsers_with_tabs[0]["browser"])
        else:
            chosen_browser = "all"

    tabs = _tabs_for_browser(snapshot, chosen_browser)
    if not tabs:
        raise ValueError(f"No tabs available for browser {chosen_browser!r}.")

    output_fn(format_browser_tab_menu(snapshot, browser=chosen_browser))
    raw_t = input_fn(f"Wybierz zakładkę [1-{len(tabs)}, Enter=1]: ").strip()
    tab_idx = 1 if not raw_t else int(raw_t)
    return select_browser_and_tab(snapshot, browser=chosen_browser, tab_index=tab_idx)


_XVN_DISPLAY_RE = re.compile(r"\b(?:Xtigervnc|Xvnc)\s+(:\d+)\b")
_RFB_PORT_RE = re.compile(r"-rfbport(?:=|\s+)(\d+)")
_GEOMETRY_RE = re.compile(r"-geometry(?:=|\s+)(\d+x\d+)")
_BRIDGE_RE = re.compile(r"twinerd-bridge.*?--listen\s+(?:127\.0\.0\.1:)?(\d+)\s+--target\s+(?:127\.0\.0\.1:)?(\d+)")
_WEBSOCKIFY_RE = re.compile(r"websockify.*?--web\s+\S+\s+(\d+)\s+(?:127\.0\.0\.1:)?(\d+)")
_PREFERRED_NOVNC_WS_PORTS = {6098: 0, 32869: 1, 52373: 2}


def discover_live_novnc_displays(ps_output: Optional[str] = None) -> List[Dict[str, Any]]:
    """Map running Xtigervnc/Xvnc displays to live twinerd-bridge/websockify noVNC ports."""
    if ps_output is None:
        try:
            ps_output = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True, timeout=5, check=False).stdout
        except (OSError, subprocess.SubprocessError):
            ps_output = ""

    vnc_by_rfb: Dict[int, Dict[str, Any]] = {}
    bridges_by_rfb: Dict[int, int] = {}
    for raw_line in (ps_output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_vnc = _XVN_DISPLAY_RE.search(line)
        if m_vnc:
            m_rfb = _RFB_PORT_RE.search(line)
            if m_rfb:
                rfb_port = int(m_rfb.group(1))
                m_geo = _GEOMETRY_RE.search(line)
                vnc_by_rfb[rfb_port] = {
                    "display": m_vnc.group(1),
                    "rfb_port": rfb_port,
                    "geometry": m_geo.group(1) if m_geo else "1024x768",
                }
            continue
        m_br = _BRIDGE_RE.search(line) or _WEBSOCKIFY_RE.search(line)
        if m_br:
            bridges_by_rfb[int(m_br.group(2))] = int(m_br.group(1))

    entries: List[Dict[str, Any]] = []
    seen_displays: set[str] = set()
    for rfb_port, info in vnc_by_rfb.items():
        ws_port = bridges_by_rfb.get(rfb_port)
        if ws_port is None or info["display"] in seen_displays:
            continue
        seen_displays.add(info["display"])
        entries.append(
            {
                "display": info["display"],
                "ws_port": ws_port,
                "rfb_port": rfb_port,
                "geometry": info["geometry"],
                "novnc_url": f"http://127.0.0.1:{ws_port}/vnc.html?autoconnect=true&resize=scale",
            }
        )

    def _rank(item: Dict[str, Any]) -> tuple[int, int]:
        ws = int(item["ws_port"])
        disp_num = int(str(item["display"]).lstrip(":") or "9999")
        pref = _PREFERRED_NOVNC_WS_PORTS.get(ws, 10 + (0 if disp_num < 120 else 1000))
        return (pref, disp_num)

    entries.sort(key=_rank)
    return entries


def resolve_live_twinerd_display(
    *,
    display: Optional[str] = None,
    novnc_url: Optional[str] = None,
    vm: str = "default",
    ps_output: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve the active Twinerd X11 display and noVNC URL without spawning throwaway VMs."""
    live = discover_live_novnc_displays(ps_output=ps_output)
    clean_url = (novnc_url or "").strip() or None
    clean_display = (display or "").strip() or None

    if clean_url:
        parsed_port = urllib.parse.urlparse(clean_url).port
        if parsed_port is not None:
            for item in live:
                if int(item["ws_port"]) == int(parsed_port):
                    return {**item, "novnc_url": clean_url}

    if clean_display:
        for item in live:
            if item["display"] == clean_display:
                return {**item, "novnc_url": clean_url or item["novnc_url"]}
        return {"display": clean_display, "ws_port": None, "rfb_port": None, "geometry": "1024x768", "novnc_url": clean_url}

    if live:
        return dict(live[0])

    targets = discover_twinerd_targets().get("targets") or []
    for t in targets:
        if t.get("target_id") == vm or t.get("display"):
            return {
                "display": str(t.get("display") or ":100"),
                "ws_port": urllib.parse.urlparse(str(t.get("novnc_url") or "")).port,
                "rfb_port": None,
                "geometry": str(t.get("resolution") or "1024x768"),
                "novnc_url": str(t.get("novnc_url") or "") or None,
            }
    return {"display": ":100", "ws_port": None, "rfb_port": None, "geometry": "1024x768", "novnc_url": clean_url}


def _build_x11_chrome_env(display: str) -> Dict[str, str]:
    """Build subprocess env bound strictly to the target X11 display without Wayland/Xauthority leaks."""
    env = dict(os.environ)
    env["DISPLAY"] = display
    env["XDG_SESSION_TYPE"] = "x11"
    for key in ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY"):
        env.pop(key, None)
    return env


def _resolve_chrome_bin() -> str:
    for cand in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(cand)
        if found:
            return found
    return "/usr/bin/google-chrome"


def _find_free_loopback_port(start_port: int, *, span: int = 20) -> int:
    for candidate in range(int(start_port), int(start_port) + span):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", candidate)) != 0:
                return candidate
    return int(start_port)


def _cdp_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=0.4) as resp:
            return int(getattr(resp, "status", 200)) == 200
    except Exception:
        return False


def _launch_chrome_on_x11_display(
    *,
    url: str,
    display: str,
    profile_dir: Path,
    cdp_port: int = 9224,
    geometry: str = "1024x768",
    execute: bool = False,
) -> Dict[str, Any]:
    """Plan or launch X11 Chrome directly inside the Twinerd Xtigervnc display."""
    m_geo = re.fullmatch(r"(\d+)x(\d+)", str(geometry or "1024x768"))
    width, height = (m_geo.group(1), m_geo.group(2)) if m_geo else ("1024", "768")
    chrome_bin = _resolve_chrome_bin()
    eff_port = int(cdp_port)

    def _build_argv(port_val: int) -> List[str]:
        return [
            chrome_bin,
            "--ozone-platform=x11",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-position=0,0",
            f"--window-size={width},{height}",
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={int(port_val)}",
            "--remote-debugging-address=127.0.0.1",
            "--new-window",
            url,
        ]

    if not execute:
        return {
            "schema": "cotutorial.vm-browser-cdp/v1",
            "status": "planned",
            "display": display,
            "cdp_port": eff_port,
            "cdp_url": f"http://127.0.0.1:{eff_port}",
            "profile_dir": str(profile_dir),
            "command": shlex.join(_build_argv(eff_port)),
            "requested_url": url,
        }

    # Reuse already-live Chrome owning this display profile + CDP port by opening a new tab.
    if os.path.lexists(profile_dir / "SingletonLock") and _cdp_answers(eff_port):
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{eff_port}/json/new?{urllib.parse.quote(url, safe='')}",
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if int(getattr(resp, "status", 200)) == 200:
                    return {
                        "schema": "cotutorial.vm-browser-cdp/v1",
                        "status": "ready",
                        "launched_via": "cdp_new_tab",
                        "display": display,
                        "cdp_port": eff_port,
                        "cdp_url": f"http://127.0.0.1:{eff_port}",
                        "profile_dir": str(profile_dir),
                        "command": f"PUT http://127.0.0.1:{eff_port}/json/new",
                        "requested_url": url,
                    }
        except Exception:
            pass

    if _cdp_answers(eff_port):
        eff_port = _find_free_loopback_port(eff_port + 1)

    profile_dir.mkdir(parents=True, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort"):
        try:
            (profile_dir / lock_name).unlink(missing_ok=True)
        except OSError:
            pass

    argv = _build_argv(eff_port)
    subprocess.Popen(
        argv,
        env=_build_x11_chrome_env(display),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    ready = False
    deadline = time.time() + 5.0
    origin = f"{urllib.parse.urlparse(url).scheme}://{urllib.parse.urlparse(url).netloc}"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{eff_port}/json/list", timeout=0.6) as resp:
                targets = json.loads(resp.read().decode("utf-8", errors="ignore"))
                urls = [str(t.get("url") or "") for t in targets if isinstance(t, dict)]
                if any(u.startswith(origin) for u in urls):
                    ready = True
                    break
        except Exception:
            pass
        time.sleep(0.25)

    return {
        "schema": "cotutorial.vm-browser-cdp/v1",
        "status": "ready" if ready else "launched_cdp_pending",
        "launched_via": "x11_subprocess",
        "display": display,
        "cdp_port": eff_port,
        "cdp_url": f"http://127.0.0.1:{eff_port}",
        "profile_dir": str(profile_dir),
        "command": shlex.join(argv),
        "requested_url": url,
    }


def open_selected_tab_in_twinerd(
    *,
    browser: str,
    url: str,
    vm: str = "default",
    display: Optional[str] = None,
    novnc_url: Optional[str] = None,
    cdp_port: int = 9224,
    clone_domain: bool = False,
    execute: bool = False,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Open a selected tab URL in Twinerd X11 Chrome CDP matched to the active noVNC display."""
    safe_url = validate_open_tab_url(url)
    domain = urllib.parse.urlparse(safe_url).hostname or ""
    norm_browser = (browser or "auto").strip().lower()
    if norm_browser == "all":
        norm_browser = "auto"

    resolved = resolve_live_twinerd_display(display=display, novnc_url=novnc_url, vm=vm)
    resolved_display = str(resolved.get("display") or ":100")
    resolved_novnc = resolved.get("novnc_url")
    resolved_geom = str(resolved.get("geometry") or "1024x768")
    disp_num = resolved_display.lstrip(":") or "100"
    base_home = (home or Path.home()).resolve()
    profile_dir = base_home / ".local" / "share" / "twinerd" / "vms" / vm / "home" / f"picker-display-{disp_num}"

    clone_plan = None
    clone_exec = None
    if clone_domain:
        clone_plan = build_browser_clone_plan(
            browser=norm_browser,
            vm_name=vm,
            domains=[domain] if domain else None,
            home=home,
        )
        if execute:
            selected_b = str(clone_plan.get("selected_browser") or norm_browser)
            clone_exec = execute_browser_clone_snapshot(selected_b, vm, home=home)

    launch_res = _launch_chrome_on_x11_display(
        url=safe_url,
        display=resolved_display,
        profile_dir=profile_dir,
        cdp_port=cdp_port,
        geometry=resolved_geom,
        execute=execute,
    )

    return {
        "schema": "cotutorial.browser-tab-open/v1",
        "browser": norm_browser,
        "url": safe_url,
        "domain": domain,
        "vm_name": vm,
        "display": resolved_display,
        "cdp_url": launch_res.get("cdp_url"),
        "execute": bool(execute),
        "novnc_url": resolved_novnc,
        "tellmesh_connect_url": TELLMESH_TWINERD_CONNECT_URL,
        "clone_plan": clone_plan,
        "clone_execution": clone_exec,
        "launch": launch_res,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m cotutorial.browser_picker",
        description="List and open one of the 10 most recent tabs across Firefox/Chrome/Chromium/Brave in Twinerd.",
    )
    parser.add_argument("--browser", choices=("all", "auto", "firefox", "chrome", "chromium", "brave"), default=None)
    parser.add_argument("--tab", type=int, default=None, help="1-based index of the tab to select")
    parser.add_argument("--url", default=None, help="Explicit HTTP(S) URL override instead of --tab")
    parser.add_argument("--limit", type=int, default=10, help="Maximum recent tabs per view (1-50, default 10)")
    parser.add_argument("--list-only", action="store_true", help="List detected browsers and top tabs, then exit")
    parser.add_argument("--vm", default="default", help="Twinerd target/VM name (default: default)")
    parser.add_argument("--display", default=None, help="Override X display for Twinerd browser launch (e.g. :100)")
    parser.add_argument("--novnc-url", default=None, help="Bind browser launch to the X11 display behind this noVNC URL")
    parser.add_argument("--cdp-port", type=int, default=9224, help="Chrome CDP port in Twinerd (default: 9224)")
    parser.add_argument("--clone-domain", action="store_true", help="Build (and if --execute, snapshot) domain clone")
    parser.add_argument("--execute", action="store_true", help="Launch selected URL in Twinerd browser")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.list_only:
            snapshot = list_recent_browser_tabs(browser=args.browser or "all", limit=args.limit)
            if args.json:
                print(json.dumps(snapshot, indent=2, ensure_ascii=False))
            else:
                print(format_browser_tab_menu(snapshot))
            return 0

        if args.url is not None or args.tab is not None:
            snapshot = list_recent_browser_tabs(browser=args.browser or "all", limit=args.limit)
            selection = select_browser_and_tab(
                snapshot,
                browser=args.browser or "all",
                tab_index=args.tab,
                url=args.url,
            )
        else:
            selection = interactive_pick_browser_and_tab(limit=args.limit, browser=args.browser)

        result = open_selected_tab_in_twinerd(
            browser=selection["browser"],
            url=selection["url"],
            vm=args.vm,
            display=args.display,
            novnc_url=args.novnc_url,
            cdp_port=args.cdp_port,
            clone_domain=bool(args.clone_domain),
            execute=bool(args.execute),
        )
        result["selection"] = selection
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(f"Selected: [{selection['browser']}] {selection['url']}")
            print(f"Launch status: {result['launch'].get('status')} | cmd: {result['launch'].get('command')}")
            if result.get("novnc_url"):
                print(f"noVNC: !{result['novnc_url']}")
            print(f"TellMesh: !{result['tellmesh_connect_url']}")
        return 0
    except ValueError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
