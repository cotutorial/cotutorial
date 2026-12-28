"""Twinerd desktop admission and browser reads for Google billing."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

from . import google_pay_dom as dom
from .google_pay_rows import digest
from .twinerd_bridge import _require_target, _target_display


class StopScan(Exception):
    """Fixed status only. Do not include rendered text or URLs in errors."""


def twinerd_env():
    # A narrow terminal truncates ps output in Twinerd live target discovery.
    return {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}


def desktop(vm: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", vm):
        raise StopScan("invalid_target")
    try:
        run = subprocess.run(
            ["twinerd", "targets", "--json"],
            env=twinerd_env(),
            capture_output=True,
            text=True,
            timeout=12,
            check=True,
        )
        inventory = json.loads(run.stdout)
        target = _require_target(inventory["targets"], vm)
        display = _target_display(target)
        if not inventory.get("ok") or target.get("attached") is not True:
            raise StopScan("target_unavailable")
        if target.get("lock_holder"):
            raise StopScan("target_busy")
        if (
            not re.fullmatch(r":[1-9]\d*", display)
            or display == os.getenv("DISPLAY", "").split(".")[0]
        ):
            raise StopScan("unsafe_display")
        return display
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        raise StopScan("target_unavailable") from exc


def profile(vm: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", vm):
        raise StopScan("invalid_target")
    path = Path.home() / ".config" / "cotutorial" / "google-pay"
    for folder in (path, path / vm, path / vm / "browser"):
        if folder.is_symlink():
            raise StopScan("unsafe_profile")
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        stat = folder.stat()
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise StopScan("unsafe_profile")
    return path / vm / "browser"


def prepare(vm: str) -> tuple[str, Path, str]:
    display = desktop(vm)
    folder = profile(vm)
    if os.path.lexists(folder / "SingletonLock"):
        raise StopScan("close_twinerd_browser")
    binary = shutil.which("google-chrome") or shutil.which("chromium")
    if not binary:
        raise StopScan("browser_required")
    return display, folder, binary


def login(vm: str) -> None:
    _, folder, binary = prepare(vm)
    run = subprocess.run(
        [
            "twinerd",
            "launch",
            "--target",
            vm,
            "--json",
            "--",
            binary,
            "--ozone-platform=x11",
            "--no-default-browser-check",
            "--no-first-run",
            f"--user-data-dir={folder}",
            dom.URLS["payments"],
        ],
        check=True,
        timeout=20,
        env=twinerd_env(),
        text=True,
        capture_output=True,
    )
    data = json.loads(run.stdout)
    if not data.get("ok") or data.get("target_id") != vm:
        raise StopScan("launch_failed")


@contextmanager
def browser(vm: str):
    display, folder, binary = prepare(vm)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise StopScan("playwright_required") from exc
    # A dedicated persistent profile. Do not inherit host Wayland or desktop fallbacks.
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "LANG",
            "USER",
            "XAUTHORITY",
            "XDG_RUNTIME_DIR",
            "TMPDIR",
        )
        if k in os.environ
    }
    # Chrome appends a random directory and SingletonSocket (AF_UNIX path limit).
    if len(os.fsencode(env.get("TMPDIR", ""))) > 60:
        runtime = Path(env.get("XDG_RUNTIME_DIR") or "/")
        if (
            runtime.is_absolute()
            and runtime.owner() == Path.home().owner()
            and not runtime.stat().st_mode & 0o077
        ):
            env["TMPDIR"] = str(runtime)
        else:
            raise StopScan("browser_runtime_path_too_long")
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(folder),
            headless=False,
            executable_path=binary,
            chromium_sandbox=True,
            args=["--ozone-platform=x11", "--no-default-browser-check"],
            env={**env, "DISPLAY": display},
            accept_downloads=False,
            service_workers="block",
        )
        try:
            yield ctx
        finally:
            ctx.close()


def guard(page, source: str, year: int, expected: str) -> None:
    url = page.url
    if urlsplit(url).hostname == "accounts.google.com":
        raise StopScan("login_required")
    if not dom.allowed(url, source):
        raise StopScan("unexpected_view")
    if source == "gmail":
        fragment = unquote_plus(urlsplit(url).fragment)
        query = unquote_plus(urlsplit(dom.url_for(source, year)).fragment)
        if fragment != query and not re.fullmatch(
            re.escape(query) + r"/p\d+", fragment
        ):
            raise StopScan("unexpected_search")
    identities = page.evaluate(dom.IDENTITY)
    if len(identities) != 1 or digest(identities[0].strip().lower()) != expected:
        raise StopScan("account_unverified")


def view(page, source: str, year: int, expected: str):
    """Wait for a stable, identifiable list, including Google payment center frames."""
    previous = None
    for _ in range(20):
        page.wait_for_timeout(450)
        try:
            guard(page, source, year, expected)
        except StopScan as exc:
            if str(exc) != "account_unverified":
                raise
            previous = "identity"
            continue
        choices = []
        for frame in page.frames:
            if not dom.allowed(frame.url, source, frame=frame != page.main_frame):
                continue
            args = {"source": source, "origin": "https://" + urlsplit(frame.url).netloc}
            value = frame.evaluate(dom.SNAPSHOT, args)
            if value and not value["busy"] and (value["rows"] or value["empty"]):
                choices.append((frame, args, value))
        if len(choices) > 1:
            raise StopScan("ambiguous_list")
        if not choices:
            previous = None
            continue
        frame, args, value = choices[0]
        if previous == value:
            guard(page, source, year, expected)
            return frame, args, value
        previous = value
    raise StopScan(
        "account_unverified" if previous == "identity" else "unrecognized_list"
    )


def pages(ctx, source: str, year: int, expected: str, limit: int):
    page = ctx.new_page()
    page.set_default_timeout(12000)
    try:
        response = page.goto(
            dom.url_for(source, year), wait_until="domcontentloaded", timeout=35000
        )
        if response and response.status >= 400:
            raise StopScan(
                "rate_limited" if response.status == 429 else "provider_error"
            )
        last = None
        movement = None
        for _ in range(limit):
            frame, args, value = view(page, source, year, expected)
            if last == value["rows"] and movement == "next":
                raise StopScan("pagination_stalled")
            if value["empty"] and last:
                raise StopScan("unexpected_empty")
            if value["rows"] != last:
                yield value["rows"]
            if value["end"] or value["empty"]:
                return
            last = value["rows"]
            guard(page, source, year, expected)
            movement = frame.evaluate(dom.ADVANCE, args)
            if movement == "end":
                return
            if movement in ("blocked", "unverified"):
                raise StopScan("pagination_unverified")
            if movement == "bottom":
                page.wait_for_timeout(1500)
                _, _, final = view(page, source, year, expected)
                if final["rows"] == last:
                    if final["end"]:
                        return
                    raise StopScan("visible_only")
            page.wait_for_timeout(750)
        raise StopScan("page_limit")
    finally:
        page.close()
