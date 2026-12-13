"""Tests for multi-browser detection, top-10 recent tabs picker, CLI, and workspace endpoints."""

from __future__ import annotations

import json
import os
import sqlite3
import struct
from pathlib import Path
from unittest.mock import patch

import pytest

from cotutorial import browser_picker
from cotutorial.secret_relay import (
    _decompress_mozlz4,
    detect_host_browsers,
    extract_open_browser_tabs,
    list_recent_browser_tabs,
)
from cotutorial.workspace_server import WorkspaceAppState, dispatch_workspace_request, render_workspace_html


def _encode_mozlz4_literal(payload: bytes) -> bytes:
    n = len(payload)
    tok = min(n, 15) << 4
    hdr = bytearray([tok])
    rem = n - 15
    while rem >= 0 and n >= 15:
        hdr.append(min(rem, 255))
        if rem < 255:
            break
        rem -= 255
    return b"mozLz40\x00" + struct.pack("<I", n) + bytes(hdr) + payload


def _encode_mozlz4_match(literal: bytes, offset: int, match_len: int) -> bytes:
    """Encode one literal block followed by one LZ4 match block in mozLz40."""
    n_lit = len(literal)
    m_code = match_len - 4
    tok = (min(n_lit, 15) << 4) | min(m_code, 15)
    body = bytearray([tok])
    if n_lit >= 15:
        rem = n_lit - 15
        while True:
            body.append(min(rem, 255))
            if rem < 255:
                break
            rem -= 255
    body.extend(literal)
    body.extend(struct.pack("<H", offset))
    if m_code >= 15:
        rem = m_code - 15
        while True:
            body.append(min(rem, 255))
            if rem < 255:
                break
            rem -= 255
    expected_len = n_lit + match_len
    return b"mozLz40\x00" + struct.pack("<I", expected_len) + bytes(body)


def _create_chromium_history_db(db_path: Path, rows: list[tuple[str, str, int]]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_time INTEGER)")
    for i, (url, title, ts_ms) in enumerate(rows, 1):
        webkit_us = (int(ts_ms) + 11644473600000) * 1000
        con.execute("INSERT INTO urls VALUES (?, ?, ?, ?)", (i, url, title, webkit_us))
    con.commit()
    con.close()


def test_decompress_mozlz4_slice_and_overlapping_rle() -> None:
    non_overlap = _encode_mozlz4_match(b"abcdef", offset=6, match_len=6)
    assert _decompress_mozlz4(non_overlap) == b"abcdefabcdef"

    rle_overlap = _encode_mozlz4_match(b"ab", offset=2, match_len=9)
    assert _decompress_mozlz4(rle_overlap) == b"abababababa"


def test_detect_host_browsers_prefers_snap_firefox_with_recovery_over_empty_native(tmp_path: Path) -> None:
    native_ff = tmp_path / ".mozilla" / "firefox" / "old.default"
    native_ff.mkdir(parents=True)
    snap_rec = tmp_path / "snap" / "firefox" / "common" / ".mozilla" / "firefox" / "active.default" / "sessionstore-backups"
    snap_rec.mkdir(parents=True)
    doc = {
        "windows": [
            {
                "tabs": [
                    {"index": 1, "lastAccessed": 2000, "entries": [{"url": "https://front-cloudpanel.ionos.com/corevps/servers/abc/console", "title": "IONOS Console"}]},
                    {"index": 1, "lastAccessed": 1000, "entries": [{"url": "https://subactor.com/", "title": "Subactor"}]},
                ]
            }
        ]
    }
    (snap_rec / "recovery.jsonlz4").write_bytes(_encode_mozlz4_literal(json.dumps(doc).encode("utf-8")))

    detected = detect_host_browsers(home=tmp_path)
    assert len(detected) == 1
    ff = detected[0]
    assert ff["browser"] == "firefox"
    assert ff["profile_root"].endswith("snap/firefox/common/.mozilla/firefox")
    assert ff["has_open_tabs"] is True
    assert len(ff["candidate_roots"]) == 2


