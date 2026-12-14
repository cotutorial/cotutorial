"""Tests for the split-screen --graph / -g DAG & live log terminal renderer."""

from __future__ import annotations

import base64
import io
import json
import os
import signal
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List

import pytest

from cotutorial.cli import main
try:
    from cotutorial.graph_view import (
        SplitGraphLiveRenderer,
        _decode_png_rgb,
        _visible_len,
        analyze_tutorial_dag,
        compute_split_widths,
        detect_terminal_size,
        is_gui_context,
        render_dag_panel,
        render_gui_preview_panel,
        render_png_to_canvas,
        render_split_graph_view,
    )
except ImportError as exc:
    pytest.skip(f"optional twinerd-tui extra unavailable: {exc}", allow_module_level=True)
from cotutorial.models import Tutorial
from cotutorial.runner import run_tutorial
from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig


def _branching_tutorial_dict(probe_path: str = "pyproject.toml") -> Dict[str, Any]:
    return {
        "schema": "cotutorial.tutorial/v1",
        "id": "demo-branching-dag",
        "title": "Branching Deployment & Approval DAG",
        "summary": "Preflight forks into DNS/TLS and SQLite branches before joining at human approval.",
        "steps": [
            {
                "id": "preflight",
                "title": "Preflight workspace probe",
                "actor": "machine",
                "kind": "read",
                "description": "Verify workspace status.",
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-dns",
                "title": "Check DNS records",
                "actor": "machine",
                "kind": "read",
                "description": "Inspect DNS resolution.",
                "depends_on": ["preflight"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-tls",
                "title": "Verify TLS certificate",
                "actor": "machine",
                "kind": "read",
                "description": "Inspect TLS SANs.",
                "depends_on": ["branch-dns"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "branch-db",
                "title": "Inspect SQLite schema",
                "actor": "machine",
                "kind": "read",
                "description": "Check DB tables.",
                "depends_on": ["preflight"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
            {
                "id": "human-gate",
                "title": "Approve production switch",
                "actor": "human",
                "kind": "manual",
                "description": "Owner confirms both verification branches before final deploy.",
                "depends_on": ["branch-tls", "branch-db"],
                "boundary_code": "APPROVE-DEPLOY",
                "bang_links": ["https://tellmesh.com/?proceed=demo"],
            },
            {
                "id": "final-smoke",
                "title": "Run post-approval health probe",
                "actor": "machine",
                "kind": "read",
                "description": "Confirm green endpoint after gate.",
                "depends_on": ["human-gate"],
                "probe": {"type": "file_contains", "path": probe_path, "text": "cotutorial"},
            },
        ],
    }


def test_compute_split_widths_allocates_about_40_percent_to_graph() -> None:
    for total in (80, 100, 120, 160):
        left_w, right_w, resolved = compute_split_widths(total_width=total, graph_ratio=0.40)
        assert resolved == total
        assert left_w + 3 + right_w == total
        ratio = right_w / (total - 3)
        assert 0.37 <= ratio <= 0.43

    left_narrow, right_narrow, resolved_narrow = compute_split_widths(total_width=40, graph_ratio=0.40)
    assert resolved_narrow == 64
    assert left_narrow + 3 + right_narrow == 64


def test_analyze_tutorial_dag_identifies_forks_joins_route_and_active_step() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed"},
        "branch-dns": {"status": "passed"},
    }
    info = analyze_tutorial_dag(tut_dict, results, active_step_id="branch-tls")
    assert info["roots"] == ["preflight"]
    assert info["forks"] == {"preflight": ["branch-dns", "branch-db"]}
    assert info["joins"] == {"human-gate": ["branch-tls", "branch-db"]}
    assert info["statuses"]["branch-tls"] == "running"
    assert info["current_step_id"] == "branch-tls"
    assert info["overall_status"] == "running"
    assert info["route_ids"] == ["preflight", "branch-dns", "branch-tls"]


def test_render_split_graph_view_keeps_column_bounds_and_renders_dag_markers() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed", "message": "ok"},
        "branch-dns": {"status": "passed", "message": "DNS healthy"},
        "branch-tls": {"status": "failed", "message": "SAN mismatch"},
        "branch-db": {"status": "pending", "message": "running schema check"},
    }
    left_logs = [
        "== Branching Deployment & Approval DAG [blocked] ==",
        "  1. [AUTO ] [passed    ] Preflight workspace probe (preflight)",
        "This is a very long diagnostic output line that must wrap cleanly inside the 60 percent left column without ever overflowing into the right DAG graph pane.",
    ]
    out = render_split_graph_view(
        tut_dict,
        results,
        left_logs,
        active_step_id="branch-db",
        total_width=120,
        use_ansi=False,
    )
    rows = out.splitlines()
    assert rows[0].startswith("LOGS / EXECUTION")
    assert "GRAPH / ROUTE" in rows[0]
    for row in rows:
        assert _visible_len(row) == 120
    # Body rows must preserve the central column divider.
    for row in rows[2:-1]:
        assert " │ " in row
    assert "⑂" in out
    assert "join" in out
    assert "NOW: ▶" in out
    assert "✗ [A] branch-tls" in out
    assert "✓ [A] preflight" in out


def test_render_dag_panel_marks_human_gate_and_pending_states() -> None:
    tut_dict = _branching_tutorial_dict()
    results = {
        "preflight": {"status": "passed"},
        "branch-dns": {"status": "passed"},
        "branch-tls": {"status": "passed"},
        "branch-db": {"status": "passed"},
        "human-gate": {"status": "awaiting_human"},
    }
    panel = render_dag_panel(tut_dict, results, width=48, use_ansi=False)
    joined = "\n".join(panel)
    assert "4/6 (67%)" in joined
    assert "NOW: ⏸ [H] human-gate" in joined
    assert "⏸ [H] human-gate" in joined
    assert "○ [A] final-smoke" in joined


def test_run_tutorial_emits_live_events_to_split_graph_renderer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COTUTORIAL_HOME", str(tmp_path / "cotutorial-home"))
    tut_path = tmp_path / "dag.json"
    tut_path.write_text(json.dumps(_branching_tutorial_dict()), encoding="utf-8")

    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

    stream = _FakeTty()
    events: List[str] = []
    renderer = SplitGraphLiveRenderer(stream=stream, total_width=110, use_ansi=True)

    def _capture(ev: Dict[str, Any]) -> None:
        events.append(str(ev["event"]))
        renderer.handle_event(ev)

    tut, run = run_tutorial(str(tut_path), on_step_event=_capture)
    assert tut.id == "demo-branching-dag"
    assert run.overall_status == "awaiting_human"
    assert events[0] == "run_start"
    assert events[-1] == "run_finish"
    assert events.count("step_start") == 5
    assert events.count("step_finish") == 5
    assert any("▶ [" in frame and "GRAPH / ROUTE" in frame for frame in renderer.frames)
    assert "\x1b[2J\x1b[H" in stream.getvalue()


def test_cli_graph_flags_for_plan_run_and_registry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("COTUTORIAL_HOME", str(tmp_path / "cotutorial-home"))
    monkeypatch.setenv("COLUMNS", "120")
    tut_path = tmp_path / "dag.json"
    tut_path.write_text(json.dumps(_branching_tutorial_dict()), encoding="utf-8")

    # 0. Subcommand --help formatting works cleanly without argparse % interpolation errors.
    for help_argv in (["plan", "--help"], ["verify", "--help"], ["run", "--help"], ["registry", "run", "--help"]):
        with pytest.raises(SystemExit) as exc_info:
            main(help_argv)
        assert exc_info.value.code == 0
        out_help = capsys.readouterr().out
        if help_argv[0] in ("run", "registry"):
            assert "--share-twinerd" in out_help
            assert "--gui-mode" in out_help

    # 1. cotutorial plan -g
    rc_plan = main(["plan", str(tut_path), "-g"])
    assert rc_plan == 0
    out_plan = capsys.readouterr().out
    assert "LOGS / EXECUTION" in out_plan
    assert "GRAPH / ROUTE" in out_plan
    assert "branch-tls" in out_plan
    assert "⑂" in out_plan

    # 2. cotutorial run --graph pauses at human gate (exit 2) with split view
    rc_run = main(["run", str(tut_path), "--graph"])
    assert rc_run == 2
    out_run = capsys.readouterr().out
    assert "LOGS / EXECUTION" in out_run
    assert "NOW: ⏸ [H] human-gate" in out_run
    assert "Run ID:" in out_run

    # 3. --json keeps valid JSON even when --graph is also passed
    rc_json = main(["run", str(tut_path), "-g", "--json"])
    assert rc_json == 2
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["tutorial"]["id"] == "demo-branching-dag"
    assert parsed["run"]["overall_status"] == "awaiting_human"

    # 4. cotutorial registry run -g
    monkeypatch.setattr("cotutorial.runner._resolve_tutorial", lambda target, **kw: Tutorial.from_dict(_branching_tutorial_dict()))
    rc_reg = main(["registry", "run", "https://user.cotutorial.com/?template=demo-branching-dag", "-g", "--human-done"])
    assert rc_reg == 0
    out_reg = capsys.readouterr().out
    assert "GRAPH / ROUTE" in out_reg
    assert "6/6 (100%)" in out_reg
    assert "NOW: ✓ All steps settled" in out_reg


def _make_test_png_rgb(width: int = 32, height: int = 16) -> bytes:
    """Build a valid RGB PNG (gradient + bright white header bar + dark footer) via stdlib only."""

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0
        for x in range(width):
            if y < 3:
                raw_rows.extend((245, 245, 250))  # bright browser chrome bar
            elif 4 <= x <= 26 and 5 <= y <= 10:
                raw_rows.extend((180, 210, 255))  # highlighted card region
            elif y >= height - 2:
                raw_rows.extend((25, 30, 40))  # dark status bar
            else:
                raw_rows.extend((int((x / max(1, width - 1)) * 120), 80, 140))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), 6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _gui_tutorial_dict() -> Dict[str, Any]:
    def _act(obj: Dict[str, Any]) -> str:
        b64 = base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
        return f"twinerd-action-b64 {b64}"

    return {
        "schema": "cotutorial.tutorial/v1",
        "id": "demo-gui-twinerd",
        "title": "Digitname GUI Tab & KVM Scenario",
        "summary": "Navigate, click sources tab, and verify via KVM crosshair.",
        "steps": [
            {
                "id": "open-portal",
                "title": "Open digitname.com portal",
                "actor": "machine",
                "kind": "write",
                "description": "Navigate to portal.",
                "bang_commands": [_act({"action": "navigate", "url": "https://digitname.com/"})],
            },
            {
                "id": "click-sources",
                "title": "Open Sources & API tab",
                "actor": "machine",
                "kind": "write",
                "description": "Click sources tab button.",
                "depends_on": ["open-portal"],
                "bang_commands": [_act({"action": "click", "selector": '.dn-nav button[data-tab="sources"]'})],
            },
            {
                "id": "kvm-inspect",
                "title": "Click canvas coordinate via KVM",
                "actor": "machine",
                "kind": "write",
                "description": "Trigger KVM click.",
                "depends_on": ["click-sources"],
                "bang_commands": [_act({"action": "kvm_click", "x": 640, "y": 380, "button": "left"})],
            },
            {
                "id": "human-check",
                "title": "Confirm GUI screen result",
                "actor": "human",
                "kind": "manual",
                "description": "Confirm visual output on screen.",
                "depends_on": ["kvm-inspect"],
            },
        ],
    }


def test_png_decoder_and_canvas_renders_luma_ansi_and_crosshair() -> None:
    png = _make_test_png_rgb(32, 16)
    decoded = _decode_png_rgb(png)
    assert decoded is not None
    w, h, rgb = decoded
    assert (w, h) == (32, 16)
    assert len(rgb) == 32 * 16 * 3
    assert _decode_png_rgb(b"not-a-png") is None

    plain_rows = render_png_to_canvas(png, cols=24, rows=6, use_ansi=False, cursor_xy=(16, 8), screen_wh=(32, 16))
    assert plain_rows is not None and len(plain_rows) == 6
    assert all(len(r) == 24 for r in plain_rows)
    assert "⌖" in "\n".join(plain_rows)
    assert any(ch in "\n".join(plain_rows) for ch in ("█", "▓", "▒"))

    ansi_rows = render_png_to_canvas(png, cols=20, rows=5, use_ansi=True)
    assert ansi_rows is not None and len(ansi_rows) == 5
    assert all(_visible_len(r) == 20 for r in ansi_rows)
    assert "▀" in ansi_rows[0]


def test_gui_context_splits_right_panel_into_top_dag_and_bottom_screen_preview() -> None:
    assert is_gui_context(_branching_tutorial_dict()) is False
    gui_tut = _gui_tutorial_dict()
    assert is_gui_context(gui_tut) is True

    results = {
        "open-portal": {
            "status": "passed",
            "executor": "twinerd",
            "display": ":100",
            "bound_url": "https://digitname.com/",
            "actions": [{"action": "navigate", "status": "passed", "result": {"href": "https://digitname.com/", "title": "Digitname Portal"}}],
        }
    }
    out_wireframe = render_split_graph_view(
        gui_tut,
        results,
        ["== GUI Tutorial ==", "[2/4] ▶ Clicking sources tab ..."],
        active_step_id="click-sources",
        total_width=120,
        use_ansi=False,
    )
    rows = out_wireframe.splitlines()
    assert "GRAPH + GUI (40%)" in rows[0]
    assert " ├─ GUI SCREEN (:100)" in out_wireframe
    assert "┌─ [●○○] https://digitname.com/" in out_wireframe
    assert "▶ CLICK" in out_wireframe
    assert '.dn-nav button[data-tab="sources"]' in out_wireframe
    for row in rows:
        assert _visible_len(row) == 120

    # KVM 2D crosshair & PNG screenshot mosaic modes
    kvm_panel = render_gui_preview_panel(gui_tut, results, width=46, height=10, active_step_id="kvm-inspect", use_ansi=False)
    assert len(kvm_panel) == 10
    assert all(_visible_len(r) == 46 for r in kvm_panel)
    assert "⌖" in "\n".join(kvm_panel) and "(640,380)" in "\n".join(kvm_panel)

    png_panel = render_gui_preview_panel(
        gui_tut,
        results,
        width=46,
        height=10,
        active_step_id="click-sources",
        gui_state={"png_bytes": _make_test_png_rgb(44, 18), "cursor_xy": (640, 380), "screen_wh": (1280, 800)},
        use_ansi=False,
    )
    assert len(png_panel) == 10
    assert all(_visible_len(r) == 46 for r in png_panel)
    assert "⌖" in "\n".join(png_panel)


def test_run_tutorial_twinerd_emits_gui_context_without_persisting_png_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COTUTORIAL_HOME", str(tmp_path / "cotutorial-home"))
    tut_path = tmp_path / "gui.json"
    tut_path.write_text(json.dumps(_gui_tutorial_dict()), encoding="utf-8")

    session = BoundTabSession(
        scope=TabScopeConfig(
            bound_url="https://digitname.com/",
            bound_host="digitname.com",
            vm="default",
        ),
        display=":100",
        novnc_url="https://twinerd.com/vnc?autoconnect=1",
        cdp_port=9246,
        target_id="tab-1",
        ws_url="ws://127.0.0.1:9246/devtools/page/1",
    )

    def _fake_cdp(ws_url: str, action: Dict[str, Any], *, bound_host: str, timeout: float = 15.0) -> Dict[str, Any]:
        act = action.get("action")
        if act == "navigate":
            return {"action": "navigate", "status": "passed", "result": {"href": "https://digitname.com/", "title": "Digitname Portal"}}
        return {"action": act, "selector": action.get("selector", ""), "status": "passed", "result": {"clicked": True}}

    def _fake_kvm(tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return {"isError": False, "texts": ["ok"], "data": {}}

    renderer = SplitGraphLiveRenderer(stream=io.StringIO(), total_width=120, use_ansi=False, gui_enabled=True)
    tut, run = run_tutorial(
        str(tut_path),
        yes=True,
        executor="twinerd",
        twinerd_session=session,
        cdp_runner=_fake_cdp,
        kvm_executor=_fake_kvm,
        tab_focus_verifier=lambda _w, _h: "https://digitname.com/",
        on_step_event=renderer.handle_event,
    )
    assert tut.id == "demo-gui-twinerd"
    assert run.overall_status == "awaiting_human"
    assert renderer.gui_state.get("display") == ":100"
    assert any(" ├─ GUI SCREEN (:100)" in frame and "GRAPH + GUI" in frame for frame in renderer.frames)
    assert "png_bytes" not in json.dumps(run.step_results)


def test_viewport_scales_to_tall_and_compact_windows_without_14_row_cap() -> None:
    # Build a 30-step GUI chain (matching real Twinerd scenarios) to stress tall & compact viewports.
    steps = [
        {
            "id": f"step-{i:02d}",
            "title": f"Step number {i:02d}",
            "actor": "machine",
            "kind": "write",
            "description": f"Action {i}",
            **({"depends_on": [f"step-{i - 1:02d}"]} if i > 1 else {}),
            "bang_commands": ['twinerd-action {"action":"click","selector":"#ok"}'] if i > 1 else ['twinerd-action {"action":"navigate","url":"https://digitname.com/"}'],
        }
        for i in range(1, 31)
    ]
    tut = {"schema": "cotutorial.tutorial/v1", "id": "long-gui", "title": "Long GUI", "steps": steps}
    results = {f"step-{i:02d}": {"status": "passed", "executor": "twinerd", "display": ":100"} for i in range(1, 15)}
    png = _make_test_png_rgb(64, 40)
    gui_st = {"enabled": True, "display": ":100", "url": "https://digitname.com/", "png_bytes": png, "cursor_xy": (32, 20), "screen_wh": (64, 40)}

    # 1. Tall fullscreen window (200x52): exact 52 rows, balanced ~50/50 right split, indent capped.
    tall = render_split_graph_view(
        tut,
        results,
        ["== Long GUI ==", "step-15 active"],
        active_step_id="step-15",
        total_width=200,
        viewport_height=52,
        use_ansi=False,
        gui_state=gui_st,
    )
    tall_rows = tall.splitlines()
    assert len(tall_rows) == 52
    assert all(_visible_len(r) == 200 for r in tall_rows)
    div_idx = next(idx for idx, row in enumerate(tall_rows) if " ├─ GUI SCREEN (:100)" in row)
    # 2 header rows + 24 DAG rows -> divider at index 26, leaving 24 rows (well above old 14-row cap) for GUI!
    assert div_idx >= 24
    bottom_gui_rows = len(tall_rows) - 1 - (div_idx + 1)
    assert bottom_gui_rows >= 22
    assert any("▶ [A] step-15" in r for r in tall_rows)
    # Capped diagonal indent: no step row starts with >14 spaces inside the right panel.
    right_start = tall_rows[0].index("│") + 2
    for row in tall_rows[2:div_idx]:
        right_cell = row[right_start:]
        leading = len(right_cell) - len(right_cell.lstrip(" "))
        assert leading <= 14

    # 2. Compact terminal window (90x24): exact 24 rows, both halves still visible.
    compact = render_split_graph_view(
        tut,
        results,
        ["== Long GUI =="],
        active_step_id="step-15",
        total_width=90,
        viewport_height=24,
        use_ansi=False,
        gui_state=gui_st,
    )
    compact_rows = compact.splitlines()
    assert len(compact_rows) == 24
    assert all(_visible_len(r) == 90 for r in compact_rows)
    assert any(" ├─ GUI SCREEN (:100)" in r for r in compact_rows)


def test_detect_terminal_size_prefers_tty_over_stale_env_and_png_letterboxes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "24")

    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

        def fileno(self) -> int:
            return 99

    monkeypatch.setattr(os, "get_terminal_size", lambda _fd: os.terminal_size((210, 55)))
    assert detect_terminal_size(_FakeTty()) == (210, 55)

    # Non-TTY falls back cleanly to COLUMNS/LINES env vars.
    assert detect_terminal_size(io.StringIO()) == (80, 24)

    # Wide canvas keeps natural aspect ratio of a 16:10 screenshot with side padding and maps crosshair cleanly.
    png = _make_test_png_rgb(64, 40)
    canvas = render_png_to_canvas(png, cols=80, rows=12, use_ansi=False, cursor_xy=(32, 20), screen_wh=(64, 40))
    assert canvas is not None and len(canvas) == 12
    assert all(len(r) == 80 for r in canvas)
    assert canvas[0].startswith(" ") and canvas[0].endswith(" ")
    assert "⌖" in "\n".join(canvas)


def test_live_renderer_handles_sigwinch_resize_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    size_holder = [(140, 40)]

    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

        def fileno(self) -> int:
            return 88

    monkeypatch.setattr(os, "get_terminal_size", lambda _fd: os.terminal_size(size_holder[0]))
    stream = _FakeTty()
    renderer = SplitGraphLiveRenderer(stream=stream, use_ansi=False, gui_enabled=True)

    tut = _gui_tutorial_dict()
    renderer.handle_event({"event": "run_start", "run_id": "run_resize", "tutorial": tut, "step_results": {}})
    assert _visible_len(renderer.frames[-1].splitlines()[0]) == 140
    assert len(renderer.frames[-1].splitlines()) == 39  # term_lines - 1

    # Simulate window resize while running -> SIGWINCH repaints immediately at 180x50.
    size_holder[0] = (180, 50)
    if hasattr(signal, "SIGWINCH"):
        handler = signal.getsignal(signal.SIGWINCH)
        assert callable(handler)
        handler(signal.SIGWINCH, None)
        assert _visible_len(renderer.frames[-1].splitlines()[0]) == 180
        assert len(renderer.frames[-1].splitlines()) == 49

    # Flicker-free live repaint: hides cursor once and uses \x1b[H + \x1b[K + \x1b[J without \x1b[2J flash.
    tty_buf_before = stream.tell()
    renderer.handle_event(
        {
            "event": "twinerd_session_bound",
            "run_id": "run_resize",
            "tutorial": tut,
            "step_results": {},
            "gui_context": {
                "enabled": True,
                "display": ":100",
                "novnc_url": "http://127.0.0.1:32869/vnc.html?autoconnect=true",
                "share_url": "https://share.twinerd.com/s/tbs_0123456789abcdef01234567",
                "url_twinerd": "https://url.twinerd.com/s/tbs_0123456789abcdef01234567",
            },
        }
    )
    chunk = stream.getvalue()[tty_buf_before:]
    assert "\x1b[H" in chunk and "\x1b[K" in chunk and "\x1b[J" in chunk
    assert "\x1b[2J" not in chunk
    assert "t=" in renderer.frames[-1]
    assert "Share: https://share.twinerd.com/s/tbs_0123456789abcdef01234567" in renderer.frames[-1]

    renderer.handle_event({"event": "run_finish", "run_id": "run_resize", "tutorial": tut, "step_results": {}})
    assert stream.getvalue().startswith("\x1b[?25l")
    assert "\x1b[?25h" in stream.getvalue()

    # Dedicated link row stays visible even when PNG mosaic renders inside GUI SCREEN.
    png_panel = render_gui_preview_panel(
        tut,
        {},
        width=60,
        height=12,
        gui_state={
            "enabled": True,
            "display": ":100",
            "url": "https://digitname.com/",
            "share_url": "https://share.twinerd.com/s/tbs_0123456789abcdef01234567",
            "novnc_url": "http://127.0.0.1:32869/vnc.html?autoconnect=true",
            "png_bytes": _make_test_png_rgb(48, 24),
        },
        use_ansi=False,
    )
    assert len(png_panel) == 12
    assert any("Share: https://share.twinerd.com/s/tbs_0123456789abcdef01" in row for row in png_panel)

    # Semantic DOM+OCR rendering produces readable typography & widgets instead of block pixels,
    # while explicit --gui-mode pixels / wireframe keep working on demand.
    dom_elements = [
        {"role": "h1", "text": "digitname.com", "x": 30, "y": 16, "w": 260, "h": 34, "font_px": 26, "bold": True},
        {"role": "tab", "text": "Firmy", "x": 30, "y": 68, "w": 80, "h": 24, "active": False},
        {"role": "tab", "text": "Źródła i API", "x": 160, "y": 68, "w": 130, "h": 24, "active": True},
        {"role": "input", "text": "5260250995", "x": 30, "y": 120, "w": 220, "h": 28},
        {"role": "button", "text": "Importuj CSV", "x": 320, "y": 120, "w": 140, "h": 28, "bold": True},
        {"role": "status", "text": "Zaimportowano 2 rekordy", "x": 30, "y": 190, "w": 300, "h": 22},
    ]
    sem_panel = render_gui_preview_panel(
        tut,
        {},
        width=68,
        height=14,
        gui_state={
            "enabled": True,
            "display": ":100",
            "url": "https://digitname.com/",
            "screen_wh": (1000, 600),
            "dom_elements": dom_elements,
            "png_bytes": _make_test_png_rgb(48, 24),
        },
        use_ansi=False,
    )
    sem_joined = "\n".join(sem_panel)
    assert "DIGITNAME.COM" in sem_joined
    assert "▐● Źródła i API▌" in sem_joined
    assert "[Importuj CSV]" in sem_joined
    assert "DOM:6" in sem_joined
    assert "▀" not in sem_joined and "░" not in sem_joined

    pix_panel = render_gui_preview_panel(
        tut,
        {},
        width=68,
        height=14,
        gui_state={"enabled": True, "display": ":100", "gui_mode": "pixels", "dom_elements": dom_elements, "png_bytes": _make_test_png_rgb(48, 24)},
        use_ansi=False,
    )
    assert "PIXELS" in "\n".join(pix_panel) and "DIGITNAME.COM" not in "\n".join(pix_panel)


def test_color_themes_html_desktop_modes_split_handle_and_cli_flags() -> None:
    from cotutorial.cli import _build_parser
    from cotutorial.graph_view import (
        COLOR_MODES,
        GUI_MODES,
        ResizableWorkspaceController,
        build_heyasa_workspace_state,
        compute_3pane_geometry,
        render_desktop_vm_screen,
        render_html_to_ascii,
        render_interactive_ascii_html,
    )

    assert {"full-color", "256-color", "ansi16", "high-contrast", "bw"} <= set(COLOR_MODES)
    assert {"desktop", "html", "semantic"} <= set(GUI_MODES)

    tut = _gui_tutorial_dict()
    html_sample = "<main><h1>Portal Offer</h1><button id='go'>Run Scenario</button></main>"
    split_3pane = render_split_graph_view(
        tut,
        {},
        ["Step 1 running", "Step 2 queued"],
        total_width=100,
        total_height=22,
        x_split=0.55,
        y_split=0.45,
        color_mode="high-contrast",
        gui_mode="html",
        use_ansi=False,
        gui_state={"enabled": True, "display": ":100", "url": "https://digitname.com/", "html": html_sample},
    )
    assert "◉" in split_3pane
    assert "Portal Offer" in split_3pane or "PORTAL OFFER" in split_3pane

    desktop_res = render_desktop_vm_screen(
        _make_test_png_rgb(48, 24),
        cols=60,
        rows=14,
        window_title="Twinerd VM Desktop",
        elements=[{"role": "button", "text": "Launch VM", "x": 40, "y": 40, "w": 120, "h": 28}],
        color_mode="bw",
        use_ansi=False,
    )
    assert "Twinerd VM Desktop" in desktop_res["text"]

    html_res = render_html_to_ascii(html_sample, cols=64, rows=12, color_mode="full-color")
    assert "Portal Offer" in html_res["text"] or "PORTAL OFFER" in html_res["text"]
    rendered_html = render_interactive_ascii_html(
        [{"role": "h1", "text": "Portal Offer", "x": 10, "y": 10, "w": 200, "h": 30}],
        title="Portal Offer",
        theme="high-contrast",
    )
    assert "Portal Offer" in rendered_html and "dn-ascii" in rendered_html

    ws_state = build_heyasa_workspace_state(preset="twinerd-heyasa", x_split=0.55, y_split=0.45, color_mode="high-contrast")
    assert ws_state["schema"] == "willcore.workspace-state/v1"
    ctrl = ResizableWorkspaceController(x_split=0.55, y_split=0.45, color_mode="high-contrast")
    geom = compute_3pane_geometry(100, 24, x_split=ctrl.x_split, y_split=ctrl.y_split)
    assert geom.split_x > 40

    parser = _build_parser()
    parsed_run = parser.parse_args(
        ["run", "demo", "-g", "--theme", "high-contrast", "--gui-mode", "html", "--x-split", "0.55", "--y-split", "0.45"]
    )
    assert parsed_run.theme == "high-contrast"
    assert parsed_run.gui_mode == "html"
    assert parsed_run.x_split == pytest.approx(0.55)
    assert parsed_run.y_split == pytest.approx(0.45)

    parsed_plan = parser.parse_args(["plan", "demo", "-g", "--theme", "bw", "--x-split", "0.60", "--y-split", "0.50"])
    assert parsed_plan.theme == "bw" and parsed_plan.x_split == pytest.approx(0.60)


def test_export_ascii_html_snapshot_and_heyasa_state_cli_flags(tmp_path) -> None:
    import json
    from cotutorial.cli import _build_parser, _main
    from cotutorial.graph_view import export_ascii_html_snapshot, export_heyasa_workspace_state

    tut = _gui_tutorial_dict()
    html_out = export_ascii_html_snapshot(
        tut,
        out_path=tmp_path / "sub" / "snap.html",
        theme="high-contrast",
    )
    assert html_out.is_file()
    html_body = html_out.read_text(encoding="utf-8")
    assert "dn-ascii" in html_body
    assert "step-" in html_body or tut["title"] in html_body

    state_out = export_heyasa_workspace_state(
        out_path=tmp_path / "sub" / "heyasa_state.json",
        preset="twinerd-heyasa",
        color_mode="bw",
        x_split=0.58,
        y_split=0.42,
    )
    assert state_out.is_file()
    state_obj = json.loads(state_out.read_text(encoding="utf-8"))
    assert state_obj["schema"] == "willcore.workspace-state/v1"
    assert state_obj["preset"] == "twinerd-heyasa"
    assert state_obj["color_mode"] == "bw"

    parser = _build_parser()
    for sub in ("plan", "run"):
        parsed = parser.parse_args(
            [sub, "github-app-install-lockerless", "--ascii-html-out", str(html_out), "--heyasa-state-out", str(state_out)]
        )
        assert parsed.ascii_html_out == str(html_out)
        assert parsed.heyasa_state_out == str(state_out)

    cli_html = tmp_path / "cli_plan.html"
    cli_state = tmp_path / "cli_heyasa.json"
    rc = _main([
        "plan",
        "github-app-install-lockerless",
        "-g",
        "--theme",
        "full-color",
        "--x-split",
        "0.58",
        "--ascii-html-out",
        str(cli_html),
        "--heyasa-state-out",
        str(cli_state),
    ])
    assert rc == 0
    assert cli_html.is_file() and "dn-ascii" in cli_html.read_text(encoding="utf-8")
    assert cli_state.is_file() and json.loads(cli_state.read_text(encoding="utf-8"))["schema"] == "willcore.workspace-state/v1"

