"""Find the Chrome processes that already use a profile directory, so a profile is never opened twice."""

from __future__ import annotations

import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Dict, Iterable, Optional, Set

PROC_ROOT = Path("/proc")
_LOCK_NAMES = ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort")
_PORT_FLAG = re.compile(r"\s--remote-debugging-port=(\d+)(?=\s|$)")


class ProfileInUseError(ValueError):
    """The profile or the requested CDP port belongs to a browser this call must not disturb."""


def cdp_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=0.4) as resp:
            return int(getattr(resp, "status", 200)) == 200
    except Exception:
        return False


def profile_owners(profile_dir: Path) -> Dict[int, Optional[int]]:
    """Return {pid: declared CDP port} for every local Chrome main process on `profile_dir`.

    The process list is the evidence, not `SingletonLock`: the lock names one owner only, and
    `DevToolsActivePort` can be missing while the browser is alive.
    """
    flag = re.compile(r"\s--user-data-dir=" + re.escape(str(profile_dir)) + r"/?(?=\s|$)")
    owners: Dict[int, Optional[int]] = {}
    for entry in PROC_ROOT.glob("[0-9]*"):
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        # Chrome rewrites its own command line with spaces, so arguments are matched in one string.
        line = raw.replace(b"\0", b" ").decode("utf-8", errors="replace").strip()
        program = os.path.basename(line.split(" ", 1)[0]).lower()
        if not program.startswith(("chrome", "chromium", "google-chrome")) or " --type=" in line or not flag.search(line):
            continue
        port = _PORT_FLAG.search(line)
        owners[int(entry.name)] = int(port.group(1)) if port else None
    return owners


def _listening_inodes(port: int) -> Set[str]:
    inodes: Set[str] = set()
    for name in ("tcp", "tcp6"):
        try:
            rows = (PROC_ROOT / "net" / name).read_text(encoding="ascii", errors="replace").splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            cols = row.split()
            if len(cols) > 9 and cols[3] == "0A" and int(cols[1].rsplit(":", 1)[1], 16) == int(port):
                inodes.add(f"socket:[{cols[9]}]")
    return inodes


def _served_by(pids: Iterable[int], port: int) -> bool:
    """Check that one of `pids` holds the listening socket: a declared port can belong to another browser."""
    inodes = _listening_inodes(port)
    if not inodes:
        return False
    for pid in pids:
        try:
            for fd in (PROC_ROOT / str(pid) / "fd").iterdir():
                try:
                    if os.readlink(fd) in inodes:
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def live_cdp_port(profile_dir: Path, *, preferred: int, require: bool = False, wait: float = 3.0) -> Optional[int]:
    """Return the CDP port of the Chrome that owns `profile_dir`, or None when no Chrome uses it.

    Raises `ProfileInUseError` when the owner cannot be reached over CDP, and with `require`
    when it can be reached only on a port other than `preferred`.
    """
    deadline = time.monotonic() + wait
    while True:
        owners = profile_owners(profile_dir)
        if not owners:
            return None
        ports = {port for port in owners.values() if port}
        try:
            ports.add(int((profile_dir / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[0]))
        except (OSError, IndexError, ValueError):
            pass
        ready = [port for port in sorted(ports, key=lambda p: (p != preferred, p)) if _served_by(owners, port) and cdp_answers(port)]
        if ready or time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    pids = ", ".join(str(pid) for pid in sorted(owners))
    if not ready:
        raise ProfileInUseError(
            f"Chrome (PID {pids}) already uses profile {profile_dir} without an answering CDP port; "
            "close it before opening this profile again."
        )
    if require and ready[0] != preferred:
        raise ProfileInUseError(
            f"Profile {profile_dir} is already open on CDP port {ready[0]}, not {preferred}; "
            f"use --cdp-port {ready[0]} or leave the port out."
        )
    return ready[0]


def clear_stale_locks(profile_dir: Path) -> None:
    """Remove Chrome lock files, but only when no local Chrome uses the profile."""
    owners = profile_owners(profile_dir)
    if owners:
        raise ProfileInUseError(f"Chrome (PID {', '.join(map(str, sorted(owners)))}) still uses profile {profile_dir}.")
    for name in _LOCK_NAMES:
        try:
            (profile_dir / name).unlink(missing_ok=True)
        except OSError:
            pass
