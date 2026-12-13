"""Split-screen terminal view: left (~60%) live logs & checklist, right (~40%) DAG route, forks, and active step."""

from __future__ import annotations

import os
import re
import shutil
import sys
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

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"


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
    # Walk string preserving ANSI escape sequences only up to clipped visible length.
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


def compute_split_widths(
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
) -> Tuple[int, int, int]:
    """Return `(left_width, right_width, resolved_total_width)` with ~40% assigned to the graph."""
    if total_width is None:
        env_cols = os.environ.get("COLUMNS", "").strip()
        if env_cols.isdigit() and int(env_cols) > 0:
            cols = int(env_cols)
        else:
            cols = shutil.get_terminal_size(fallback=(120, 36)).columns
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

    # Ordered route of traversed + currently active/blocked steps.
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


def render_dag_panel(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    width: int,
    active_step_id: Optional[str] = None,
    use_ansi: bool = False,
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
    bar = _progress_bar(reduced["completed_steps"], reduced["total_steps"], width=min(12, max(6, width - 22)))
    lines.append(_style_status(f"{bar}  [{overall_status}]", overall_status, use_ansi=use_ansi, bold=True))

    if current_id and current_id in step_map:
        cur_step = step_map[current_id]
        cur_status = statuses[current_id]
        cur_glyph = _STATUS_GLYPH.get(cur_status, "○")
        cur_actor = "A" if cur_step.get("actor") == "machine" else "H"
        cur_label = f"NOW: {cur_glyph} [{cur_actor}] {current_id}: {cur_step.get('title', current_id)}"
        lines.append(_style_status(cur_label, cur_status, use_ansi=use_ansi, bold=True))
    else:
        lines.append(_style_status("NOW: ✓ All steps settled", "passed", use_ansi=use_ansi, bold=True))

    # Route breadcrumb across active/traversed nodes.
    route_tokens: List[str] = []
    for sid in info["route_ids"]:
        st = statuses[sid]
        glyph = "▶" if st == "running" else ("⏸" if st == "awaiting_human" else ("✗" if st == "failed" else ""))
        route_tokens.append(f"{glyph}{sid}")
    route_str = "PATH: " + (" → ".join(route_tokens) if route_tokens else "(none)")
    for row in _wrap_plain_line(route_str, width):
        lines.append((f"{_CYAN}{row}{_RESET}" if use_ansi else row))

    # Fork & join topology summary.
    if forks or joins:
        topo_parts: List[str] = []
        for f_src, f_dst in forks.items():
            topo_parts.append(f"{f_src} ⑂ [{', '.join(f_dst)}]")
        for j_dst, j_src in joins.items():
            topo_parts.append(f"[{', '.join(j_src)}] ⇨ {j_dst}")
        for row in _wrap_plain_line("DAG : " + " | ".join(topo_parts), width):
            lines.append((f"{_DIM}{row}{_RESET}" if use_ansi else row))
    else:
        lines.append((f"{_DIM}DAG : linear (no forks){_RESET}" if use_ansi else "DAG : linear (no forks)"))

    lines.append((f"{_DIM}{'─' * max(8, width)}{_RESET}" if use_ansi else "─" * max(8, width)))

    # Visual tree / DAG rendering (join nodes render under primary parent, secondary edges show ╰─▶ join).
    if not order:
        lines.append("(no steps)")
        return [_pad_right(row, width) for row in lines]

    primary_parent: Dict[str, Optional[str]] = {}
    for sid in order:
        p_list = parents[sid]
        primary_parent[sid] = p_list[0] if p_list else None

    expanded: set[str] = set()

    def _format_node_line(prefix: str, connector: str, sid: str, *, is_join_ref: bool = False) -> str:
        st = statuses[sid]
        glyph = _STATUS_GLYPH.get(st, "○")
        step = step_map[sid]
        actor_tag = "A" if step.get("actor") == "machine" else "H"
        title = str(step.get("title") or sid)
        suffix = ""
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
        return _style_status(node_text + suffix, st, use_ansi=use_ansi, bold=bold)

    def _walk(sid: str, prefix: str, connector: str, *, incoming_from: Optional[str]) -> None:
        is_primary = (incoming_from is None and primary_parent[sid] is None) or (incoming_from == primary_parent[sid])
        if not is_primary or sid in expanded:
            lines.append(_format_node_line(prefix, connector, sid, is_join_ref=True))
            return
        expanded.add(sid)
        lines.append(_format_node_line(prefix, connector, sid, is_join_ref=False))
        kids = children[sid]
        child_prefix = (
            prefix
            if connector == ""
            else prefix + ("   " if connector in ("└─ ", "└──") else "│  ")
        )
        for idx, kid in enumerate(kids):
            is_last = idx == len(kids) - 1
            kid_conn = "└─ " if is_last else "├─ "
            _walk(kid, child_prefix, kid_conn, incoming_from=sid)

    for root_idx, root_id in enumerate(roots):
        root_conn = "" if len(roots) == 1 else ("└─ " if root_idx == len(roots) - 1 else "├─ ")
        _walk(root_id, "", root_conn, incoming_from=None)

    # Render any orphaned/unvisited steps defensively.
    for sid in order:
        if sid not in expanded:
            _walk(sid, "", "", incoming_from=None)

    lines.append((f"{_DIM}Legend: ✓ok ▶now ⏸human ✗fail ○wait ⑂fork{_RESET}" if use_ansi else "Legend: ✓ok ▶now ⏸human ✗fail ○wait ⑂fork"))
    return [_pad_right(row, width) for row in lines]


def render_split_graph_view(
    tutorial: Dict[str, Any] | Tutorial,
    step_results: Optional[Dict[str, Dict[str, Any]]],
    left_lines: Sequence[str],
    *,
    active_step_id: Optional[str] = None,
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
    use_ansi: bool = False,
    viewport_height: Optional[int] = None,
) -> str:
    """Compose the side-by-side split view (left ~60% logs | right ~40% DAG panel)."""
    left_w, right_w, resolved_w = compute_split_widths(total_width=total_width, graph_ratio=graph_ratio)
    right_pct = int(round((right_w / max(1, resolved_w - 3)) * 100))
    left_pct = 100 - right_pct

    wrapped_left = wrap_log_lines(left_lines, left_w)
    right_panel = render_dag_panel(
        tutorial,
        step_results,
        width=right_w,
        active_step_id=active_step_id,
        use_ansi=use_ansi,
    )

    if viewport_height is not None and viewport_height > 6:
        body_budget = max(4, viewport_height - 3)
        if len(wrapped_left) > body_budget:
            wrapped_left = ["… (earlier log lines above)"] + wrapped_left[-(body_budget - 1) :]
        if len(right_panel) > body_budget:
            right_panel = right_panel[: body_budget - 1] + ["…"]

    rows: List[str] = []
    left_hdr = _pad_right(f"LOGS / EXECUTION ({left_pct}%)", left_w)
    right_hdr = _pad_right(f"GRAPH / ROUTE ({right_pct}%)", right_w)
    if use_ansi:
        left_hdr = f"{_BOLD}{left_hdr}{_RESET}"
        right_hdr = f"{_BOLD}{_CYAN}{right_hdr}{_RESET}"
    rows.append(f"{left_hdr} │ {right_hdr}")
    rows.append(f"{'─' * left_w}─┼─{'─' * right_w}")

    row_count = max(len(wrapped_left), len(right_panel))
    for i in range(row_count):
        l_cell = _pad_right(wrapped_left[i] if i < len(wrapped_left) else "", left_w)
        r_cell = _pad_right(right_panel[i] if i < len(right_panel) else "", right_w)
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
) -> str:
    """Format the completed/paused run report on the left and full DAG panel on the right."""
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
    )


