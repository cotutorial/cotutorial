"""A launch that reaches CDP but opens nothing must not report ready (ticket-096)."""

from __future__ import annotations

import json
from pathlib import Path

from cotutorial import cli
from cotutorial.twinerd_bridge import launch_vm_browser_with_cdp

REQUESTED = "https://svc.example/~my/access-tokens"


class _Resp:
    status = 200

    def __init__(self, payload) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return None


def _install(monkeypatch, tmp_path: Path, targets, *, cdp_answers: bool = True) -> Path:
    """Point the launcher at a VM whose CDP answers with exactly these page targets."""
    snap = tmp_path / "snap"
    snap.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        "cotutorial.twinerd_bridge.discover_twinerd_targets",
        lambda: {
            "available": True,
            "targets": [{"target_id": "vm-t", "display": ":140", "novnc_url": "http://127.0.0.1:55500/vnc.html"}],
        },
    )
    monkeypatch.setattr("cotutorial.twinerd_bridge.find_twinerd_mcp_bin", lambda: "")
    monkeypatch.setattr("cotutorial.twinerd_bridge.subprocess.Popen", lambda *a, **k: None)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr("time.time", lambda _seq=iter([0.0, 1.0, 6.0]): next(_seq, 6.0))

    def fake(url, timeout=0.6):
        text = str(url)
        if not cdp_answers:
            raise OSError("closed")
        if text.endswith("/json/list"):
            return _Resp([{"type": "page", "url": item} for item in targets])
        return _Resp({"Browser": "Chrome/132"})

    monkeypatch.setattr("cotutorial.twinerd_bridge.urllib.request.urlopen", fake)
    return snap


def test_cdp_on_another_origin_is_not_the_requested_page(monkeypatch, tmp_path) -> None:
    snap = _install(monkeypatch, tmp_path, ["https://elsewhere.example/x"])
    res = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), url=REQUESTED, execute=True)

    assert res["status"] == "cdp_ready_target_missing"
    assert res["url_open"] is False
    assert res["requested_origin"] == "https://svc.example"
    assert res["cdp_diagnostics"]["open_targets"] == ["https://elsewhere.example/x"]
    assert f"/json/new?{REQUESTED}" in res["cdp_diagnostics"]["next_action"]
    assert "no page on https://svc.example" in res["cdp_diagnostics"]["fallback_hint"]


def test_the_requested_origin_counts_after_a_redirect(monkeypatch, tmp_path) -> None:
    # OneDev answers an unauthenticated browser with /~login; that is the requested page being open.
    snap = _install(monkeypatch, tmp_path, ["https://svc.example/~login"])
    res = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), url=REQUESTED, execute=True)

    assert res["status"] == "ready"
    assert res["url_open"] is True
    assert res["cdp_diagnostics"]["next_action"] == ""


def test_a_different_scheme_or_port_is_a_different_origin(monkeypatch, tmp_path) -> None:
    for other in ("http://svc.example/x", "https://svc.example:8443/x"):
        snap = _install(monkeypatch, tmp_path, [other])
        res = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), url=REQUESTED, execute=True)
        assert res["status"] == "cdp_ready_target_missing", other


def test_about_blank_accepts_any_open_page(monkeypatch, tmp_path) -> None:
    snap = _install(monkeypatch, tmp_path, ["about:blank"])
    opened = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), execute=True)
    assert opened["status"] == "ready" and opened["url_open"] is True

    snap_empty = _install(monkeypatch, tmp_path, [])
    empty = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap_empty), execute=True)
    assert empty["status"] == "cdp_ready_target_missing" and empty["url_open"] is False


def test_no_cdp_stays_pending_and_never_claims_ready(monkeypatch, tmp_path) -> None:
    snap = _install(monkeypatch, tmp_path, [], cdp_answers=False)
    res = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), url=REQUESTED, execute=True)

    assert res["status"] == "launched_cdp_pending"
    assert res["url_open"] is False
    assert "open noVNC" in res["cdp_diagnostics"]["next_action"]


def test_the_cli_fails_closed_when_the_window_did_not_open(monkeypatch, tmp_path, capsys) -> None:
    snap = _install(monkeypatch, tmp_path, ["https://elsewhere.example/x"])
    assert cli.main(
        ["twinerd", "launch-browser", "--vm", "vm-t", "--snapshot", str(snap), "--url", REQUESTED, "--execute", "--json"]
    ) == 3
    missing = capsys.readouterr()
    assert json.loads(missing.out)["status"] == "cdp_ready_target_missing"
    assert "no page on https://svc.example is open" in missing.err

    snap_open = _install(monkeypatch, tmp_path, [REQUESTED])
    assert cli.main(
        ["twinerd", "launch-browser", "--vm", "vm-t", "--snapshot", str(snap_open), "--url", REQUESTED, "--execute", "--json"]
    ) == 0
    assert json.loads(capsys.readouterr().out)["url_open"] is True


def test_existing_cdp_auto_opens_requested_url_via_json_new(monkeypatch, tmp_path) -> None:
    snap = tmp_path / "snap-new-tab"
    snap.mkdir(parents=True, exist_ok=True)
    open_pages = ["https://elsewhere.example/x"]

    monkeypatch.setattr(
        "cotutorial.twinerd_bridge.discover_twinerd_targets",
        lambda: {
            "available": True,
            "targets": [{"target_id": "vm-t", "display": ":98", "novnc_url": "http://127.0.0.1:6098/vnc.html"}],
        },
    )
    monkeypatch.setattr("cotutorial.twinerd_bridge.find_twinerd_mcp_bin", lambda: "")
    monkeypatch.setattr("cotutorial.twinerd_bridge.subprocess.Popen", lambda *a, **k: None)

    def fake(url_or_req, timeout=0.6):
        full = getattr(url_or_req, "full_url", str(url_or_req))
        if "/json/new?" in full:
            open_pages.append(REQUESTED)
            return _Resp({"id": "tab-2", "url": REQUESTED})
        if full.endswith("/json/list"):
            return _Resp([{"type": "page", "url": item} for item in open_pages])
        return _Resp({"Browser": "Chrome/132"})

    monkeypatch.setattr("cotutorial.twinerd_bridge.urllib.request.urlopen", fake)
    res = launch_vm_browser_with_cdp(vm="vm-t", snapshot_dir=str(snap), url=REQUESTED, execute=True)
    assert res["status"] == "ready"
    assert res["launched_via"] == "cdp_new_tab"
    assert res["url_open"] is True
