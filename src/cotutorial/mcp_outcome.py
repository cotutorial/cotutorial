"""Interpret Twinerd tool outcomes without persisting payloads in run records."""

from __future__ import annotations

import json
from typing import Any


def decode_payload(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def mcp_outcome(reply: Any, tool: str) -> str:
    """Inspect both MCP envelopes and business results. Failure takes precedence."""
    signals: set[str] = set()

    def status(value: Any) -> None:
        text = str(value).strip().lower()
        if text in {"denied", "refused", "forbidden", "unauthorized", "rejected", "blocked"}:
            signals.add("denied")
        elif text in {"timeout", "timed_out", "deadline_exceeded"}:
            signals.add("timeout")
        elif text in {"error", "failed", "failure", "disconnected", "not_found", "unavailable"}:
            signals.add("error")
        elif (tool, text) in {("control_acquire", "acquired"), ("app_launch", "launched"),
                               ("app_close", "close_signal_sent")}:
            signals.add("success")
        elif text in {"ok", "success", "succeeded", "passed", "connected", "completed", "ready"}:
            signals.add("success")
        else:
            signals.add("ambiguous")

    def inspect(value: Any, depth: int = 0) -> None:
        if depth > 6:
            signals.add("ambiguous")
            return
        value = decode_payload(value)
        if isinstance(value, str):
            status(value)
            return
        if isinstance(value, list):
            if tool in {"targets_list", "windows_list"} and all(isinstance(row, dict) for row in value):
                signals.add("success")
            else:
                signals.add("ambiguous")
            return
        if not isinstance(value, dict):
            signals.add("ambiguous")
            return
        if value.get("denied") is True or value.get("refused") is True:
            signals.add("denied")
        if value.get("isError") is True or value.get("error"):
            signals.add("error")
        if "isError" in value and not isinstance(value["isError"], bool):
            signals.add("ambiguous")
        for key in ("ok", "success", "passed", "dispatched", "allowed"):
            if key in value:
                if value[key] is False:
                    signals.add("denied" if key == "allowed" else "error")
                elif value[key] is True:
                    signals.add("success")
                else:
                    signals.add("ambiguous")
        if tool == "app_launch" and "launched" in value:
            # Twinerd also reports a boolean and a child PID. Neither proves exit.
            pid = value.get("pid")
            if value["launched"] is False:
                signals.add("error")
            elif value["launched"] is True and type(pid) is int and pid > 0:
                signals.add("success")
            else:
                signals.add("ambiguous")
        if tool == "desktop_notify" and "sent" in value:
            if value["sent"] is False:
                signals.add("error")
            elif value["sent"] is True:
                signals.add("success")
            else:
                signals.add("ambiguous")
        if "status" in value:
            status(value["status"])
        for key in ("structuredContent", "result", "data"):
            if key in value and value[key] is not None:
                inspect(value[key], depth + 1)
        for part in value.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                inspect(part.get("text"), depth + 1)
        if tool == "desktop_observe" and (value.get("images") or value.get("frame_id")):
            signals.add("success")
        if tool == "targets_list" and (value.get("id") or value.get("target_id")):
            signals.add("success")
        if tool in {"kasm_workspace_create", "educational_session_start"} and value.get("session_id"):
            signals.add("success")

    inspect(reply)
    return next((s for s in ("denied", "timeout", "error", "ambiguous", "success") if s in signals), "ambiguous")