def test_list_recent_browser_tabs_sorts_recency_caps_10_and_enriches_chrome_history(tmp_path: Path) -> None:
    ff_rec = tmp_path / "snap" / "firefox" / "common" / ".mozilla" / "firefox" / "p1.default" / "sessionstore-backups"
    ff_rec.mkdir(parents=True)
    ff_tabs = []
    for i in range(12):
        ff_tabs.append(
            {
                "index": 1,
                "lastAccessed": 1_790_000_000_000 + i * 1000,
                "entries": [
                    {
                        "url": f"https://app{i}.example.com/view?token=SECRET_{i}&tab=main",
                        "title": f"Tab {i} ghp_123456789012345678901234567890123456",
                    }
                ],
            }
        )
    (ff_rec / "recovery.jsonlz4").write_bytes(_encode_mozlz4_literal(json.dumps({"windows": [{"tabs": ff_tabs}]}).encode("utf-8")))

    ch_default = tmp_path / ".config" / "google-chrome" / "Default"
    (ch_default / "Sessions").mkdir(parents=True)
    (ch_default / "Sessions" / "Session_1").write_bytes(b"SNSS\x00https://github.com/cotutorial/cotutorial/pulls\x00")
    _create_chromium_history_db(
        ch_default / "History",
        [
            ("https://github.com/cotutorial/cotutorial/pulls", "Pull Requests", 1_790_000_500_000),
            ("https://pypi.org/project/fixplesk/?code=BADSECRET", "fixplesk PyPI", 1_790_000_400_000),
        ],
    )

    snap = list_recent_browser_tabs(browser="all", home=tmp_path, limit=10)
    assert snap["schema"] == "cotutorial.browser-tabs/v1"
    assert len(snap["tabs"]) == 10
    assert len(snap["tabs_by_browser"]["firefox"]) == 10
    assert snap["tabs_by_browser"]["firefox"][0]["url"] == "https://app11.example.com/view?tab=main"
    assert "SECRET_" not in json.dumps(snap)
    assert "ghp_" not in json.dumps(snap)
    assert "BADSECRET" not in json.dumps(snap)

    ch_items = snap["tabs_by_browser"]["chrome"]
    assert ch_items[0]["url"] == "https://github.com/cotutorial/cotutorial/pulls"
    assert ch_items[0]["source"] == "open_tab"
    assert ch_items[0]["title"] == "Pull Requests"
    assert ch_items[1]["url"] == "https://pypi.org/project/fixplesk/"
    assert ch_items[1]["source"] == "history"

    # Backwards-compatible helper preserves order and omits history-only rows
    assert extract_open_browser_tabs("firefox", home=tmp_path, limit=3) == [
        "https://app11.example.com/view?tab=main",
        "https://app10.example.com/view?tab=main",
        "https://app9.example.com/view?tab=main",
    ]
    assert extract_open_browser_tabs("chrome", home=tmp_path, limit=5) == ["https://github.com/cotutorial/cotutorial/pulls"]


