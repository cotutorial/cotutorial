"""Fail-closed stdlib JSON-RPC 2.0 MCP stdio server for ``cotutorial`` (PLF-009)."""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Mapping, Optional, TextIO

from cotutorial import __version__ as SERVER_VERSION
from cotutorial.contracts import LOCAL_TOOLS as _LOCAL
from cotutorial.diagnostic_catalog import DiagnosticCatalog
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
    {
        "name": "markdown_plan",
        "description": "Validate a single cotutorial.md / COTUTORIAL.md / *.cotutorial.md file and return its wave plan (read-only, never executes).",
        "inputSchema": {
            "type": "object",
            "required": ["path"],
            "properties": {
                "path": {"type": "string", "minLength": 1, "maxLength": 1024},
            },
            "additionalProperties": False,
        },
    },
]


def _local_tools():
    from cotutorial.contracts import build_mcp_tools
    tools = []
    for tool in build_mcp_tools():
        if tool["name"] in _LOCAL:
            schema = tool["inputSchema"]
            schema["additionalProperties"] = False
            if "query" in schema["properties"]:
                schema["properties"]["query"].update(minLength=1, maxLength=4096)
            tool["annotations"] = {"readOnlyHint": True, "destructiveHint": False,
                                   "openWorldHint": tool["name"] == "cotutorial_heyasa_status"}
            tools.append(tool)
    return tools


def list_mcp_tools() -> List[Dict[str, Any]]:
    """Return a copy of the registered MCP tool specifications."""
    return [dict(tool) for tool in MCP_TOOLS] + _local_tools()


def call_mcp_tool(
    name: str, arguments: Optional[Mapping[str, Any]] = None, *, catalog: DiagnosticCatalog | None = None,
) -> Dict[str, Any]:
    """Dispatch a single read-only/planning MCP tool call fail-closed."""
    args: Dict[str, Any] = dict(arguments or {})
    if name == "cotutorial_ask":
        from cotutorial.ask import plan
        if set(args) != {"query"}:
            raise ValueError("Expected only query")
        return plan(args["query"], catalog=catalog)
    if name == "cotutorial_heyasa_preflight":
        from cotutorial.heyasa_publish import preflight
        if set(args) - {"scope"}:
            raise ValueError("Expected only scope")
        return preflight(protocol="mcp", scope=args.get("scope", "deployment"))
    if name == "cotutorial_heyasa_status":
        from cotutorial.heyasa_publish import inspect_release
        if args:
            raise ValueError("This operation accepts no arguments")
        return inspect_release(protocol="mcp")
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

    if name == "markdown_plan":
        from cotutorial.markdown_scenario import MarkdownScenarioError, parse_markdown_scenario
        from cotutorial.runner import plan_tutorial

        if set(args) != {"path"}:
            raise ValueError("Expected only 'path' argument for markdown_plan")
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Missing required 'path' argument for markdown_plan")
        try:
            parsed = parse_markdown_scenario(raw_path, require_embedded_json=True)
            tut, waves = plan_tutorial(raw_path)
        except MarkdownScenarioError as exc:
            raise ValueError(str(exc)) from exc
        return {
            "ok": True,
            "path": str(parsed.path),
            "kind": parsed.kind,
            "title": parsed.title,
            "execution_authorized": False,
            "waves": waves,
            "tutorial": tut.to_dict(),
        }

    raise KeyError(f"Unknown MCP tool: {name}")


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_jsonrpc_message(
    raw_message: Mapping[str, Any], *, profile: str = "standard", catalog: DiagnosticCatalog | None = None,
) -> Optional[Dict[str, Any]]:
    """Handle one parsed JSON-RPC 2.0 request/notification dict."""
    if not isinstance(raw_message, Mapping) or raw_message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(raw_message.get("id") if isinstance(raw_message, Mapping) else None, -32600, "Invalid JSON-RPC 2.0 request")

    method = raw_message.get("method")
    msg_id = raw_message.get("id")
    params = raw_message.get("params")

    if not isinstance(method, str) or not method:
        return _jsonrpc_error(msg_id, -32600, "Missing method")

    if profile not in ("local", "full", "standard"):
        raise ValueError("Unknown stdio profile")
    if params is not None and not isinstance(params, Mapping):
        return _jsonrpc_error(msg_id, -32602, "Expected params object")
    if msg_id is None:
        return None

    if method == "initialize":
        requested = (params or {}).get("protocolVersion")
        supported = ("2025-11-25", "2025-06-18", "2025-03-26", MCP_PROTOCOL_VERSION)
        result = {
            "protocolVersion": requested if requested in supported else MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        if profile == "full":
            from cotutorial.runner import MCP_TOOLS as full_tools
            markdown_tool = next(t for t in MCP_TOOLS if t["name"] == "markdown_plan")
            tools = [t for t in full_tools if t["name"] not in _LOCAL and t["name"] != "markdown_plan"] + [markdown_tool] + _local_tools()
        else:
            tools = _local_tools() if profile == "local" else list_mcp_tools()
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools}}

    if method == "tools/call":
        if not isinstance(params, Mapping) or not isinstance(params.get("name"), str):
            return _jsonrpc_error(msg_id, -32602, "tools/call requires params.name")
        tool_name = params["name"]
        tool_args = params.get("arguments")
        if tool_args is not None and not isinstance(tool_args, Mapping):
            return _jsonrpc_error(msg_id, -32602, "tools/call params.arguments must be an object")
        if tool_name not in _LOCAL:
            if profile == "local":
                return _jsonrpc_error(msg_id, -32601, "Unknown local tool")
            if profile == "full" and tool_name != "markdown_plan":
                from cotutorial.runner import handle_jsonrpc
                return handle_jsonrpc(dict(raw_message))
        try:
            payload = call_mcp_tool(tool_name, tool_args, catalog=catalog)
            meta = {}
            if tool_name in _LOCAL:
                from cotutorial.contracts import COTUTORIAL_OPERATIONS
                op = next(op for op in COTUTORIAL_OPERATIONS if op.get("mcp") == tool_name)
                meta = {"_meta": {"operation_id": op["id"], "uri": op["uri"], "urn": op["urn"]}}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                    **meta,
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except KeyError as exc:
            return _jsonrpc_error(msg_id, -32601, str(exc))
        except ValueError as exc:
            return _jsonrpc_error(msg_id, -32602, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _jsonrpc_error(msg_id, -32603, "Internal MCP tool error")

    return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")


def serve_mcp_stdio(
    stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None, *,
    profile: str = "standard", catalog: DiagnosticCatalog | None = None,
) -> int:
    """Serve line-delimited JSON-RPC 2.0 MCP requests over stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    if catalog is None:
        from cotutorial.repo_registry import diagnostic_catalog_from_env

        try:
            catalog = diagnostic_catalog_from_env()
        except (OSError, ValueError, KeyError):
            out_stream.write(
                json.dumps(
                    _jsonrpc_error(None, -32603, "invalid_repo_registry"),
                    ensure_ascii=False,
                )
                + "\n"
            )
            out_stream.flush()
            return 2
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp: Optional[Dict[str, Any]] = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
        else:
            resp = handle_jsonrpc_message(msg, profile=profile, catalog=catalog)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve_mcp_stdio())
