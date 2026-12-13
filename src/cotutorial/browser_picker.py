"""Interactive and programmatic multi-browser + top-10 recent tabs picker for Twinerd & TellMesh."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial.secret_relay import (
    build_browser_clone_plan,
    execute_browser_clone_snapshot,
    list_recent_browser_tabs,
)
from cotutorial.twinerd_bridge import discover_twinerd_targets, launch_vm_browser_with_cdp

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


def open_selected_tab_in_twinerd(
    *,
    browser: str,
    url: str,
    vm: str = "default",
    display: Optional[str] = None,
    cdp_port: int = 9224,
    clone_domain: bool = False,
    execute: bool = False,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Open a selected tab URL in Twinerd Chrome CDP (with optional domain clone)."""
    safe_url = validate_open_tab_url(url)
    domain = urllib.parse.urlparse(safe_url).hostname or ""
    norm_browser = (browser or "auto").strip().lower()
    if norm_browser == "all":
        norm_browser = "auto"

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

    launch_res = launch_vm_browser_with_cdp(
        vm=vm,
        url=safe_url,
        cdp_port=cdp_port,
        display=display,
        execute=execute,
    )
    targets = discover_twinerd_targets().get("targets") or []
    novnc_url = None
    for t in targets:
        if t.get("target_id") == vm and t.get("novnc_url"):
            novnc_url = str(t["novnc_url"])
            break
    if novnc_url is None and targets and targets[0].get("novnc_url"):
        novnc_url = str(targets[0]["novnc_url"])

    return {
        "schema": "cotutorial.browser-tab-open/v1",
        "browser": norm_browser,
        "url": safe_url,
        "domain": domain,
        "vm_name": vm,
        "execute": bool(execute),
        "novnc_url": novnc_url,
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
