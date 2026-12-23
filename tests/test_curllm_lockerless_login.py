"""Unit tests for the grant-gated, origin-bound generic lockerless_login action in curllm_bridge."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cotutorial import curllm_bridge
from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig


class _FakeLocator:
    def __init__(self, count: int = 1, visible: bool = True, handle=None):
        self._count = count
        self._visible = visible
        self._handle = handle

    def count(self) -> int:
        return self._count

    def is_visible(self) -> bool:
        return self._visible

    def element_handle(self, timeout: int = 1500):
        return self._handle


class _FakeForm:
    def __init__(self, valid: bool = True, page=None, next_url: str = "https://wfirma.pl/start"):
        self.valid = valid
        self.page = page
        self.next_url = next_url
        self.calls: list[tuple[str, list]] = []

    def evaluate(self, script: str, arg):
        self.calls.append((script, list(arg)))
        if "requestSubmit" in script:
            if not self.valid:
                raise RuntimeError("form_changed")
            if self.page is not None:
                self.page.url = self.next_url
            return None
        return self.valid


class _FakePage:
    def __init__(self, url: str, form: _FakeForm, challenge: bool = False):
        self.url = url
        self.form = form
        self.form.page = self
        self.challenge = challenge

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 10000):
        self.url = url

    def locator(self, selector: str):
        if "captcha" in selector or "otp" in selector:
            return _FakeLocator(count=1 if self.challenge else 0)
        return _FakeLocator(count=1, visible=True, handle=self.form)

    def expect_navigation(self, wait_until: str = "domcontentloaded", timeout: int = 10000):
        return nullcontext()


class _FakeTab:
    def __init__(self, origin: str, page: _FakePage, target_id: str = "t-1"):
        self.origin = origin
        self.target_id = target_id
        self._page = page

    def check_scope(self):
        return None

    def obstructions(self, selector: str):
        return {"target": "clear", "cookie_dialogs": 0}


def _session(origin: str, page: _FakePage) -> BoundTabSession:
    tab = _FakeTab(origin, page)
    return BoundTabSession(
        scope=TabScopeConfig(
            bound_url=origin,
            bound_host="wfirma.pl",
            connector="curllm",
            browser="chromium",
            transfer_session=False,
        ),
        display=":1",
        novnc_url="http://127.0.0.1:6080/vnc.html",
        cdp_port=9222,
        target_id=tab.target_id,
        ws_url="",
        curllm_tab=tab,
    )


def test_lockerless_login_requires_explicit_grant_and_origin(monkeypatch):
    page = _FakePage("https://wfirma.pl/users/login", _FakeForm())
    session = _session("https://wfirma.pl", page)

    with pytest.raises(curllm_bridge.AttachError, match="grant=True"):
        curllm_bridge.execute_action(session, {"action": "lockerless_login", "entry": "wfirma.pl"})

    res = curllm_bridge.execute_action(session, {
        "action": "lockerless_login",
        "grant": True,
        "entry": "wfirma.pl",
        "origin": "https://evil.example",
        "login_url": "https://wfirma.pl/users/login",
        "username_selector": "#UserLogin",
        "password_selector": "#pw-field",
    })
    assert res == {"action": "lockerless_login", "status": "failed", "error": "scope_mismatch"}


def test_lockerless_login_submits_once_and_never_leaks_secret(monkeypatch):
    form = _FakeForm(valid=True, next_url="https://wfirma.pl/start")
    page = _FakePage("https://wfirma.pl/users/login", form)
    session = _session("https://wfirma.pl", page)

    monkeypatch.setattr("cotutorial.auth.list_lockerless_metadata", lambda: {
        "available": True,
        "entries": [{"name": "wfirma.pl", "origins": ["https://wfirma.pl"], "fields": ["username", "password"]}],
    })
    fake_val = "TEST_REDACTED_VALUE"
    leaser = lambda name, origin, field: "alice@example.com" if field == "username" else fake_val

    res = curllm_bridge.execute_action(session, {
        "action": "lockerless_login",
        "grant": True,
        "entry": "wfirma.pl",
        "origin": "https://wfirma.pl",
        "login_url": "https://wfirma.pl/users/login",
        "username_selector": "#UserLogin",
        "password_selector": "#pw-field",
    }, lockerless_leaser=leaser)
    assert res == {"action": "lockerless_login", "status": "passed", "result": {"login": "submitted"}}
    assert fake_val not in repr(res)
    assert page.url == "https://wfirma.pl/start"


def test_lockerless_login_fails_closed_on_challenge():
    page = _FakePage("https://wfirma.pl/users/login", _FakeForm(), challenge=True)
    session = _session("https://wfirma.pl", page)
    res = curllm_bridge.execute_action(session, {
        "action": "lockerless_login",
        "grant": True,
        "entry": "wfirma.pl",
        "origin": "https://wfirma.pl",
        "login_url": "https://wfirma.pl/users/login",
        "username_selector": "#UserLogin",
        "password_selector": "#pw-field",
    })
    assert res == {"action": "lockerless_login", "status": "failed", "error": "challenge"}
