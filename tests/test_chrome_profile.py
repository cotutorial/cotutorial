"""A profile with a live Chrome is reused or refused, never opened a second time (issue #258)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import pytest

from cotutorial import browser_picker, chrome_profile, twinerd_bridge
from cotutorial.chrome_profile import ProfileInUseError, clear_stale_locks, live_cdp_port, profile_owners
from cotutorial.twinerd_executor import bind_scoped_tab_session, execute_twinerd_step


class FakeProc:
    """A /proc tree with Chrome processes and the sockets they listen on."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "net").mkdir(parents=True)
        self.rows = ["  sl  local_address rem_address   st"]
        self.write()

    def write(self) -> None:
        (self.root / "net" / "tcp").write_text("\n".join(self.rows) + "\n", encoding="ascii")

    def chrome(self, pid: int, profile: Path, port: Optional[int], *, listens: bool = True, extra: str = "", sep: str = " ") -> None:
        args = ["/opt/google/chrome/chrome", "--no-first-run", f"--user-data-dir={profile}"]
        args += [f"--remote-debugging-port={port}"] if port else []
        args += [extra] if extra else []
        fds = self.root / str(pid) / "fd"
        fds.mkdir(parents=True)
        (self.root / str(pid) / "cmdline").write_bytes(sep.join(args).encode())
        if port and listens:
            os.symlink(f"socket:[{pid}]", fds / "7")
            self.rows.append(f"   0: 0100007F:{port:04X} 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000 0 {pid} 1")
            self.write()


@pytest.fixture()
def proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeProc:
    fake = FakeProc(tmp_path / "proc")
    monkeypatch.setattr(chrome_profile, "PROC_ROOT", fake.root)
    monkeypatch.setattr(chrome_profile, "cdp_answers", lambda port: True)
    return fake


@pytest.fixture()
def profile(tmp_path: Path) -> Path:
    path = tmp_path / "picker-display-98"
    path.mkdir()
    os.symlink("host-101", path / "SingletonLock")
    return path


@pytest.mark.parametrize("sep", [" ", "\0"])
def test_owner_is_found_without_devtools_active_port(proc: FakeProc, profile: Path, sep: str) -> None:
    proc.chrome(101, profile, 9224, sep=sep)
    proc.chrome(102, profile, 9224, extra="--type=renderer", sep=sep)
    proc.chrome(103, profile.with_name("picker-display-981"), 9300, sep=sep)
    assert profile_owners(profile) == {101: 9224}
    assert live_cdp_port(profile, preferred=9224) == 9224


def test_requested_port_wins_among_several_owners(proc: FakeProc, profile: Path) -> None:
    proc.chrome(101, profile, 9224)
    proc.chrome(102, profile, 9225)
    assert live_cdp_port(profile, preferred=9225, require=True) == 9225
    assert live_cdp_port(profile, preferred=9999) == 9224


def test_explicit_port_is_never_swapped_silently(proc: FakeProc, profile: Path) -> None:
    proc.chrome(101, profile, 9224)
    with pytest.raises(ProfileInUseError, match="already open on CDP port 9224, not 9229"):
        live_cdp_port(profile, preferred=9229, require=True)


def test_port_served_by_another_profile_is_not_reused(proc: FakeProc, profile: Path) -> None:
    proc.chrome(101, profile, 9225, listens=False)
    proc.chrome(202, profile.with_name("other"), 9225)
    with pytest.raises(ProfileInUseError, match="PID 101"):
        live_cdp_port(profile, preferred=9225, wait=0)


def test_locks_go_only_when_the_owner_is_gone(proc: FakeProc, profile: Path) -> None:
    clear_stale_locks(profile)
    assert not os.path.lexists(profile / "SingletonLock")
    os.symlink("host-101", profile / "SingletonLock")
    proc.chrome(101, profile, None)
    with pytest.raises(ProfileInUseError):
        clear_stale_locks(profile)
    assert os.path.lexists(profile / "SingletonLock")


