"""Offline unit tests for curllm_core-free Playwright CDP fallback in curllm_bridge."""

from __future__ import annotations

import builtins
import json
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from cotutorial import curllm_bridge
from cotutorial.curllm_bridge import (
    AttachError,
    _PlaywrightCDPFallbackTab,
    _canonical_origin,
    _loopback_cdp_ws_url,
    browser_session,
)


def test_canonical_origin_normalizes_and_fails_closed() -> None:
    assert _canonical_origin("https://Example.COM:443/path") == "https://example.com"
    assert _canonical_origin("http://127.0.0.1:9223/") == "http://127.0.0.1:9223"
    for bad in ("ftp://example.com", "https://user:pass@example.com", "https://example.com\\bad", "not-a-url"):
        with pytest.raises(AttachError, match="invalid_url"):
            _canonical_origin(bad)


def test_loopback_cdp_ws_url_validates_port_and_endpoint() -> None:
    with pytest.raises(AttachError, match="invalid_port"):
        _loopback_cdp_ws_url(0)

    class _FakeResp:
        status = 200
        def __init__(self, ws: str) -> None:
            self._ws = ws
        def read(self, _n: int) -> bytes:
            return json.dumps({"webSocketDebuggerUrl": self._ws}).encode()

    class _FakeConn:
        def __init__(self, ws: str) -> None:
            self._ws = ws
        def request(self, *_a) -> None:
            pass
        def getresponse(self):
            return _FakeResp(self._ws)
        def close(self) -> None:
            pass

    with patch("cotutorial.curllm_bridge.http.client.HTTPConnection", return_value=_FakeConn("ws://127.0.0.1:9223/devtools/browser/abc-123")):
        assert _loopback_cdp_ws_url(9223) == "ws://127.0.0.1:9223/devtools/browser/abc-123"

    with patch("cotutorial.curllm_bridge.http.client.HTTPConnection", return_value=_FakeConn("ws://evil.example:9223/devtools/browser/abc")):
        with pytest.raises(AttachError, match="invalid_browser_endpoint"):
            _loopback_cdp_ws_url(9223)


def test_fallback_tab_enforces_origin_and_blocks_secret_fill() -> None:
    class _FakeLocator:
        first = None
        def __init__(self, ftype: str) -> None:
            self._ftype = ftype
            self.first = self
        def get_attribute(self, name: str) -> str:
            return self._ftype if name == "type" else ""
        def fill(self, *_a, **_kw) -> None:
            raise AssertionError("password fill must never be reached")

    class _FakePage:
        url = "https://www.aftermarket.pl/Domain/List/"
        def locator(self, _sel: str):
            return _FakeLocator("password")
        def inner_text(self, _sel: str) -> str:
            return "Lista zarejestrowanych domen"

    tab = _PlaywrightCDPFallbackTab(_FakePage(), "t1", "https://www.aftermarket.pl")
    assert tab.run({"action": "assert_text", "contains": "Lista"})["status"] == "passed"
    with pytest.raises(AttachError, match="origin_drift"):
        tab.run({"action": "navigate", "url": "https://evil.example/"}, allow_input=True)
    with pytest.raises(AttachError, match="secret_field_blocked"):
        tab.run({"action": "fill", "selector": "input[type=password]", "value": "x"}, allow_input=True)


def test_browser_session_uses_fallback_when_curllm_missing() -> None:
    real_import = builtins.__import__

    def _no_curllm(name, *args, **kwargs):
        if name == "curllm_core.cdp":
            raise ImportError("no curllm")
        return real_import(name, *args, **kwargs)

    class _FakeTab:
        origin = "https://premium.pl"
        target_id = "tab-1"

    @contextmanager
    def _fake_fallback(url, *, cdp_port, target_id=None, timeout=10.0):
        assert url == "https://premium.pl" and cdp_port == 9223
        yield _FakeTab()

    with patch("builtins.__import__", side_effect=_no_curllm), \
         patch.object(curllm_bridge, "_resolve_vm_target_meta", return_value=(":98", "http://127.0.0.1:6098/vnc.html", "http://127.0.0.1:9223")), \
         patch.object(curllm_bridge, "_open_playwright_cdp_fallback", side_effect=_fake_fallback):
        with browser_session(tab_url="https://premium.pl", port=9223, vm="default") as sess:
            assert sess.target_id == "tab-1"
            assert sess.cdp_port == 9223
            assert sess.bound_host == "premium.pl"

    with patch("builtins.__import__", side_effect=_no_curllm):
        with pytest.raises(AttachError, match="Firefox mode"):
            with browser_session(tab_url="https://premium.pl", port=None, vm="default"):
                pass
