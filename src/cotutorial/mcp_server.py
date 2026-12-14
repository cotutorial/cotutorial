"""Fail-closed stdlib JSON-RPC 2.0 MCP stdio server for ``cotutorial`` (PLF-009)."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Mapping, Optional, TextIO

from cotutorial import __version__ as SERVER_VERSION
from cotutorial.ecosystem_bridge import discover_ecosystem_status, list_dockuri_procedures
from cotutorial.surface_executor import discover_surfaces
from cotutorial.task_router import route_tutorial_step

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "cotutorial"

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "registry_search",
        "description": "Search or list registered Co-Tutorial Dockuri procedure URIs (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional substring filter over URI or description."}
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "task_plan",
        "description": "Route and plan a single Co-Tutorial step fail-closed without executing or granting authority.",
        "inputSchema": {
            "type": "object",
            "required": ["description"],
            "properties": {
                "description": {"type": "string"},
                "url": {"type": "string"},
                "env": {"type": "string"},
                "requires_login": {"type": "boolean"},
                "takes_secret": {"type": "boolean"},
                "has_captcha": {"type": "boolean"},
                "requires_2fa": {"type": "boolean"},
                "requires_root": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "surfaces_discover",
        "description": "Discover available TUI, GUI, and VUI surface backends (observation-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "env": {"type": "string", "default": "all"},
                "target": {"type": "string", "default": "default"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ecosystem_status",
        "description": "Report live readiness across Lockerless, TellMesh/Twinerd, PersonAuth, OQLLM, and Dockuri.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


def list_mcp_tools() -> List[Dict[str, Any]]:
    """Return a copy of the registered MCP tool specifications."""
    return [dict(tool) for tool in MCP_TOOLS]


def call_mcp_tool(name: str, arguments: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Dispatch a single read-only/planning MCP tool call fail-closed."""
    args: Dict[str, Any] = dict(arguments or {})
    if name == "registry_search":
        query = str(args.get("query") or "")
        procedures = list_dockuri_procedures(query=query)
        return {"ok": True, "query": query, "count": len(procedures), "procedures": procedures}

    if name == "task_plan":
        description = str(args.get("description") or "").strip()
        if not description:
            raise ValueError("Missing required 'description' argument for task_plan")
        step_payload: Dict[str, Any] = {
            "step_id": "mcp-plan-1",
            "description": description,
            "url": str(args.get("url") or ""),
            "requires_login": bool(args.get("requires_login", False)),
            "takes_secret": bool(args.get("takes_secret", False)),
            "has_captcha": bool(args.get("has_captcha", False)),
            "requires_2fa": bool(args.get("requires_2fa", False)),
            "requires_root": bool(args.get("requires_root", False)),
        }
        env = args.get("env")
        return route_tutorial_step(step_payload, env=str(env) if env is not None else None)

    if name == "surfaces_discover":
        env = str(args.get("env") or "all")
        target = str(args.get("target") or "default")
        return discover_surfaces(env=env, target=target)

    if name == "ecosystem_status":
        return discover_ecosystem_status()

    raise KeyError(f"Unknown MCP tool: {name}")


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_jsonrpc_message(raw_message: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Handle one parsed JSON-RPC 2.0 request/notification dict."""
    if not isinstance(raw_message, Mapping) or raw_message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(raw_message.get("id") if isinstance(raw_message, Mapping) else None, -32600, "Invalid JSON-RPC 2.0 request")

    method = raw_message.get("method")
    msg_id = raw_message.get("id")
    params = raw_message.get("params")

    if not isinstance(method, str) or not method:
        return _jsonrpc_error(msg_id, -32600, "Missing method")

    if method == "notifications/initialized" and msg_id is None:
        return None
    if msg_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        result = {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": list_mcp_tools()}}

    if method == "tools/call":
        if not isinstance(params, Mapping) or not isinstance(params.get("name"), str):
            return _jsonrpc_error(msg_id, -32602, "tools/call requires params.name")
        tool_name = params["name"]
        tool_args = params.get("arguments")
        if tool_args is not None and not isinstance(tool_args, Mapping):
            return _jsonrpc_error(msg_id, -32602, "tools/call params.arguments must be an object")
        try:
            payload = call_mcp_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except KeyError as exc:
            return _jsonrpc_error(msg_id, -32601, str(exc))
        except ValueError as exc:
            return _jsonrpc_error(msg_id, -32602, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _jsonrpc_error(msg_id, -32603, f"Internal MCP tool error: {exc}")

    return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")


def serve_mcp_stdio(stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    """Serve line-delimited JSON-RPC 2.0 MCP requests over stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp: Optional[Dict[str, Any]] = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
        else:
            resp = handle_jsonrpc_message(msg)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve_mcp_stdio())