def test_interactive_picker_and_cli_selection(tmp_path: Path, capsys) -> None:
    ff_rec = tmp_path / ".mozilla" / "firefox" / "p1.default" / "sessionstore-backups"
    ff_rec.mkdir(parents=True)
    doc = {
        "windows": [
            {
                "tabs": [
                    {"index": 1, "lastAccessed": 5000, "entries": [{"url": "https://ionos.example/console", "title": "IONOS"}]},
                    {"index": 1, "lastAccessed": 1000, "entries": [{"url": "https://other.example/", "title": "Other"}]},
                ]
            }
        ]
    }
    (ff_rec / "recovery.jsonlz4").write_bytes(_encode_mozlz4_literal(json.dumps(doc).encode("utf-8")))

    ch_default = tmp_path / ".config" / "google-chrome" / "Default"
    (ch_default / "Sessions").mkdir(parents=True)
    (ch_default / "Sessions" / "Session_1").write_bytes(b"SNSS\x00https://github.com/pulls\x00")
    os.utime(ff_rec / "recovery.jsonlz4", None)

    answers = iter(["1", "1"])
    printed: list[str] = []
    picked = browser_picker.interactive_pick_browser_and_tab(
        home=tmp_path, limit=10, input_fn=lambda _p: next(answers), output_fn=printed.append
    )
    assert picked["browser"] == "firefox"
    assert picked["url"] == "https://ionos.example/console"
    assert "Wybierz przeglądarkę:" in "\n".join(printed)

    with pytest.raises(ValueError, match="out of range"):
        browser_picker.select_browser_and_tab(
            list_recent_browser_tabs(browser="all", home=tmp_path, limit=10),
            browser="firefox",
            tab_index=99,
        )

    with patch("cotutorial.browser_picker.list_recent_browser_tabs") as mock_list, patch(
        "cotutorial.browser_picker.launch_vm_browser_with_cdp",
        return_value={"status": "ready", "command": "chrome ..."},
    ) as mock_launch, patch("cotutorial.browser_picker.discover_twinerd_targets", return_value={"targets": [{"target_id": "default", "novnc_url": "http://127.0.0.1:32869/vnc.html"}]}):
        mock_list.return_value = {
            "schema": "cotutorial.browser-tabs/v1",
            "browser_filter": "all",
            "limit": 10,
            "browsers": [{"browser": "firefox", "profile_root": "/tmp", "has_open_tabs": True, "tab_count": 1}],
            "tabs_by_browser": {"firefox": [{"index": 1, "browser": "firefox", "url": "https://ionos.example/console", "domain": "ionos.example", "title": "IONOS", "source": "open_tab"}]},
            "tabs": [{"index": 1, "browser": "firefox", "url": "https://ionos.example/console", "domain": "ionos.example", "title": "IONOS", "source": "open_tab"}],
        }
        assert browser_picker.main(["--list-only", "--json"]) == 0
        assert "ionos.example" in capsys.readouterr().out

        assert browser_picker.main(["--browser", "firefox", "--tab", "1", "--execute", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["schema"] == "cotutorial.browser-tab-open/v1"
        assert payload["url"] == "https://ionos.example/console"
        assert payload["novnc_url"] == "http://127.0.0.1:32869/vnc.html"
        mock_launch.assert_called_once()


def test_workspace_server_browser_tabs_and_open_tab_routes() -> None:
    doc = render_workspace_html(csrf_token="csrf-abc", vm_name="default", novnc_url="http://127.0.0.1:32869/vnc.html")
    assert "browser-select" in doc
    assert "tab-select" in doc
    assert "/local/browser-tabs" in doc
    assert "/local/open-tab" in doc

    state = WorkspaceAppState(vm_name="default", csrf_token="csrf-abc")
    with patch("cotutorial.workspace_server.list_recent_browser_tabs", return_value={"schema": "cotutorial.browser-tabs/v1", "browsers": [], "tabs": [], "tabs_by_browser": {}}) as m_list:
        code, ctype, raw = dispatch_workspace_request(state, "GET", "/local/browser-tabs?browser=firefox&limit=10")
        assert code == 200 and ctype == "application/json"
        assert json.loads(raw)["schema"] == "cotutorial.browser-tabs/v1"
        m_list.assert_called_once_with(browser="firefox", limit=10)

    bad_csrf, _, _ = dispatch_workspace_request(state, "POST", "/local/open-tab", {"url": "https://ionos.example"}, csrf_header="bad")
    assert bad_csrf == 403

    bad_url, _, err_raw = dispatch_workspace_request(state, "POST", "/local/open-tab", {"url": "javascript:alert(1)"}, csrf_header="csrf-abc")
    assert bad_url == 400 and b"invalid_request" in err_raw

    with patch("cotutorial.workspace_server.open_selected_tab_in_twinerd", return_value={"schema": "cotutorial.browser-tab-open/v1", "url": "https://ionos.example/console"}) as m_open:
        ok_code, _, ok_raw = dispatch_workspace_request(
            state,
            "POST",
            "/local/open-tab",
            {"browser": "firefox", "url": "https://ionos.example/console", "execute": True},
            csrf_header="csrf-abc",
        )
        assert ok_code == 200
        assert json.loads(ok_raw)["url"] == "https://ionos.example/console"
        m_open.assert_called_once()
