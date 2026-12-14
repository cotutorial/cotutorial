"""Thin REUSE-011 facade delegating split-screen `--graph` / GUI preview rendering to `twinerd-tui`."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, TextIO

from cotutorial import redact_secrets
from cotutorial._compiled import reduce_run_state
from cotutorial.models import Tutorial, TutorialRun
from cotutorial.screen_ocr import _ensure_twinerd_tui, extract_ocr_ui_elements

_tui = _ensure_twinerd_tui()

from twinerd_tui.dag_panel import (  # noqa: E402,F401
    SplitGraphLiveRenderer as _BaseSplitGraphLiveRenderer,
    _clip_line,
    _pad_right,
    _strip_ansi,
    _visible_len,
    _wrap_plain_line,
    analyze_dag,
    compute_split_widths,
    detect_terminal_size,
    wrap_log_lines,
)
from twinerd_tui.dag_panel import render_dag_panel as _tui_render_dag_panel  # noqa: E402
from twinerd_tui.dag_panel import render_split_graph_view as _tui_render_split_graph_view  # noqa: E402
from twinerd_tui.gui_panel import extract_gui_screen_state as _tui_extract_gui_screen_state  # noqa: E402
from twinerd_tui.gui_panel import is_gui_context as _tui_is_gui_context  # noqa: E402
from twinerd_tui.gui_panel import render_gui_preview_panel as _tui_render_gui_preview_panel  # noqa: E402
from twinerd_tui.html_ascii import render_html_to_ascii, render_interactive_ascii_html  # noqa: E402,F401
from twinerd_tui.png import _decode_png_rgb, render_png_to_canvas  # noqa: E402,F401
from twinerd_tui.resizable_layout import (  # noqa: E402,F401
    ResizableWorkspaceController,
    build_heyasa_workspace_state,
    compute_3pane_geometry,
)
from twinerd_tui.semantic_render import render_desktop_vm_screen  # noqa: E402,F401
from twinerd_tui.themes import COLOR_MODES, GUI_MODES  # noqa: E402,F401


def _ocr_adapter(raw: bytes, **kw: Any) -> Dict[str, Any]:
    kw.pop("redactor", None)
    return extract_ocr_ui_elements(raw, **kw)


def capture_live_cdp_preview(ws_url: str, *, timeout: float = 1.5) -> Dict[str, Any]:
    """Capture a transient in-memory viewport screenshot + DOM semantic layout + URL/title over CDP."""
    try:
        from cotutorial.twinerd_executor import _cdp_rpc_session, _eval_value

        return _tui.capture_live_cdp_preview(
            ws_url, timeout=timeout, rpc_session=_cdp_rpc_session, eval_fn=_eval_value, redactor=redact_secrets
        )
    except Exception:
        return {}


def is_gui_context(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]] = None, *, gui_state: Optional[Dict[str, Any]] = None
) -> bool:
    return _tui_is_gui_context(tutorial, step_results, gui_state=gui_state)


def extract_gui_screen_state(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]] = None, *,
    active_step_id: Optional[str] = None, gui_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return _tui_extract_gui_screen_state(tutorial, step_results, active_step_id=active_step_id, gui_state=gui_state, redactor=redact_secrets)


def render_gui_preview_panel(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]] = None, *,
    width: int, height: int = 12, active_step_id: Optional[str] = None, gui_state: Optional[Dict[str, Any]] = None,
    use_ansi: bool = False, color_mode: str = "auto", gui_mode: Optional[str] = None,
) -> List[str]:
    return _tui_render_gui_preview_panel(
        tutorial, step_results, width=width, height=height, active_step_id=active_step_id,
        gui_state=gui_state, use_ansi=use_ansi, color_mode=color_mode, gui_mode=gui_mode,
        redactor=redact_secrets, ocr_extractor=_ocr_adapter,
    )


def analyze_tutorial_dag(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]] = None, *, active_step_id: Optional[str] = None
) -> Dict[str, Any]:
    return analyze_dag(tutorial, step_results, active_step_id=active_step_id, reducer=reduce_run_state)


def render_dag_panel(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]] = None, *,
    width: int, active_step_id: Optional[str] = None, use_ansi: bool = False,
    max_tree_rows: Optional[int] = None, max_total_rows: Optional[int] = None, elapsed_seconds: Optional[float] = None,
) -> List[str]:
    return _tui_render_dag_panel(
        tutorial, step_results, width=width, active_step_id=active_step_id, use_ansi=use_ansi,
        max_tree_rows=max_tree_rows, max_total_rows=max_total_rows, elapsed_seconds=elapsed_seconds, reducer=reduce_run_state,
    )


def render_split_graph_view(
    tutorial: Dict[str, Any] | Tutorial, step_results: Optional[Dict[str, Dict[str, Any]]], left_lines: Sequence[str], *,
    active_step_id: Optional[str] = None, total_width: Optional[int] = None, total_height: Optional[int] = None,
    graph_ratio: float = 0.40, use_ansi: bool = False, viewport_height: Optional[int] = None,
    gui_state: Optional[Dict[str, Any]] = None, show_gui: Optional[bool] = None, elapsed_seconds: Optional[float] = None,
    color_mode: str = "auto", gui_mode: Optional[str] = None,
    x_split: Optional[float] = None, y_split: float = 0.50, show_handle: Optional[bool] = None,
) -> str:
    return _tui_render_split_graph_view(
        tutorial, step_results, left_lines, active_step_id=active_step_id, total_width=total_width,
        total_height=total_height, graph_ratio=graph_ratio, use_ansi=use_ansi, viewport_height=viewport_height,
        gui_state=gui_state, show_gui=show_gui, elapsed_seconds=elapsed_seconds,
        color_mode=color_mode, gui_mode=gui_mode, x_split=x_split, y_split=y_split, show_handle=show_handle,
        redactor=redact_secrets, reducer=reduce_run_state,
    )


def format_run_report_graph(
    tut: Tutorial, run: TutorialRun, *, report_text: Optional[str] = None, extra_log_lines: Optional[Sequence[str]] = None,
    total_width: Optional[int] = None, graph_ratio: float = 0.40, use_ansi: bool = False,
    active_step_id: Optional[str] = None, gui_state: Optional[Dict[str, Any]] = None, show_gui: Optional[bool] = None,
    color_mode: str = "auto", gui_mode: Optional[str] = None,
    x_split: Optional[float] = None, y_split: float = 0.50, show_handle: Optional[bool] = None,
) -> str:
    from cotutorial.twinerd_executor import sanitize_tutorial_dict_for_display

    if report_text is None:
        from cotutorial.runner import format_run_report

        report_text = format_run_report(tut, run)
    left_lines = report_text.splitlines() + ([str(x) for x in extra_log_lines] if extra_log_lines else [])
    return render_split_graph_view(
        sanitize_tutorial_dict_for_display(tut.to_dict()), run.step_results, left_lines,
        active_step_id=active_step_id, total_width=total_width, graph_ratio=graph_ratio,
        use_ansi=use_ansi, gui_state=gui_state, show_gui=show_gui,
        color_mode=color_mode, gui_mode=gui_mode, x_split=x_split, y_split=y_split, show_handle=show_handle,
    )


def format_plan_graph(
    tut: Tutorial, waves: Sequence[Dict[str, Any]], *, extra_log_lines: Optional[Sequence[str]] = None,
    total_width: Optional[int] = None, graph_ratio: float = 0.40, use_ansi: bool = False,
    gui_state: Optional[Dict[str, Any]] = None, show_gui: Optional[bool] = None,
    color_mode: str = "auto", gui_mode: Optional[str] = None,
    x_split: Optional[float] = None, y_split: float = 0.50, show_handle: Optional[bool] = None,
) -> str:
    left_lines = [f"Tutorial: {tut.id} (plan_hash=sha256:{tut.plan_hash})"]
    left_lines.extend(f"  wave {w['wave']}: [{w['actor']:<7}] {w['id']} -> {w['next_state']}" for w in waves)
    if extra_log_lines:
        left_lines.extend(str(item) for item in extra_log_lines)
    return render_split_graph_view(
        tut.to_dict(), {}, left_lines, total_width=total_width, graph_ratio=graph_ratio,
        use_ansi=use_ansi, gui_state=gui_state, show_gui=show_gui,
        color_mode=color_mode, gui_mode=gui_mode, x_split=x_split, y_split=y_split, show_handle=show_handle,
    )


class SplitGraphLiveRenderer(_BaseSplitGraphLiveRenderer):
    def __init__(
        self, *, stream: Optional[TextIO] = None, total_width: Optional[int] = None, graph_ratio: float = 0.40,
        use_ansi: Optional[bool] = None, gui_enabled: bool = False, gui_mode: Optional[str] = None,
        color_mode: str = "auto", x_split: Optional[float] = None, y_split: float = 0.50, show_handle: Optional[bool] = None,
    ) -> None:
        super().__init__(
            stream=stream, total_width=total_width, graph_ratio=graph_ratio, use_ansi=use_ansi,
            gui_enabled=gui_enabled, gui_mode=gui_mode, color_mode=color_mode,
            x_split=x_split, y_split=y_split, show_handle=show_handle,
            redactor=redact_secrets, reducer=reduce_run_state,
        )


def _normalize_ascii_html_theme(theme: str) -> str:
    raw = (theme or "full-color").strip().lower()
    if raw in ("full-color", "high-contrast", "bw", "ansi16", "desktop-vm"):
        return raw
    if raw in ("auto", "256-color"):
        return "full-color"
    return "full-color"


def _build_tutorial_ui_elements(
    tut_dict: Dict[str, Any],
    run: Optional[TutorialRun],
) -> List[Dict[str, Any]]:
    step_results = dict(getattr(run, "step_results", None) or {})
    title = str(tut_dict.get("title") or tut_dict.get("id") or "Cotutorial Workflow")
    elements: List[Dict[str, Any]] = [
        {"role": "h1", "text": title, "x": 32, "y": 24, "w": 640, "h": 36, "bold": True},
    ]
    if run is not None:
        elements.append({
            "role": "status",
            "text": f"Status: {run.overall_status}",
            "x": 32,
            "y": 70,
            "w": 360,
            "h": 28,
        })
    y = 112
    for idx, step in enumerate(tut_dict.get("steps") or [], 1):
        if not isinstance(step, dict):
            continue
        sid = str(step.get("id") or f"step-{idx}")
        st = str((step_results.get(sid) or {}).get("status") or "pending")
        label = str(step.get("title") or sid)
        elements.append({
            "role": "button",
            "text": f"{idx}. [{st}] {label}",
            "x": 32,
            "y": y,
            "w": 680,
            "h": 28,
            "selector": f"#step-{sid}",
            "active": st in ("running", "awaiting_human"),
        })
        y += 38
    return elements


def export_ascii_html_snapshot(
    tutorial: Dict[str, Any] | Tutorial,
    run: Optional[TutorialRun] = None,
    *,
    out_path: str | Path,
    gui_state: Optional[Dict[str, Any]] = None,
    theme: str = "full-color",
) -> Path:
    """Export an interactive HTML+CSS+JS ASCII Web Browser snapshot for a tutorial/run."""
    tut_dict = tutorial.to_dict() if isinstance(tutorial, Tutorial) else dict(tutorial)
    gs = dict(gui_state or {})
    elements = gs.get("dom_elements") or gs.get("elements")
    if not isinstance(elements, list) or not elements:
        elements = _build_tutorial_ui_elements(tut_dict, run)
    png_bytes = gs.get("png_bytes")
    if png_bytes is None and isinstance(gs.get("png_base64"), str) and gs["png_base64"]:
        try:
            png_bytes = base64.b64decode(gs["png_base64"])
        except Exception:
            png_bytes = None
    html_doc = render_interactive_ascii_html(
        elements,
        title=str(tut_dict.get("title") or tut_dict.get("id") or "Cotutorial ASCII Snapshot"),
        url=str(gs.get("url") or ""),
        theme=_normalize_ascii_html_theme(theme),
        page_bg_rgb=gs.get("page_bg_rgb"),
        png_bytes=png_bytes,
    )
    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html_doc, encoding="utf-8")
    return target


def export_heyasa_workspace_state(
    *,
    out_path: str | Path,
    preset: str = "twinerd-heyasa",
    color_mode: str = "full-color",
    x_split: Optional[float] = None,
    y_split: float = 0.50,
) -> Path:
    """Export a ``willcore.workspace-state/v1`` JSON file compatible with ``shellmux --state-file``."""
    cm = "full-color" if color_mode == "auto" else color_mode
    payload = build_heyasa_workspace_state(
        preset=preset,
        x_split=(0.60 if x_split is None else float(x_split)),
        y_split=float(y_split),
        color_mode=cm,
    )
    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target
