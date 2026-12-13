"""Split-screen terminal view: left (~60%) logs, right (~40%) DAG & optional GUI screen preview."""

from __future__ import annotations

import os
import re
import shutil
import signal
import struct
import sys
import threading
import time
import zlib
from typing import Any, Dict, Iterable, List, Optional, Sequence, TextIO, Tuple

from cotutorial import redact_secrets
from cotutorial._compiled import reduce_run_state
from cotutorial.models import Tutorial, TutorialRun

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

_STATUS_GLYPH: Dict[str, str] = {
    "passed": "✓",
    "completed": "✓",
    "running": "▶",
    "awaiting_human": "⏸",
    "failed": "✗",
    "skipped": "⊘",
    "pending": "○",
}

_STATUS_ANSI: Dict[str, str] = {
    "passed": "\x1b[32m",
    "completed": "\x1b[32m",
    "running": "\x1b[1;36m",
    "awaiting_human": "\x1b[33m",
    "failed": "\x1b[1;31m",
    "skipped": "\x1b[90m",
    "pending": "\x1b[2m",
}

_GUI_ACTION_NAMES = frozenset({
    "navigate",
    "wait_selector",
    "click",
    "fill",
    "select",
    "check",
    "assert_text",
    "wait",
    "screenshot",
    "eval",
    "kvm_observe",
    "desktop_observe",
    "kvm_click",
    "desktop_click",
    "kvm_drag",
    "desktop_drag",
    "kvm_scroll",
    "desktop_scroll",
    "kvm_type",
    "text_insert",
    "kvm_key",
    "keyboard_press",
    "kvm_wait",
    "desktop_wait",
    "kvm_demo",
})

_LUMA_RAMP = " ·░▒▓█"

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"
_YELLOW = "\x1b[33m"
_GREEN = "\x1b[32m"
_RED = "\x1b[31m"


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _visible_len(text: str) -> int:
    return len(_strip_ansi(text))


def _clip_line(text: str, width: int) -> str:
    """Clip plain or ANSI-styled text cleanly to `width` visible columns."""
    if width <= 0:
        return ""
    plain = _strip_ansi(text)
    if len(plain) <= width:
        return text
    if width <= 1:
        return plain[:width]
    target = width - 1
    out: List[str] = []
    vis = 0
    i = 0
    has_ansi = False
    while i < len(text) and vis < target:
        m = _ANSI_RE.match(text, i)
        if m:
            out.append(m.group(0))
            has_ansi = True
            i = m.end()
            continue
        out.append(text[i])
        vis += 1
        i += 1
    out.append("…")
    if has_ansi:
        out.append(_RESET)
    return "".join(out)


def _pad_right(text: str, width: int) -> str:
    clipped = _clip_line(text, width)
    pad = max(0, width - _visible_len(clipped))
    return clipped + (" " * pad)


def _wrap_plain_line(text: str, width: int) -> List[str]:
    """Wrap one logical line cleanly to `width` columns while preserving indentation hints."""
    clean = _strip_ansi(text.rstrip("\r\n"))
    if width <= 1:
        return [clean[: max(1, width)]]
    if not clean:
        return [""]
    if len(clean) <= width:
        return [clean]
    out: List[str] = []
    remaining = clean
    first = True
    cont_indent = "  " if width >= 12 else ""
    while len(remaining) > width:
        chunk_limit = width if first else max(4, width - len(cont_indent))
        if len(remaining) <= chunk_limit:
            break
        split_at = remaining.rfind(" ", 1, chunk_limit + 1)
        if split_at <= 0:
            split_at = chunk_limit
        head = remaining[:split_at].rstrip()
        tail = remaining[split_at:].lstrip()
        out.append(head if first else (cont_indent + head))
        remaining = tail
        first = False
    if remaining:
        out.append(remaining if first else (cont_indent + remaining))
    return out or [""]


def wrap_log_lines(lines: Iterable[str], width: int) -> List[str]:
    """Wrap raw log lines into lines fitting `width` visible columns."""
    wrapped: List[str] = []
    for raw in lines:
        for physical in str(raw).splitlines() or [""]:
            wrapped.extend(_wrap_plain_line(physical, width))
    return wrapped or [""]


def detect_terminal_size(stream: Optional[TextIO] = None) -> Tuple[int, int]:
    """Return live `(columns, lines)` prioritizing kernel TTY ioctl over stale env vars."""
    candidates: List[TextIO] = []
    if stream is not None:
        candidates.append(stream)
    candidates.extend([sys.stdout, sys.stderr])
    for cand in candidates:
        try:
            if getattr(cand, "isatty", lambda: False)():
                fd = cand.fileno()
                sz = os.get_terminal_size(fd)
                if sz.columns > 0 and sz.lines > 0:
                    return int(sz.columns), int(sz.lines)
        except (OSError, ValueError, AttributeError):
            continue

    fallback = shutil.get_terminal_size(fallback=(120, 36))
    env_cols = os.environ.get("COLUMNS", "").strip()
    env_lines = os.environ.get("LINES", "").strip()
    cols = int(env_cols) if (env_cols.isdigit() and int(env_cols) > 0) else int(fallback.columns)
    lines = int(env_lines) if (env_lines.isdigit() and int(env_lines) > 0) else int(fallback.lines)
    return cols, lines


def compute_split_widths(
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
    stream: Optional[TextIO] = None,
) -> Tuple[int, int, int]:
    """Return `(left_width, right_width, resolved_total_width)` with ~40% assigned to the graph."""
    if total_width is None:
        cols, _lines = detect_terminal_size(stream)
    else:
        cols = int(total_width)
    resolved_total = max(64, cols)
    ratio = min(0.55, max(0.30, float(graph_ratio)))
    sep_width = 3  # " │ "
    available = resolved_total - sep_width
    right_width = int(round(available * ratio))
    right_width = max(26, min(available - 24, right_width))
    left_width = available - right_width
    return left_width, right_width, resolved_total


def _normalize_tutorial_dict(tutorial: Dict[str, Any] | Tutorial) -> Dict[str, Any]:
    if isinstance(tutorial, Tutorial):
        return tutorial.to_dict()
    return dict(tutorial)