def _launch(profile: Path, port: int, **kwargs: Any) -> dict:
    return browser_picker._launch_chrome_on_x11_display(
        url="https://apk.heyasa.com/", display=":98", profile_dir=profile, cdp_port=port, execute=True, **kwargs
    )


def test_launch_opens_a_tab_in_the_live_browser(proc: FakeProc, profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proc.chrome(101, profile, 9224)
    opened: list[str] = []

    class _Reply:
        def __enter__(self) -> "_Reply":
            return self

        def __exit__(self, *_: Any) -> None:
            return None

    monkeypatch.setattr(browser_picker.urllib.request, "urlopen", lambda req, timeout: opened.append(req.full_url) or _Reply())
    monkeypatch.setattr(browser_picker.subprocess, "Popen", lambda *a, **k: pytest.fail("second Chrome on a live profile"))
    res = _launch(profile, 9224)
    assert (res["cdp_port"], res["launched_via"]) == (9224, "cdp_new_tab")
    assert opened and opened[0].startswith("http://127.0.0.1:9224/json/new?")
    assert os.path.lexists(profile / "SingletonLock")

    def _refuse(req: Any, timeout: float) -> Any:
        raise OSError("closed")

    monkeypatch.setattr(browser_picker.urllib.request, "urlopen", _refuse)
    with pytest.raises(ProfileInUseError, match="did not open a tab"):
        _launch(profile, 9224)


def test_launch_refuses_an_explicit_port_taken_by_a_stranger(proc: FakeProc, profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_picker, "_find_free_loopback_port", lambda port: port + 1)
    monkeypatch.setattr(browser_picker.subprocess, "Popen", lambda *a, **k: pytest.fail("launched on another port"))
    with pytest.raises(ProfileInUseError, match="CDP port 9224 is taken"):
        _launch(profile, 9224, require_port=True)


def test_vm_launch_keeps_the_lock_of_a_live_browser(proc: FakeProc, profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proc.chrome(101, profile, 9224)
    monkeypatch.setattr(twinerd_bridge, "_resolve_vm_target_meta", lambda vm, display: (":98", "", ""))
    monkeypatch.setattr(twinerd_bridge.subprocess, "Popen", lambda *a, **k: pytest.fail("second Chrome on a live profile"))
    with pytest.raises(ProfileInUseError, match="already open on CDP port 9224"):
        twinerd_bridge.launch_vm_browser_with_cdp(vm="vm-x", snapshot_dir=str(profile), cdp_port=9222, execute=True)
    assert os.path.lexists(profile / "SingletonLock")


def _bind(port: int, launch: dict) -> tuple[Any, dict]:
    seen: dict = {}

    def _open(**kwargs: Any) -> dict:
        seen.update(kwargs)
        return {"display": ":98", "launch": launch}

    target = {"id": "T", "type": "page", "url": "https://apk.heyasa.com/", "webSocketDebuggerUrl": "ws://127.0.0.1/T"}
    return bind_scoped_tab_session(tab_url=target["url"], cdp_port=port, opener=_open, target_lister=lambda _p: [target]), seen


def test_step_message_names_the_port_and_a_browser_left_open() -> None:
    from cotutorial.models import TutorialStep
    from cotutorial.twinerd_executor import encode_twinerd_action_command

    step = TutorialStep(id="s", title="s", description="s", actor="machine", kind="write",
                        bang_commands=[encode_twinerd_action_command({"action": "wait", "seconds": 0})])

    def _cdp(ws_url: str, action: dict, **_: Any) -> dict:
        return {"action": action["action"], "status": "passed"}

    started, seen = _bind(9224, {"cdp_port": 9224, "pid": 4242})
    assert seen["require_port"] is True
    result = execute_twinerd_step(step, session=started, cdp_runner=_cdp)
    assert "CDP 9224" in result["message"] and "PID 4242" in result["message"]

    reused, seen = _bind(0, {"cdp_port": 9225})
    assert seen["require_port"] is False
    result = execute_twinerd_step(step, session=reused, cdp_runner=_cdp)
    assert "CDP 9225" in result["message"] and "stays open" not in result["message"]
