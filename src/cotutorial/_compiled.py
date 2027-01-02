"""Cython-compiled rendering and deterministic run-state reduction helpers."""

from __future__ import annotations

from typing import Any, Dict, List


def normalize_transcript(raw: str, max_chars: int = 12000) -> str:
    """Collapse noisy terminal control codes and cap transcript length."""
    if not isinstance(raw, str):
        raise TypeError("raw transcript must be str")
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    lines = [line.rstrip() for line in raw.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
    cleaned = "\n".join(line for line in lines if line or True).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    head = max_chars // 2
    tail = max_chars - head - 32
    return f"{cleaned[:head]}\n... [truncated] ...\n{cleaned[-max(tail, 0):]}"


def reduce_run_state(tutorial: Dict[str, Any], step_results: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Compute actionable next machine steps, human blockers, and run status."""
    steps = tutorial.get("steps") or []
    statuses: Dict[str, str] = {}
    for step in steps:
        sid = str(step.get("id", ""))
        rec = step_results.get(sid) or {}
        statuses[sid] = str(rec.get("status") or step.get("status") or "pending")

    ready_machine: List[str] = []
    awaiting_human: List[str] = []
    failed_steps: List[str] = []
    completed = 0

    for step in steps:
        sid = str(step.get("id", ""))
        st = statuses[sid]
        if st in ("passed", "completed", "skipped"):
            completed += 1
            continue
        actor = str(step.get("actor") or "machine")
        if st == "failed":
            failed_steps.append(sid)
            # Satisfied prerequisites do not schedule a retry of a failed task.
            if actor != "human":
                continue
        deps = [str(d) for d in (step.get("depends_on") or [])]
        if all(statuses.get(d) in ("passed", "completed", "skipped") for d in deps):
            if actor == "human":
                awaiting_human.append(sid)
            else:
                ready_machine.append(sid)

    if len(steps) > 0 and completed == len(steps):
        overall = "completed"
    elif awaiting_human and not ready_machine:
        overall = "awaiting_human"
    elif failed_steps and not ready_machine:
        overall = "blocked"
    elif ready_machine:
        overall = "ready"
    else:
        overall = "blocked"

    return {
        "overall_status": overall,
        "total_steps": len(steps),
        "completed_steps": completed,
        "ready_machine": ready_machine,
        "awaiting_human": awaiting_human,
        "failed_steps": failed_steps,
    }


def render_tutorial_markdown(tutorial: Dict[str, Any], step_results: Dict[str, Dict[str, Any]] | None = None) -> str:
    """Render dual human + machine operational tutorial in Markdown with ! actionable lines."""
    results = step_results or {}
    lines: List[str] = [
        f"# {tutorial.get('title', 'Cotutorial Runbook')}",
        "",
        f"- **ID**: `{tutorial.get('id', 'unknown')}`",
        f"- **Schema**: `{tutorial.get('schema', 'cotutorial.tutorial/v1')}`",
        f"- **Source**: `{tutorial.get('generator', 'template')}`",
    ]
    if tutorial.get("plan_hash"):
        lines.append(f"- **Plan Hash**: `sha256:{tutorial['plan_hash']}`")
    summary = str(tutorial.get("summary") or "").strip()
    if summary:
        lines.extend(["", summary])

    lines.extend(["", "## Steps", ""])
    for idx, step in enumerate(tutorial.get("steps") or [], start=1):
        sid = str(step.get("id", f"step-{idx}"))
        actor = str(step.get("actor", "machine")).upper()
        rec = results.get(sid) or {}
        st = str(rec.get("status") or step.get("status") or "pending")
        lines.append(f"### {idx}. [{actor}] {step.get('title', sid)} (`{sid}` — `{st}`)")
        desc = str(step.get("description") or "").strip()
        if desc:
            lines.extend(["", desc])
        deps = step.get("depends_on") or []
        if deps:
            lines.append(f"- Depends on: {', '.join(f'`{d}`' for d in deps)}")
        for link in step.get("bang_links") or []:
            lines.append(f"!{link}")
        for cmd in step.get("bang_commands") or []:
            lines.append(f"!{cmd}")
        if rec.get("message"):
            lines.append(f"- Observation: {rec['message']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_terminal_view(tutorial: Dict[str, Any], step_results: Dict[str, Dict[str, Any]] | None = None) -> str:
    """Render concise terminal checklist highlighting AUTO vs HUMAN steps and ! commands."""
    results = step_results or {}
    state = reduce_run_state(tutorial, results)
    lines: List[str] = [
        f"== {tutorial.get('title', tutorial.get('id', 'tutorial'))} [{state['overall_status']}] ==",
        f"Progress: {state['completed_steps']}/{state['total_steps']} steps",
    ]
    for idx, step in enumerate(tutorial.get("steps") or [], start=1):
        sid = str(step.get("id", f"step-{idx}"))
        actor = "AUTO" if step.get("actor") == "machine" else "HUMAN"
        rec = results.get(sid) or {}
        st = str(rec.get("status") or step.get("status") or "pending")
        lines.append(f"  {idx}. [{actor:<5}] [{st:<10}] {step.get('title', sid)} ({sid})")
        if rec.get("message"):
            lines.append(f"     -> {rec['message']}")
        if st in ("pending", "failed", "awaiting_human"):
            for link in step.get("bang_links") or []:
                lines.append(f"!{link}")
            for cmd in step.get("bang_commands") or []:
                lines.append(f"!{cmd}")
    return "\n".join(lines)