def format_plan_graph(
    tut: Tutorial,
    waves: Sequence[Dict[str, Any]],
    *,
    extra_log_lines: Optional[Sequence[str]] = None,
    total_width: Optional[int] = None,
    graph_ratio: float = 0.40,
    use_ansi: bool = False,
) -> str:
    """Render `cotutorial plan -g` with wave schedule on the left and DAG structure on the right."""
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

    def _paint(self, tutorial: Dict[str, Any], step_results: Dict[str, Dict[str, Any]]) -> None:
        term_lines = shutil.get_terminal_size(fallback=(120, 36)).lines
        frame = render_split_graph_view(
            tutorial,
            step_results,
            self.log_lines,
            active_step_id=self.active_step_id,
            total_width=self.total_width,
            graph_ratio=self.graph_ratio,
            use_ansi=self.use_ansi,
            viewport_height=max(12, term_lines - 2) if self.is_tty else None,
        )
        self.frames.append(frame)
        if self.is_tty:
            self.stream.write("\x1b[2J\x1b[H" + frame + "\n")
            self.stream.flush()

    def handle_event(self, event: Dict[str, Any]) -> None:
        """Process a lifecycle event emitted by `run_tutorial` or `execute_tutorial_uribus`."""
        kind = str(event.get("event") or "")
        tut_obj = event.get("tutorial")
        tut_dict = _normalize_tutorial_dict(tut_obj) if tut_obj is not None else (self.last_tutorial or {"id": "tutorial", "steps": []})
        step_results = dict(event.get("step_results") or self.last_step_results)
        self.last_tutorial = tut_dict
        self.last_step_results = step_results

        if kind == "run_start":
            self.log_lines.append(f"== {tut_dict.get('title', tut_dict.get('id', 'tutorial'))} ==")
            self.log_lines.append(f"Run ID: {event.get('run_id', '')} | steps={len(tut_dict.get('steps') or [])}")
            self.active_step_id = None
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
            if self.is_tty:
                self.stream.write("\x1b[2J\x1b[H")
                self.stream.flush()