# ---------------------------------------------------------------------------
# Pure-stdlib PNG decoding & pseudo-graphical raster mosaic
# ---------------------------------------------------------------------------


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgb(png_bytes: bytes) -> Optional[Tuple[int, int, bytes]]:
    """Decode an 8-bit non-interlaced PNG buffer into `(width, height, rgb_bytes)` using stdlib only."""
    if not isinstance(png_bytes, (bytes, bytearray)) or len(png_bytes) < 33:
        return None
    if bytes(png_bytes[:8]) != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    saw_ihdr = False
    palette: bytes = b""
    idat_parts: List[bytes] = []

    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = bytes(png_bytes[pos + 4 : pos + 8])
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > len(png_bytes):
            return None
        cdata = bytes(png_bytes[data_start:data_end])
        pos = data_end + 4  # skip CRC
        if ctype == b"IHDR":
            if len(cdata) != 13:
                return None
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", cdata)
            if width <= 0 or height <= 0 or bit_depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                return None
            saw_ihdr = True
        elif ctype == b"PLTE":
            palette = cdata
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break

    if not saw_ihdr or not idat_parts:
        return None
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    bpp = bpp_map.get(color_type)
    if bpp is None:
        return None
    if color_type == 3 and len(palette) < 3:
        return None

    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error:
        return None

    stride = width * bpp
    expected_len = height * (1 + stride)
    if len(raw) < expected_len:
        return None

    prev_row = bytearray(stride)
    rgb = bytearray(width * height * 3)
    in_off = 0
    out_off = 0
    for _y in range(height):
        ftype = raw[in_off]
        in_off += 1
        row = bytearray(raw[in_off : in_off + stride])
        in_off += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev_row[i]
                row[i] = (row[i] + ((a + b) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev_row[i]
                c = prev_row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth_predictor(a, b, c)) & 0xFF
        elif ftype != 0:
            return None

        if color_type == 2:
            rgb[out_off : out_off + width * 3] = row
            out_off += width * 3
        elif color_type == 6:
            for x in range(0, stride, 4):
                rgb[out_off] = row[x]
                rgb[out_off + 1] = row[x + 1]
                rgb[out_off + 2] = row[x + 2]
                out_off += 3
        elif color_type == 0:
            for x in range(width):
                v = row[x]
                rgb[out_off] = v
                rgb[out_off + 1] = v
                rgb[out_off + 2] = v
                out_off += 3
        elif color_type == 4:
            for x in range(0, stride, 2):
                v = row[x]
                rgb[out_off] = v
                rgb[out_off + 1] = v
                rgb[out_off + 2] = v
                out_off += 3
        else:  # palette (color_type == 3)
            max_idx = len(palette) // 3 - 1
            for x in range(width):
                idx = min(row[x], max_idx) * 3
                rgb[out_off] = palette[idx]
                rgb[out_off + 1] = palette[idx + 1]
                rgb[out_off + 2] = palette[idx + 2]
                out_off += 3

        prev_row = row

    return width, height, bytes(rgb)


def render_png_to_canvas(
    png_bytes: bytes,
    *,
    cols: int,
    rows: int,
    use_ansi: bool = False,
    cursor_xy: Optional[Tuple[int, int]] = None,
    screen_wh: Optional[Tuple[int, int]] = None,
) -> Optional[List[str]]:
    """Downsample a PNG screenshot proportionally into terminal pseudo-graphics (24-bit half-blocks or luma ramp)."""
    decoded = _decode_png_rgb(png_bytes)
    if decoded is None or cols <= 0 or rows <= 0:
        return None
    src_w, src_h, rgb = decoded

    # Terminal cells are ~1:2 (width:height), so effective pixel capacity is `(cols, rows * 2)`.
    target_aspect = src_w / max(1, src_h)
    canvas_aspect = cols / max(1, rows * 2)
    if canvas_aspect > target_aspect * 1.30:
        fit_cols = max(8, min(cols, int(round((rows * 2) * target_aspect * 1.15))))
        fit_rows = rows
    elif target_aspect > canvas_aspect * 1.30:
        fit_cols = cols
        fit_rows = max(2, min(rows, int(round((cols / max(0.25, target_aspect / 1.15)) / 2))))
    else:
        fit_cols, fit_rows = cols, rows

    pad_left = max(0, (cols - fit_cols) // 2)
    pad_top = max(0, (rows - fit_rows) // 2)

    cursor_cell: Optional[Tuple[int, int]] = None
    if cursor_xy is not None:
        ref_w = max(1, int((screen_wh[0] if screen_wh and screen_wh[0] > 0 else src_w) or src_w))
        ref_h = max(1, int((screen_wh[1] if screen_wh and screen_wh[1] > 0 else src_h) or src_h))
        cx = pad_left + max(0, min(fit_cols - 1, int(round((cursor_xy[0] / ref_w) * max(1, fit_cols - 1)))))
        cy = pad_top + max(0, min(fit_rows - 1, int(round((cursor_xy[1] / ref_h) * max(1, fit_rows - 1)))))
        cursor_cell = (cx, cy)

    def _sample(sx: int, sy: int) -> Tuple[int, int, int]:
        px = max(0, min(src_w - 1, sx))
        py = max(0, min(src_h - 1, sy))
        off = (py * src_w + px) * 3
        return rgb[off], rgb[off + 1], rgb[off + 2]

    lines: List[str] = []
    if use_ansi:
        v_rows = fit_rows * 2
        matte_left = f"\x1b[48;2;16;20;28m{' ' * pad_left}{_RESET}" if pad_left > 0 else ""
        pad_right = max(0, cols - pad_left - fit_cols)
        matte_right = f"\x1b[48;2;16;20;28m{' ' * pad_right}{_RESET}" if pad_right > 0 else ""
        blank_row = f"\x1b[48;2;16;20;28m{' ' * cols}{_RESET}"
        for r in range(rows):
            if r < pad_top or r >= pad_top + fit_rows:
                lines.append(blank_row)
                continue
            ir = r - pad_top
            top_y = int(((ir * 2 + 0.5) / v_rows) * src_h)
            bot_y = int(((ir * 2 + 1.5) / v_rows) * src_h)
            parts: List[str] = [matte_left] if matte_left else []
            for ic in range(fit_cols):
                c = pad_left + ic
                if cursor_cell == (c, r):
                    parts.append("\x1b[1;97;41m⌖" + _RESET)
                    continue
                sx = int(((ic + 0.5) / fit_cols) * src_w)
                tr, tg, tb = _sample(sx, top_y)
                br, bg, bb = _sample(sx, bot_y)
                parts.append(f"\x1b[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀")
            parts.append(_RESET)
            if matte_right:
                parts.append(matte_right)
            lines.append("".join(parts))
        return lines

    ramp_max = len(_LUMA_RAMP) - 1
    pad_right = max(0, cols - pad_left - fit_cols)
    for r in range(rows):
        if r < pad_top or r >= pad_top + fit_rows:
            lines.append(" " * cols)
            continue
        ir = r - pad_top
        sy = int(((ir + 0.5) / fit_rows) * src_h)
        chars: List[str] = [" " * pad_left] if pad_left > 0 else []
        for ic in range(fit_cols):
            c = pad_left + ic
            if cursor_cell == (c, r):
                chars.append("⌖")
                continue
            sx = int(((ic + 0.5) / fit_cols) * src_w)
            rv, gv, bv = _sample(sx, sy)
            luma = (0.299 * rv + 0.587 * gv + 0.114 * bv) / 255.0
            idx = max(0, min(ramp_max, int(round(luma * ramp_max))))
            chars.append(_LUMA_RAMP[idx])
        if pad_right > 0:
            chars.append(" " * pad_right)
        lines.append("".join(chars))
    return lines


def capture_live_cdp_preview(ws_url: str, *, timeout: float = 1.5) -> Dict[str, Any]:
    """Capture a transient in-memory viewport screenshot + DOM semantic layout + URL/title over CDP; never persists."""
    import base64

    try:
        from cotutorial.screen_ocr import normalize_ui_elements
        from cotutorial.twinerd_executor import _cdp_rpc_session, _eval_value

        _dom_js = (
            "(() => {"
            "const vw = Number(window.innerWidth||0), vh = Number(window.innerHeight||0);"
            "const els = []; const seen = new Set();"
            "const sel = 'h1,h2,h3,h4,nav button,nav a,[role=\"tab\"],button,[role=\"button\"],input,select,textarea,label,[role=\"status\"],[role=\"alert\"],.alert,#dn-msg,legend,th,strong,a';"
            "for (const node of document.querySelectorAll(sel)) {"
            "  if (els.length >= 64) break;"
            "  const st = window.getComputedStyle(node);"
            "  if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;"
            "  const r = node.getBoundingClientRect();"
            "  if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.right < 0 || (vw > 0 && r.left > vw) || (vh > 0 && r.top > vh)) continue;"
            "  const tag = (node.tagName || '').toLowerCase();"
            "  const rAttr = (node.getAttribute('role') || '').toLowerCase();"
            "  const cls = String(node.className || '').toLowerCase();"
            "  let role = 'text';"
            "  if (tag === 'h1') role = 'h1';"
            "  else if (tag === 'h2' || tag === 'h3' || tag === 'h4' || tag === 'legend') role = 'h2';"
            "  else if (rAttr === 'tab' || node.closest('nav') && (tag === 'button' || tag === 'a') || cls.includes('tab')) role = 'tab';"
            "  else if (tag === 'button' || rAttr === 'button' || cls.includes('btn')) role = 'button';"
            "  else if (tag === 'select') role = 'select';"
            "  else if (tag === 'input' || tag === 'textarea') role = 'input';"
            "  else if (rAttr === 'status' || rAttr === 'alert' || cls.includes('alert') || node.id === 'dn-msg') role = 'status';"
            "  else if (tag === 'a') role = 'link';"
            "  else if (tag === 'label' || tag === 'th') role = 'label';"
            "  let txt = '';"
            "  if (role === 'input' || role === 'select') {"
            "    const itype = String(node.getAttribute('type') || '').toLowerCase();"
            "    const nm = String(node.getAttribute('name') || node.id || '').toLowerCase();"
            "    const isSecret = itype === 'password' || /token|secret|pass|cookie|auth|key/.test(nm);"
            "    if (tag === 'select') { const opt = node.options && node.selectedIndex >= 0 ? node.options[node.selectedIndex] : null; txt = (opt && opt.text) || node.getAttribute('name') || ''; }"
            "    else { const v = isSecret ? (node.value ? '***' : '') : String(node.value || ''); txt = v || String(node.getAttribute('placeholder') || node.getAttribute('aria-label') || node.getAttribute('name') || ''); }"
            "  } else {"
            "    txt = String(node.innerText || node.textContent || node.getAttribute('aria-label') || '');"
            "  }"
            "  txt = txt.replace(/\\s+/g, ' ').trim().slice(0, 96);"
            "  if (!txt) continue;"
            "  const key = role + '|' + Math.round(r.left/4) + '|' + Math.round(r.top/4) + '|' + txt;"
            "  if (seen.has(key)) continue; seen.add(key);"
            "  const active = node === document.activeElement || node.getAttribute('aria-selected') === 'true' || cls.includes('active');"
            "  const fpx = parseFloat(st.fontSize || '14') || 14;"
            "  const bold = (parseInt(st.fontWeight || '400', 10) || 400) >= 600;"
            "  els.push({role, text: txt, x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), font_px: fpx, bold, active});"
            "}"
            "return {href: String(location.href||''), title: String(document.title||''), vw, vh, els};"
            "})()"
        )

        def _grab(rpc: Any) -> Dict[str, Any]:
            info = _eval_value(rpc, _dom_js) or {}
            shot = rpc("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            b64 = str((shot.get("result") or {}).get("data") or "")
            raw = base64.b64decode(b64) if b64 else b""
            vw = int(info.get("vw") or 0)
            vh = int(info.get("vh") or 0)
            s_wh = (vw, vh) if (vw > 0 and vh > 0) else None
            dom_elements = normalize_ui_elements(info.get("els") or [], screen_wh=s_wh)
            return {
                "url": str(info.get("href") or ""),
                "title": str(info.get("title") or ""),
                "screen_wh": s_wh,
                "dom_elements": dom_elements if dom_elements else None,
                "png_bytes": raw if raw else None,
            }

        return _cdp_rpc_session(ws_url, _grab, timeout=timeout)
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# GUI context detection & screen state extraction
# ---------------------------------------------------------------------------


def _extract_step_gui_actions(step: Dict[str, Any]) -> List[Dict[str, Any]]:
    from cotutorial.twinerd_executor import _coerce_action_from_dict, decode_twinerd_action_command

    parsed: List[Dict[str, Any]] = []
    seen_commands: set[str] = set()
    for entry in step.get("actions") or []:
        if not isinstance(entry, dict):
            continue
        cmd_str = str(entry.get("cmd") or (entry.get("payload") or {}).get("command") or "").strip()
        act = _coerce_action_from_dict(entry)
        if act is not None:
            if cmd_str:
                seen_commands.add(cmd_str)
            parsed.append(act)
    for raw_cmd in step.get("bang_commands") or []:
        text = str(raw_cmd or "").strip()
        if not text or text in seen_commands:
            continue
        try:
            act = decode_twinerd_action_command(text)
        except ValueError:
            act = None
        if act is not None:
            seen_commands.add(text)
            parsed.append(act)
    return parsed


def is_gui_context(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    gui_state: Optional[Dict[str, Any]] = None,
) -> bool:
    """Return True when the run/tutorial uses a browser/desktop GUI (Twinerd, CDP, KVM, or noVNC)."""
    if gui_state:
        if gui_state.get("enabled") or gui_state.get("png_bytes") or gui_state.get("display") or gui_state.get("novnc_url"):
            return True

    results = dict(step_results or {})
    for rec in results.values():
        if not isinstance(rec, dict):
            continue
        if rec.get("executor") == "twinerd" or rec.get("display") or rec.get("novnc_url") or rec.get("vm_novnc_url") or rec.get("bound_url") or rec.get("cdp_opened"):
            return True
        for act in rec.get("actions") or []:
            if isinstance(act, dict):
                name = str(act.get("action") or "").strip().lower()
                if name in _GUI_ACTION_NAMES or name.startswith(("kvm_", "desktop_")):
                    return True

    td = _normalize_tutorial_dict(tutorial)
    for step in td.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for act in _extract_step_gui_actions(step):
            name = str(act.get("action") or "").strip().lower()
            if name in _GUI_ACTION_NAMES or name.startswith(("kvm_", "desktop_")):
                return True
        for cmd in step.get("bang_commands") or []:
            text = str(cmd or "")
            if text.startswith(("twinerd-action", "twinerd://", "cdp://", "kvm://")):
                return True
    return False


def extract_gui_screen_state(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    active_step_id: Optional[str] = None,
    gui_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble the current/latest GUI screen state (URL, display, action, selector, crosshair, PNG)."""
    td = _normalize_tutorial_dict(tutorial)
    steps = [s for s in (td.get("steps") or []) if isinstance(s, dict)]
    results = dict(step_results or {})
    g = dict(gui_state or {})

    # Determine which step best represents what is currently visible on the GUI screen.
    target_step: Optional[Dict[str, Any]] = None
    if active_step_id:
        target_step = next((s for s in steps if str(s.get("id")) == active_step_id), None)
    if target_step is None:
        for s in steps:
            st = str((results.get(str(s.get("id"))) or {}).get("status") or "pending")
            if st in ("awaiting_human", "failed"):
                target_step = s
                break
    if target_step is None:
        for s in reversed(steps):
            if str(s.get("id")) in results:
                target_step = s
                break
    if target_step is None and steps:
        target_step = steps[0]

    # Collect known URL / display / title / excerpt from any executed steps first.
    last_url = str(g.get("url") or "")
    last_display = str(g.get("display") or "")
    last_novnc = str(g.get("novnc_url") or "")
    last_share_url = str(g.get("share_url") or g.get("share_twinerd") or "")
    last_url_twinerd = str(g.get("url_twinerd") or "")
    last_share_error = str(g.get("share_error") or "")
    last_title = str(g.get("title") or "")
    last_excerpt = ""
    cursor_xy: Optional[Tuple[int, int]] = g.get("cursor_xy")
    drag_end_xy: Optional[Tuple[int, int]] = g.get("drag_end_xy")
    frame_bytes = 0
    frame_sha = ""

    for s in steps:
        sid = str(s.get("id") or "")
        rec = results.get(sid) or {}
        if isinstance(rec, dict):
            if rec.get("bound_url") and not last_url:
                last_url = str(rec["bound_url"])
            if rec.get("vm_target_url") and not last_url:
                last_url = str(rec["vm_target_url"])
            if rec.get("display"):
                last_display = str(rec["display"])
            if rec.get("novnc_url") or rec.get("vm_novnc_url"):
                last_novnc = str(rec.get("novnc_url") or rec.get("vm_novnc_url"))
            if rec.get("share_twinerd") and not last_share_url:
                last_share_url = str(rec["share_twinerd"])
            if rec.get("url_twinerd") and not last_url_twinerd:
                last_url_twinerd = str(rec["url_twinerd"])
            if rec.get("share_error") and not last_share_error:
                last_share_error = str(rec["share_error"])
            for act_res in rec.get("actions") or []:
                if not isinstance(act_res, dict):
                    continue
                act_name = str(act_res.get("action") or "").lower()
                res_obj = act_res.get("result") if isinstance(act_res.get("result"), dict) else {}
                if act_name == "navigate" and res_obj.get("href"):
                    last_url = str(res_obj["href"])
                elif act_name == "navigate" and act_res.get("url"):
                    last_url = str(act_res["url"])
                if res_obj.get("title"):
                    last_title = str(res_obj["title"])
                if res_obj.get("excerpt"):
                    last_excerpt = redact_secrets(str(res_obj["excerpt"]))
                if act_name in ("screenshot", "kvm_observe") and res_obj.get("bytes"):
                    frame_bytes = int(res_obj.get("bytes") or 0)
                    frame_sha = str(res_obj.get("sha256") or "")
                if act_name in ("kvm_click", "kvm_drag") and "x" in res_obj and "y" in res_obj:
                    cursor_xy = (int(res_obj["x"]), int(res_obj["y"]))
                    if act_name == "kvm_drag" and "to_x" in res_obj and "to_y" in res_obj:
                        drag_end_xy = (int(res_obj["to_x"]), int(res_obj["to_y"]))
        # Also peek declared navigate URLs up to target_step so we always know the active tab URL.
        for decl in _extract_step_gui_actions(s):
            if str(decl.get("action") or "").lower() == "navigate" and decl.get("url"):
                last_url = str(decl["url"])
        if target_step is not None and sid == str(target_step.get("id")):
            break

    step_id = str(target_step.get("id") or "") if target_step else ""
    step_title = str(target_step.get("title") or step_id) if target_step else ""
    t_rec = (results.get(step_id) or {}) if step_id else {}
    step_status = "running" if (active_step_id and step_id == active_step_id) else str(t_rec.get("status") or (target_step.get("status") if target_step else None) or "pending")
    if step_status == "pending" and target_step and target_step.get("actor") == "human":
        step_status = "awaiting_human"

    decl_actions = _extract_step_gui_actions(target_step) if target_step else []
    exec_actions = [a for a in (t_rec.get("actions") or []) if isinstance(a, dict)]
    primary_act: Dict[str, Any] = exec_actions[-1] if exec_actions else (decl_actions[-1] if decl_actions else {})
    act_name = str(primary_act.get("action") or ("human_gui" if target_step and target_step.get("actor") == "human" else "gui")).lower()
    selector = str(primary_act.get("selector") or "")
    contains = redact_secrets(str(primary_act.get("contains") or "")) if primary_act.get("contains") else ""
    value_hint = "<redacted>" if act_name in ("fill", "kvm_type", "text_insert") else ""
    if act_name == "eval" and not selector:
        selector = "<js eval>"
    if act_name in ("kvm_click", "desktop_click", "kvm_drag", "desktop_drag"):
        ax = primary_act.get("x") or (primary_act.get("result") or {}).get("x")
        ay = primary_act.get("y") or (primary_act.get("result") or {}).get("y")
        if ax is not None and ay is not None:
            cursor_xy = (int(ax), int(ay))
        tox = primary_act.get("to_x") or (primary_act.get("result") or {}).get("to_x")
        toy = primary_act.get("to_y") or (primary_act.get("result") or {}).get("to_y")
        if tox is not None and toy is not None:
            drag_end_xy = (int(tox), int(toy))

    if g.get("url"):
        last_url = str(g["url"])
    if g.get("title"):
        last_title = str(g["title"])

    return {
        "display": last_display or ":100",
        "url": last_url or "about:blank",
        "title": last_title or step_title or "GUI Viewport",
        "novnc_url": last_novnc,
        "share_url": last_share_url,
        "url_twinerd": last_url_twinerd,
        "share_error": last_share_error,
        "step_id": step_id,
        "step_title": step_title,
        "status": step_status,
        "action": act_name,
        "selector": selector,
        "contains": contains,
        "value_hint": value_hint,
        "excerpt": last_excerpt or redact_secrets(str(t_rec.get("message") or "")),
        "cursor_xy": cursor_xy,
        "drag_end_xy": drag_end_xy,
        "screen_wh": g.get("screen_wh"),
        "png_bytes": g.get("png_bytes"),
        "dom_elements": g.get("dom_elements"),
        "ocr_elements": g.get("ocr_elements"),
        "gui_mode": str(g.get("gui_mode") or os.environ.get("COTUTORIAL_GUI_MODE") or "semantic").strip().lower(),
        "frame_bytes": frame_bytes,
        "frame_sha256": frame_sha,
    }


def render_gui_preview_panel(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    width: int,
    height: int = 12,
    active_step_id: Optional[str] = None,
    gui_state: Optional[Dict[str, Any]] = None,
    use_ansi: bool = False,
) -> List[str]:
    """Render the bottom-right GUI monitor (`semantic` DOM+OCR layout, `ocr`, `pixels`, or `wireframe`)."""
    from cotutorial.screen_ocr import (
        extract_ocr_ui_elements,
        fuse_dom_and_ocr_elements,
        normalize_ui_elements,
        render_semantic_screen,
    )

    w = max(26, width)
    inner_w = w - 2
    total_h = max(8, height)
    inner_rows_budget = max(4, total_h - 3)  # top border + N canvas rows + status bar + bottom border

    state = extract_gui_screen_state(tutorial, step_results, active_step_id=active_step_id, gui_state=gui_state)
    gui_mode = state.get("gui_mode") or "semantic"
    if gui_mode not in ("semantic", "ocr", "pixels", "wireframe"):
        gui_mode = "semantic"
    link_url = state["share_url"] or state["novnc_url"]
    has_link_row = bool(link_url) and inner_rows_budget >= 4
    canvas_rows_budget = (inner_rows_budget - 1) if has_link_row else inner_rows_budget
    status = state["status"]
    glyph = _STATUS_GLYPH.get(status, "○")
    action = state["action"].upper()
    url_short = _clip_line(state["url"], max(8, inner_w - 11))
    top_label = f"┌─ [●○○] {url_short} "
    top_border = top_label + ("─" * max(0, w - 1 - len(top_label))) + "┐"
    if len(top_border) > w:
        top_border = _clip_line(top_border[:-1], w - 1) + "┐"

    canvas: List[str] = []
    engine_tag = ""
    png_bytes = state.get("png_bytes")
    raw_png = bytes(png_bytes) if isinstance(png_bytes, (bytes, bytearray)) and bytes(png_bytes) else b""

    if gui_mode in ("semantic", "ocr"):
        dom_els = normalize_ui_elements(state.get("dom_elements"), screen_wh=state.get("screen_wh")) if gui_mode == "semantic" else []
        ocr_els = normalize_ui_elements(state.get("ocr_elements"), screen_wh=state.get("screen_wh"))
        ocr_meta: Dict[str, Any] = {}
        eff_elements = list(dom_els)
        if gui_mode == "semantic" and len(dom_els) >= 3:
            engine_tag = f"DOM:{len(dom_els)}"
            if ocr_els:
                eff_elements = fuse_dom_and_ocr_elements(dom_els, ocr_els)
        else:
            if not ocr_els and raw_png:
                ocr_meta = extract_ocr_ui_elements(raw_png, screen_wh=state.get("screen_wh"))
                ocr_els = list(ocr_meta.get("elements") or [])
            if ocr_els or eff_elements:
                eff_elements = fuse_dom_and_ocr_elements(eff_elements, ocr_els)
                if dom_els and ocr_els:
                    engine_tag = f"DOM+OCR:{len(eff_elements)}"
                elif ocr_els:
                    src_eng = str(ocr_meta.get("engine") or "OCR")
                    engine_tag = f"{src_eng}:{len(eff_elements)}"
                else:
                    engine_tag = f"DOM:{len(eff_elements)}"
        if eff_elements:
            sem_wh = state.get("screen_wh") or ocr_meta.get("screen_wh")
            rendered_sem = render_semantic_screen(
                eff_elements,
                cols=inner_w,
                rows=canvas_rows_budget,
                screen_wh=sem_wh,
                active_selector=state.get("selector") or "",
                active_contains=state.get("contains") or "",
                cursor_xy=state.get("cursor_xy"),
                use_ansi=use_ansi,
            )
            if rendered_sem:
                canvas = rendered_sem

    if not canvas and gui_mode != "wireframe" and raw_png:
        rendered = render_png_to_canvas(
            raw_png,
            cols=inner_w,
            rows=canvas_rows_budget,
            use_ansi=use_ansi,
            cursor_xy=state.get("cursor_xy"),
            screen_wh=state.get("screen_wh"),
        )
        if rendered:
            canvas = rendered
            engine_tag = "PIXELS"

    if not canvas and state.get("cursor_xy") is not None and state["action"] in ("kvm_click", "desktop_click", "kvm_drag", "desktop_drag"):
        # 2D coordinate crosshair mini-screen for X11/KVM pointer actions.
        cx, cy = state["cursor_xy"]
        ref_w, ref_h = state.get("screen_wh") or (1280, 800)
        ref_w = max(1, int(ref_w))
        ref_h = max(1, int(ref_h))
        gx = max(0, min(inner_w - 1, int(round((cx / ref_w) * max(1, inner_w - 1)))))
        gy = max(0, min(canvas_rows_budget - 1, int(round((cy / ref_h) * max(1, canvas_rows_budget - 1)))))
        end_xy = state.get("drag_end_xy")
        ex_ey = None
        if end_xy is not None:
            ex_ey = (
                max(0, min(inner_w - 1, int(round((end_xy[0] / ref_w) * max(1, inner_w - 1))))),
                max(0, min(canvas_rows_budget - 1, int(round((end_xy[1] / ref_h) * max(1, canvas_rows_budget - 1))))),
            )
        for ry in range(canvas_rows_budget):
            row_chars = ["·" if (rx % 4 == 0 and ry % 2 == 0) else " " for rx in range(inner_w)]
            if ex_ey is not None and ry == ex_ey[1]:
                row_chars[ex_ey[0]] = "◎"
            if ry == gy:
                row_chars[gx] = "⌖"
                coord_tag = f" ({cx},{cy})" if end_xy is None else f" ({cx},{cy})→({end_xy[0]},{end_xy[1]})"
                start_pos = min(max(0, inner_w - len(coord_tag)), gx + 1)
                if start_pos > gx or gx + 1 + len(coord_tag) <= inner_w:
                    for idx_c, ch in enumerate(coord_tag):
                        if start_pos + idx_c < inner_w and start_pos + idx_c != gx:
                            row_chars[start_pos + idx_c] = ch
            canvas.append("".join(row_chars))

    if not canvas:
        # Pseudo-graphical DOM / browser wireframe showing title, target box, selector, and excerpt.
        title_bar = _pad_right(f" ◈ {state['title']}", inner_w)
        if use_ansi:
            title_bar = f"{_BOLD}{_CYAN}{title_bar}{_RESET}"
        canvas.append(title_bar)
        canvas.append(" " + ("─" * max(4, inner_w - 2)) + " ")

        badge_map = {
            "click": "▶ CLICK",
            "fill": "✎ TYPE ",
            "select": "▼ PICK ",
            "check": "☑ CHECK",
            "navigate": "⟳ OPEN ",
            "wait_selector": "◔ WAIT ",
            "assert_text": "✓ CHECK",
            "eval": "ƒ JS   ",
            "screenshot": "▣ SNAP ",
            "kvm_observe": "◉ KVM  ",
            "desktop_observe": "◉ KVM  ",
            "human_gui": "⏸ GATE ",
        }
        badge = badge_map.get(state["action"], f"• {action[:6]}")
        target_str = state["selector"] or state["contains"] or state["step_title"] or state["url"]
        if state["value_hint"] and state["selector"]:
            target_str = f"{state['selector']} = {state['value_hint']}"
        elif state["contains"] and state["selector"]:
            target_str = f"{state['selector']} ~ {state['contains']!r}"

        box_w = max(12, inner_w - 2)
        inner_box_w = max(4, box_w - 2)
        header_line = _pad_right(f"{badge} │ {state['step_title'] or action}", inner_box_w)
        target_rows = _wrap_plain_line(target_str, inner_box_w)[:2]
        box_top = f" ┌{'─' * inner_box_w}┐ "
        box_mid_hdr = f" │{header_line}│ "
        box_bot = f" └{'─' * inner_box_w}┘ "
        if use_ansi:
            color = _STATUS_ANSI.get(status, _CYAN)
            box_mid_hdr = f" {color}│{header_line}│{_RESET} "
        canvas.append(box_top)
        canvas.append(box_mid_hdr)
        for trow in target_rows:
            tcell = _pad_right(trow, inner_box_w)
            canvas.append(f" {color}│{tcell}│{_RESET} " if use_ansi else f" │{tcell}│ ")
        canvas.append(box_bot)

        extra_info = ""
        if state["frame_bytes"]:
            extra_info = f"frame: {state['frame_bytes']} B ({state['frame_sha256'][:8]})"
        elif state["excerpt"]:
            extra_info = state["excerpt"]
        if extra_info and len(canvas) < canvas_rows_budget:
            for row in _wrap_plain_line(extra_info, max(8, inner_w - 2)):
                if len(canvas) >= canvas_rows_budget:
                    break
                canvas.append(" " + _pad_right(row, inner_w - 2) + " ")

        while len(canvas) < canvas_rows_budget:
            canvas.append(" " * inner_w)

    lines: List[str] = [top_border]
    for row in canvas[:canvas_rows_budget]:
        lines.append(f"│{_pad_right(row, inner_w)}│")

    if has_link_row:
        prefix = "Share: " if state["share_url"] else "noVNC: "
        link_cell = _pad_right(f"{prefix}{link_url}", inner_w)
        if use_ansi:
            link_cell = f"{_CYAN}{link_cell}{_RESET}"
        lines.append(f"│{link_cell}│")

    tag_part = f" | {engine_tag}" if engine_tag else ""
    status_txt = f"{glyph} {action} [{status}] | {state['display']}{tag_part} | {state['step_id']}"
    status_cell = _style_status(_pad_right(status_txt, inner_w), status, use_ansi=use_ansi, bold=(status in ("running", "failed")))
    lines.append(f"│{status_cell}│")
    lines.append("└" + ("─" * inner_w) + "┘")
    return [_pad_right(line, w) for line in lines]


# ---------------------------------------------------------------------------
# DAG route & tree rendering
# ---------------------------------------------------------------------------


def analyze_tutorial_dag(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    active_step_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract DAG topology (roots, forks, joins, current active node, and executed route)."""
    td = _normalize_tutorial_dict(tutorial)
    results = dict(step_results or {})
    steps = list(td.get("steps") or [])
    step_map: Dict[str, Dict[str, Any]] = {str(s["id"]): s for s in steps if s.get("id")}
    order = [str(s["id"]) for s in steps if s.get("id")]

    parents: Dict[str, List[str]] = {sid: [str(d) for d in (step_map[sid].get("depends_on") or []) if str(d) in step_map] for sid in order}
    children: Dict[str, List[str]] = {sid: [] for sid in order}
    for sid in order:
        for p in parents[sid]:
            children[p].append(sid)

    roots = [sid for sid in order if not parents[sid]]
    forks = {sid: list(children[sid]) for sid in order if len(children[sid]) > 1}
    joins = {sid: list(parents[sid]) for sid in order if len(parents[sid]) > 1}

    effective_statuses: Dict[str, str] = {}
    for sid in order:
        rec = results.get(sid) or {}
        st = str(rec.get("status") or step_map[sid].get("status") or "pending")
        if active_step_id and sid == active_step_id and st not in ("passed", "completed", "skipped"):
            st = "running"
        effective_statuses[sid] = st

    reduced = reduce_run_state(td, results)
    overall_status = "running" if active_step_id else str(reduced["overall_status"])

    current_step_id: Optional[str] = None
    if active_step_id and active_step_id in step_map:
        current_step_id = active_step_id
    elif reduced.get("awaiting_human"):
        current_step_id = str(reduced["awaiting_human"][0])
    elif reduced.get("failed_steps"):
        current_step_id = str(reduced["failed_steps"][0])
    elif reduced.get("ready_machine"):
        current_step_id = str(reduced["ready_machine"][0])
    else:
        for sid in order:
            if effective_statuses[sid] == "pending":
                current_step_id = sid
                break

    route_ids: List[str] = [
        sid
        for sid in order
        if effective_statuses[sid] in ("passed", "completed", "running", "awaiting_human", "failed")
    ]
    if not route_ids and order:
        route_ids = [order[0]]

    return {
        "tutorial": td,
        "order": order,
        "step_map": step_map,
        "parents": parents,
        "children": children,
        "roots": roots,
        "forks": forks,
        "joins": joins,
        "statuses": effective_statuses,
        "reduced": reduced,
        "overall_status": overall_status,
        "current_step_id": current_step_id,
        "route_ids": route_ids,
    }


def _style_status(text: str, status: str, *, use_ansi: bool, bold: bool = False) -> str:
    if not use_ansi:
        return text
    prefix = _STATUS_ANSI.get(status, "")
    if bold and _BOLD not in prefix:
        prefix = _BOLD + prefix
    return f"{prefix}{text}{_RESET}" if prefix else text


def _progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return "[" + ("░" * width) + "] 0/0"
    filled = int(round((done / total) * width))
    filled = max(0, min(width, filled))
    pct = int(round((done / total) * 100))
    return f"[{'█' * filled}{'░' * (width - filled)}] {done}/{total} ({pct}%)"


def _window_tree_rows(
    tree_rows: List[Tuple[str, str]],
    *,
    focus_sid: Optional[str],
    max_rows: Optional[int],
    width: int,
    use_ansi: bool,
) -> List[str]:
    """Slice `tree_rows` cleanly around `focus_sid` when a vertical budget `max_rows` is given."""
    rendered_all = [row for _sid, row in tree_rows]
    if max_rows is None or len(tree_rows) <= max_rows:
        return rendered_all
    budget = max(3, max_rows)
    focus_idx = 0
    if focus_sid:
        for i, (sid, _row) in enumerate(tree_rows):
            if sid == focus_sid:
                focus_idx = i
                break
    # Keep up to 1 line above focus visible so user sees both context & active step.
    half = max(1, (budget - 2) // 2)
    start = max(0, min(len(tree_rows) - budget, focus_idx - half))
    end = min(len(tree_rows), start + budget)
    need_top = start > 0
    need_bot = end < len(tree_rows)
    window_budget = budget - (1 if need_top else 0) - (1 if need_bot else 0)
    if window_budget < 1:
        window_budget = 1
    start = max(0, min(len(tree_rows) - window_budget, focus_idx - window_budget // 2))
    end = min(len(tree_rows), start + window_budget)

    out: List[str] = []
    if start > 0:
        hint = f"↑ … {start} earlier step(s)"
        out.append(_pad_right(f"{_DIM}{hint}{_RESET}" if use_ansi else hint, width))
    out.extend(row for _sid, row in tree_rows[start:end])
    if end < len(tree_rows):
        rem = len(tree_rows) - end
        hint = f"↓ … {rem} more step(s)"
        out.append(_pad_right(f"{_DIM}{hint}{_RESET}" if use_ansi else hint, width))
    return out


def render_dag_panel(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    width: int,
    active_step_id: Optional[str] = None,
    use_ansi: bool = False,
    max_tree_rows: Optional[int] = None,
    max_total_rows: Optional[int] = None,
    elapsed_seconds: Optional[float] = None,
) -> List[str]:
    """Render the right-hand (~40%) DAG panel showing route, forks/joins, and current active step."""
    info = analyze_tutorial_dag(tutorial, step_results, active_step_id=active_step_id)
    order: List[str] = info["order"]
    step_map: Dict[str, Dict[str, Any]] = info["step_map"]
    parents: Dict[str, List[str]] = info["parents"]
    children: Dict[str, List[str]] = info["children"]
    roots: List[str] = info["roots"]
    forks: Dict[str, List[str]] = info["forks"]
    joins: Dict[str, List[str]] = info["joins"]
    statuses: Dict[str, str] = info["statuses"]
    reduced = info["reduced"]
    overall_status: str = info["overall_status"]
    current_id: Optional[str] = info["current_step_id"]

    lines: List[str] = []
    timer_tag = f" t={elapsed_seconds:.1f}s" if elapsed_seconds is not None else ""
    bar = _progress_bar(reduced["completed_steps"], reduced["total_steps"], width=min(12, max(6, width - 22 - len(timer_tag))))
    lines.append(_style_status(f"{bar} [{overall_status}]{timer_tag}", overall_status, use_ansi=use_ansi, bold=True))

    if current_id and current_id in step_map:
        cur_step = step_map[current_id]
        cur_status = statuses[current_id]
        cur_glyph = _STATUS_GLYPH.get(cur_status, "○")
        cur_actor = "A" if cur_step.get("actor") == "machine" else "H"
        cur_label = f"NOW: {cur_glyph} [{cur_actor}] {current_id}: {cur_step.get('title', current_id)}"
        lines.append(_style_status(cur_label, cur_status, use_ansi=use_ansi, bold=True))
    else:
        lines.append(_style_status("NOW: ✓ All steps settled", "passed", use_ansi=use_ansi, bold=True))

    route_tokens: List[str] = []
    for sid in info["route_ids"]:
        st = statuses[sid]
        glyph = "▶" if st == "running" else ("⏸" if st == "awaiting_human" else ("✗" if st == "failed" else ""))
        route_tokens.append(f"{glyph}{sid}")
    if len(route_tokens) > 6:
        route_tokens = ["…"] + route_tokens[-5:]
    route_str = "PATH: " + (" → ".join(route_tokens) if route_tokens else "(none)")
    for row in _wrap_plain_line(route_str, width)[:2]:
        lines.append((f"{_CYAN}{row}{_RESET}" if use_ansi else row))

    if forks or joins:
        topo_parts: List[str] = []
        for f_src, f_dst in forks.items():
            topo_parts.append(f"{f_src} ⑂ [{', '.join(f_dst)}]")
        for j_dst, j_src in joins.items():
            topo_parts.append(f"[{', '.join(j_src)}] ⇨ {j_dst}")
        for row in _wrap_plain_line("DAG : " + " | ".join(topo_parts), width)[:2]:
            lines.append((f"{_DIM}{row}{_RESET}" if use_ansi else row))
    else:
        lines.append((f"{_DIM}DAG : linear (no forks){_RESET}" if use_ansi else "DAG : linear (no forks)"))

    lines.append((f"{_DIM}{'─' * max(8, width)}{_RESET}" if use_ansi else "─" * max(8, width)))

    if not order:
        lines.append("(no steps)")
        return [_pad_right(row, width) for row in lines]

    primary_parent: Dict[str, Optional[str]] = {}
    for sid in order:
        p_list = parents[sid]
        primary_parent[sid] = p_list[0] if p_list else None

    expanded: set[str] = set()
    tree_rows: List[Tuple[str, str]] = []

    def _format_node_line(prefix: str, connector: str, sid: str, *, is_join_ref: bool = False) -> str:
        st = statuses[sid]
        glyph = _STATUS_GLYPH.get(st, "○")
        step = step_map[sid]
        actor_tag = "A" if step.get("actor") == "machine" else "H"
        title = str(step.get("title") or sid)
        if is_join_ref:
            node_text = f"{prefix}{connector}{glyph} ↪ {sid} (join)"
        else:
            extra_parents = [p for p in parents[sid] if p != primary_parent[sid]]
            join_hint = f" [⇐+{'/'.join(extra_parents)}]" if extra_parents else ""
            fork_hint = " ⑂" if sid in forks else ""
            now_tag = " ◀" if (active_step_id and sid == active_step_id) or (sid == current_id and st in ("running", "awaiting_human", "failed")) else ""
            used = len(prefix) + len(connector) + len(f"{glyph} [{actor_tag}] {sid} ") + len(join_hint) + len(fork_hint) + len(now_tag)
            title_room = max(0, width - used)
            short_title = ""
            if title_room >= 5:
                short_title = " " + (title if len(title) <= title_room - 1 else title[: title_room - 2] + "…")
            node_text = f"{prefix}{connector}{glyph} [{actor_tag}] {sid}{short_title}{fork_hint}{join_hint}{now_tag}"
        bold = st in ("running", "failed") or (current_id == sid)
        return _style_status(node_text, st, use_ansi=use_ansi, bold=bold)

    def _walk(sid: str, prefix: str, connector: str, *, incoming_from: Optional[str]) -> None:
        is_primary = (incoming_from is None and primary_parent[sid] is None) or (incoming_from == primary_parent[sid])
        if not is_primary or sid in expanded:
            tree_rows.append((sid, _format_node_line(prefix, connector, sid, is_join_ref=True)))
            return
        expanded.add(sid)
        tree_rows.append((sid, _format_node_line(prefix, connector, sid, is_join_ref=False)))
        kids = children[sid]
        max_indent = min(12, max(6, width // 4))
        next_step = "   " if connector in ("└─ ", "└──") else "│  "
        if connector == "":
            child_prefix = prefix
        elif len(prefix) + len(next_step) <= max_indent:
            child_prefix = prefix + next_step
        else:
            # Cap deep linear nesting so step IDs in 30+ step pipelines stay readable inside the 40% pane.
            child_prefix = prefix[:-3] + "│  " if (next_step == "│  " and len(prefix) >= 3) else prefix
        for idx, kid in enumerate(kids):
            is_last = idx == len(kids) - 1
            kid_conn = "└─ " if is_last else "├─ "
            _walk(kid, child_prefix, kid_conn, incoming_from=sid)

    for root_idx, root_id in enumerate(roots):
        root_conn = "" if len(roots) == 1 else ("└─ " if root_idx == len(roots) - 1 else "├─ ")
        _walk(root_id, "", root_conn, incoming_from=None)

    for sid in order:
        if sid not in expanded:
            _walk(sid, "", "", incoming_from=None)

    effective_tree_rows = max_tree_rows
    if max_total_rows is not None:
        budget_from_total = max(2, max_total_rows - len(lines) - 1)
        effective_tree_rows = budget_from_total if effective_tree_rows is None else min(effective_tree_rows, budget_from_total)

    lines.extend(_window_tree_rows(tree_rows, focus_sid=current_id, max_rows=effective_tree_rows, width=width, use_ansi=use_ansi))
    legend = f"{_DIM}Legend: ✓ok ▶now ⏸human ✗fail ○wait ⑂fork{_RESET}" if use_ansi else "Legend: ✓ok ▶now ⏸human ✗fail ○wait ⑂fork"
    if max_total_rows is not None:
        while len(lines) + 1 > max_total_rows and len(lines) > 2:
            lines.pop()
        while len(lines) + 1 < max_total_rows:
            lines.append("")
    lines.append(legend)
    return [_pad_right(row, width) for row in lines]


def render_split_graph_view(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]],
    left_lines: Sequence[str],
    *,
    active_step_id: Optional[str] = None,
    total_width: Optional[int] = None,
    total_height: Optional[int] = None,
    graph_ratio: float = 0.40,
    use_ansi: bool = False,
    viewport_height: Optional[int] = None,
    gui_state: Optional[Dict[str, Any]] = None,
    show_gui: Optional[bool] = None,
    elapsed_seconds: Optional[float] = None,
) -> str:
    """Compose the split view: left (~60%) logs, right (~40%) DAG (and GUI screen below when GUI is active)."""
    det_cols, det_lines = detect_terminal_size()
    eff_width = total_width if total_width is not None else det_cols
    eff_lines = total_height if total_height is not None else det_lines
    left_w, right_w, resolved_w = compute_split_widths(total_width=eff_width, graph_ratio=graph_ratio)
    right_pct = int(round((right_w / max(1, resolved_w - 3)) * 100))
    left_pct = 100 - right_pct

    wrapped_left = wrap_log_lines(left_lines, left_w)
    effective_show_gui = is_gui_context(tutorial, step_results, gui_state=gui_state) if show_gui is None else bool(show_gui)

    if effective_show_gui:
        if viewport_height is not None and viewport_height > 12:
            body_budget = max(12, viewport_height - 3)
            gui_height = max(8, (body_budget - 1) // 2)
            dag_budget = max(7, body_budget - gui_height - 1)
            dag_lines = render_dag_panel(
                tutorial,
                step_results,
                width=right_w,
                active_step_id=active_step_id,
                use_ansi=use_ansi,
                max_total_rows=dag_budget,
                elapsed_seconds=elapsed_seconds,
            )
        else:
            body_budget = None
            gui_height = max(10, min(26, (eff_lines - 4) // 2))
            dag_tree_budget = max(7, min(18, max(gui_height, len(wrapped_left) - gui_height - 7)))
            dag_lines = render_dag_panel(
                tutorial,
                step_results,
                width=right_w,
                active_step_id=active_step_id,
                use_ansi=use_ansi,
                max_tree_rows=dag_tree_budget,
                elapsed_seconds=elapsed_seconds,
            )

        gui_info = extract_gui_screen_state(tutorial, step_results, active_step_id=active_step_id, gui_state=gui_state)
        gui_lines = render_gui_preview_panel(
            tutorial,
            step_results,
            width=right_w,
            height=gui_height,
            active_step_id=active_step_id,
            gui_state=gui_state,
            use_ansi=use_ansi,
        )
        gui_title = f" GUI SCREEN ({gui_info['display']}) "
        gui_rule = gui_title + ("─" * max(0, right_w - len(gui_title)))
        if len(gui_rule) > right_w:
            gui_rule = _clip_line(gui_rule, right_w)
        split_row_idx = len(dag_lines)
        right_panel: List[str] = [*dag_lines, gui_rule, *gui_lines]
        right_header_label = f"GRAPH + GUI ({right_pct}%)"
    else:
        body_budget = max(6, viewport_height - 3) if (viewport_height is not None and viewport_height > 6) else None
        split_row_idx = -1
        right_panel = render_dag_panel(
            tutorial,
            step_results,
            width=right_w,
            active_step_id=active_step_id,
            use_ansi=use_ansi,
            max_total_rows=body_budget,
            elapsed_seconds=elapsed_seconds,
        )
        right_header_label = f"GRAPH / ROUTE ({right_pct}%)"

    if body_budget is not None:
        if len(wrapped_left) > body_budget:
            wrapped_left = ["… (earlier log lines above)"] + wrapped_left[-(body_budget - 1) :]
        if len(right_panel) > body_budget:
            right_panel = right_panel[: body_budget - 1] + ["…"]

    rows: List[str] = []
    left_hdr = _pad_right(f"LOGS / EXECUTION ({left_pct}%)", left_w)
    right_hdr = _pad_right(right_header_label, right_w)
    if use_ansi:
        left_hdr = f"{_BOLD}{left_hdr}{_RESET}"
        right_hdr = f"{_BOLD}{_CYAN}{right_hdr}{_RESET}"
    rows.append(f"{left_hdr} │ {right_hdr}")
    rows.append(f"{'─' * left_w}─┼─{'─' * right_w}")

    row_count = max(len(wrapped_left), len(right_panel))
    for i in range(row_count):
        l_cell = _pad_right(wrapped_left[i] if i < len(wrapped_left) else "", left_w)
        r_raw = right_panel[i] if i < len(right_panel) else ""
        if i == split_row_idx:
            # Join with " ├─" at column `left_w + 1` so top/bottom halves of the right 40% pane stay framed cleanly.
            r_cell = _pad_right(r_raw, right_w)
            rows.append(f"{l_cell} ├─{r_cell}")
        else:
            r_cell = _pad_right(r_raw, right_w)
            rows.append(f"{l_cell} │ {r_cell}")

    rows.append(f"{'─' * left_w}─┴─{'─' * right_w}")
    return "\n".join(rows)


def format_run_report_graph(
    tut: Tutorial,
    run: TutorialRun,
    *,
    report_text: Optional[str] = None,
    extra_log_lines: Optional[Sequence[str]] = None,
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
    use_ansi: bool = False,
    active_step_id: Optional[str] = None,
    gui_state: Optional[Dict[str, Any]] = None,
    show_gui: Optional[bool] = None,
) -> str:
    """Format the completed/paused run report on the left and DAG (+ optional GUI screen) on the right."""
    from cotutorial.twinerd_executor import sanitize_tutorial_dict_for_display

    if report_text is None:
        from cotutorial.runner import format_run_report

        report_text = format_run_report(tut, run)
    left_lines = report_text.splitlines()
    if extra_log_lines:
        left_lines.extend(str(item) for item in extra_log_lines)
    sanitized = sanitize_tutorial_dict_for_display(tut.to_dict())
    return render_split_graph_view(
        sanitized,
        run.step_results,
        left_lines,
        active_step_id=active_step_id,
        total_width=total_width,
        graph_ratio=graph_ratio,
        use_ansi=use_ansi,
        gui_state=gui_state,
        show_gui=show_gui,
    )


def format_plan_graph(
    tut: Tutorial,
    waves: Sequence[Dict[str, Any]],
    *,
    extra_log_lines: Optional[Sequence[str]] = None,
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
    use_ansi: bool = False,
    gui_state: Optional[Dict[str, Any]] = None,
    show_gui: Optional[bool] = None,
) -> str:
    """Render `cotutorial plan -g` with wave schedule on the left and DAG (+ GUI if any) on the right."""
    left_lines: List[str] = [f"Tutorial: {tut.id} (plan_hash=sha256:{tut.plan_hash})"]
    for w in waves:
        left_lines.append(f"  wave {w['wave']}: [{w['actor']:<7}] {w['id']} -> {w['next_state']}")
    if extra_log_lines:
        left_lines.extend(str(item) for item in extra_log_lines)
    return render_split_graph_view(
        tut.to_dict(),
        {},
        left_lines,
        total_width=total_width,
        graph_ratio=graph_ratio,
        use_ansi=use_ansi,
        gui_state=gui_state,
        show_gui=show_gui,
    )


class SplitGraphLiveRenderer:
    """Live split-screen event listener for `run_tutorial(..., on_step_event=...)`."""

    def __init__(
        self,
        *,
        stream: Optional[TextIO] = None,
        total_width: Optional[int] = None,
        graph_ratio: float = 0.40,
        use_ansi: Optional[bool] = None,
        gui_enabled: bool = False,
        gui_mode: Optional[str] = None,
    ) -> None:
        self.stream: TextIO = stream if stream is not None else sys.stdout
        self.total_width = total_width
        self.graph_ratio = graph_ratio
        is_tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.is_tty = is_tty
        if use_ansi is None:
            self.use_ansi = is_tty and not os.environ.get("NO_COLOR")
        else:
            self.use_ansi = bool(use_ansi)
        self.log_lines: List[str] = []
        self.frames: List[str] = []
        self.active_step_id: Optional[str] = None
        self.last_tutorial: Optional[Dict[str, Any]] = None
        self.last_step_results: Dict[str, Dict[str, Any]] = {}
        self.gui_state: Dict[str, Any] = {"enabled": bool(gui_enabled)}
        if gui_mode:
            self.gui_state["gui_mode"] = gui_mode
        self._prev_sigwinch: Any = None
        self._sigwinch_installed: bool = False
        self._painting: bool = False
        self._started_at: Optional[float] = None
        self._cursor_hidden: bool = False

    def _merge_gui_event(self, event: Dict[str, Any]) -> None:
        if isinstance(event.get("gui_preview"), dict):
            # Replace page-specific transient DOM/OCR snapshot whenever a fresh frame arrives.
            self.gui_state["dom_elements"] = event["gui_preview"].get("dom_elements")
            self.gui_state.pop("ocr_elements", None)
        for key in ("gui_context", "gui_preview"):
            chunk = event.get(key)
            if isinstance(chunk, dict):
                for k, v in chunk.items():
                    if v is not None and v != "":
                        self.gui_state[k] = v

    def _install_sigwinch(self) -> None:
        if self._sigwinch_installed or not self.is_tty or not hasattr(signal, "SIGWINCH"):
            return
        if threading.current_thread() is not threading.main_thread():
            return
        try:
            self._prev_sigwinch = signal.getsignal(signal.SIGWINCH)

            def _on_resize(_signum: int, _frame: Any) -> None:
                if self.last_tutorial is not None and not self._painting:
                    self._paint(self.last_tutorial, self.last_step_results)

            signal.signal(signal.SIGWINCH, _on_resize)
            self._sigwinch_installed = True
        except (ValueError, OSError):
            self._sigwinch_installed = False

    def _restore_sigwinch(self) -> None:
        if not self._sigwinch_installed or not hasattr(signal, "SIGWINCH"):
            return
        try:
            signal.signal(signal.SIGWINCH, self._prev_sigwinch if self._prev_sigwinch is not None else signal.SIG_DFL)
        except (ValueError, OSError):
            pass
        self._sigwinch_installed = False
        self._prev_sigwinch = None

    def _paint(self, tutorial: Dict[str, Any], step_results: Dict[str, Dict[str, Any]]) -> None:
        self._painting = True
        try:
            term_cols, term_lines = detect_terminal_size(self.stream)
            elapsed = (time.monotonic() - self._started_at) if self._started_at is not None else None
            frame = render_split_graph_view(
                tutorial,
                step_results,
                self.log_lines,
                active_step_id=self.active_step_id,
                total_width=(self.total_width if self.total_width is not None else term_cols),
                total_height=term_lines,
                graph_ratio=self.graph_ratio,
                use_ansi=self.use_ansi,
                viewport_height=max(12, term_lines - 1) if self.is_tty else None,
                gui_state=self.gui_state,
                elapsed_seconds=elapsed,
            )
            self.frames.append(frame)
            if self.is_tty:
                prefix = ""
                if not self._cursor_hidden:
                    prefix = "\x1b[?25l"
                    self._cursor_hidden = True
                # In-place home + erase-to-EOL per line + erase-to-EOS eliminates full-screen \x1b[2J flicker.
                painted = "\n".join(line + "\x1b[K" for line in frame.splitlines())
                self.stream.write(f"{prefix}\x1b[H{painted}\x1b[J\n")
                self.stream.flush()
        finally:
            self._painting = False

    def handle_event(self, event: Dict[str, Any]) -> None:
        """Process a lifecycle event emitted by `run_tutorial` or `execute_tutorial_uribus`."""
        kind = str(event.get("event") or "")
        tut_obj = event.get("tutorial")
        tut_dict = _normalize_tutorial_dict(tut_obj) if tut_obj is not None else (self.last_tutorial or {"id": "tutorial", "steps": []})
        step_results = dict(event.get("step_results") or self.last_step_results)
        self.last_tutorial = tut_dict
        self.last_step_results = step_results
        self._merge_gui_event(event)

        if kind == "run_start":
            self._started_at = time.monotonic()
            self._install_sigwinch()
            self.log_lines.append(f"== {tut_dict.get('title', tut_dict.get('id', 'tutorial'))} ==")
            self.log_lines.append(f"Run ID: {event.get('run_id', '')} | steps={len(tut_dict.get('steps') or [])}")
            self.active_step_id = None
            self._paint(tut_dict, step_results)
            return

        if kind == "twinerd_session_bound":
            if self.gui_state.get("share_url"):
                self.log_lines.append(f"Twinerd Share: !{self.gui_state['share_url']}")
            if self.gui_state.get("url_twinerd"):
                self.log_lines.append(f"Twinerd URL:   !{self.gui_state['url_twinerd']}")
            if self.gui_state.get("novnc_url"):
                self.log_lines.append(f"Twinerd noVNC: !{self.gui_state['novnc_url']}")
            if self.gui_state.get("share_error"):
                self.log_lines.append(f"Twinerd Share note: {self.gui_state['share_error']}")
            self._paint(tut_dict, step_results)
            return

        if kind == "step_start":
            sid = str(event.get("step_id") or "")
            step = event.get("step") or {}
            title = str(step.get("title") or sid) if isinstance(step, dict) else str(getattr(step, "title", sid))
            actor_raw = str(step.get("actor") or "machine") if isinstance(step, dict) else str(getattr(step, "actor", "machine"))
            actor = "AUTO" if actor_raw == "machine" else "HUMAN"
            idx = event.get("index", "")
            total = event.get("total", "")
            prefix = f"[{idx}/{total}] " if idx and total else ""
            self.active_step_id = sid
            self.log_lines.append(f"{prefix}▶ [{actor}] {title} ({sid}) ...")
            self._paint(tut_dict, step_results)
            return

        if kind == "step_finish":
            sid = str(event.get("step_id") or "")
            res = event.get("result") or {}
            st = str(res.get("status") or "pending")
            glyph = _STATUS_GLYPH.get(st, "•")
            msg = redact_secrets(str(res.get("message") or "")).strip()
            line = f"  {glyph} [{st}] {sid}"
            if msg:
                line += f": {msg}"
            self.log_lines.append(line)
            stdout = str(res.get("stdout") or "").strip()
            if stdout:
                first_line = redact_secrets(stdout).splitlines()[0][:140]
                self.log_lines.append(f"    out: {first_line}")
            self.active_step_id = None
            self._paint(tut_dict, step_results)
            return

        if kind == "run_finish":
            self.active_step_id = None
            self._restore_sigwinch()
            if self.is_tty:
                restore = "\x1b[?25h" if self._cursor_hidden else ""
                self._cursor_hidden = False
                self.stream.write(f"{restore}\x1b[2J\x1b[H")
                self.stream.flush()
