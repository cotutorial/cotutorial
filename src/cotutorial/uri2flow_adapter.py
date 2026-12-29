# SPDX-License-Identifier: Apache-2.0
"""Read-only, metadata-only consumer adapter for tellmesh/uri2flow graphs.

Translates either an expanded ``uri2flow expand --json`` workflow graph or a
``tellmesh.uri2flow.io-contract/v1`` export into a validated ``Tutorial`` with
strict URI, three-URN (``inputs_urn``, ``logic_urn``, ``outputs_urn``), and
metadata-only ``runtimeRef`` checks. Never executes operations, shells out,
imports tellmesh at runtime, or grants execution/acceptance authority.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cotutorial.models import Tutorial

URI2FLOW_ADAPTER_SCHEMA = "cotutorial.uri2flow-adapter/v1"
IO_CONTRACT_SCHEMA = "tellmesh.uri2flow.io-contract/v1"
ALLOWED_OPERATIONS = frozenset({"resolve"})
_FORBIDDEN_AUTHORITY_FLAGS = (
    "execution_allowed",
    "executed_on_export",
    "executed",
    "acceptance_granted",
)


@dataclass(frozen=True)
class Uri2FlowImportResult:
    """Validated read-only import result with non-executing boundary flags."""

    tutorial: Tutorial
    source_kind: str
    graph_digest: str
    plan_hash: str
    node_count: int
    edge_count: int
    schema: str = URI2FLOW_ADAPTER_SCHEMA
    metadata_only: bool = True
    executed: bool = False
    execution_allowed: bool = False
    acceptance_granted: bool = False
    production_gate: str = "HOLD"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "source_kind": self.source_kind,
            "graph_digest": self.graph_digest,
            "plan_hash": self.plan_hash,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "metadata_only": self.metadata_only,
            "executed": self.executed,
            "execution_allowed": self.execution_allowed,
            "acceptance_granted": self.acceptance_granted,
            "production_gate": self.production_gate,
            "tutorial": self.tutorial.to_dict(),
        }


def _canonical_digest(payload: Mapping[str, Any]) -> str:
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"URI2Flow payload is not valid canonical JSON: {exc}") from exc
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _reject_authority_claims(payload: Mapping[str, Any]) -> None:
    for flag in _FORBIDDEN_AUTHORITY_FLAGS:
        if payload.get(flag) is True:
            raise ValueError(f"URI2Flow payload must not claim {flag}=true (metadata-only)")


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Invalid JSON numeric constant in URI2Flow payload: {token}")


def _resolve_field(
    node_id: str,
    primary: Mapping[str, Any],
    primary_keys: tuple[str, ...],
    fallback: Mapping[str, Any],
    fallback_keys: tuple[str, ...],
    label: str,
) -> Any:
    found: list[tuple[str, Any]] = []
    for source_name, mapping, keys in (
        ("payload", primary, primary_keys),
        ("node", fallback, fallback_keys),
    ):
        for key in keys:
            if key in mapping and mapping[key] is not None:
                found.append((f"{source_name}.{key}", mapping[key]))
    if not found:
        raise ValueError(f"Step {node_id}: missing_reference for {label}")
    first_val = found[0][1]
    first_norm = first_val.strip() if isinstance(first_val, str) else first_val
    for src_key, val in found[1:]:
        norm = val.strip() if isinstance(val, str) else val
        if norm != first_norm:
            raise ValueError(
                f"Step {node_id}: conflicting values for {label} ({found[0][0]} vs {src_key})"
            )
    return first_val


def _validate_dag_and_continuity(
    steps: list[dict[str, Any]],
    edges: list[tuple[str, str]],
    *,
    require_edge_urn_continuity: bool,
) -> None:
    by_id = {step["id"]: step for step in steps}
    adj: dict[str, list[str]] = {sid: [] for sid in by_id}
    indeg: dict[str, int] = dict.fromkeys(by_id, 0)
    for src, dst in edges:
        if src not in by_id or dst not in by_id:
            raise ValueError(f"Unknown edge endpoint: {src} -> {dst}")
        if src == dst:
            raise ValueError(f"Self-dependency cycle detected on step '{src}'")
        adj[src].append(dst)
        indeg[dst] += 1
        if require_edge_urn_continuity:
            src_out = by_id[src]["outputs_urn"].strip()
            dst_in = by_id[dst]["inputs_urn"].strip()
            if src_out != dst_in:
                raise ValueError(
                    f"type_conflict on edge {src} -> {dst}: "
                    f"outputs_urn '{src_out}' != inputs_urn '{dst_in}'"
                )

    queue = deque(sid for sid, deg in indeg.items() if deg == 0)
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if visited != len(by_id):
        raise ValueError("graph cycle detected in URI2Flow workflow")


def _append_edge(
    src: str,
    dst: str,
    edges: list[tuple[str, str]],
    seen: set[tuple[str, str]],
    deps_by_target: dict[str, list[str]],
) -> None:
    pair = (src, dst)
    if pair not in seen:
        seen.add(pair)
        edges.append(pair)
        deps_by_target.setdefault(dst, []).append(src)


def _runtime_ref_key(runtime_ref: Any, step_id: str) -> str:
    if isinstance(runtime_ref, str):
        return runtime_ref.strip()
    if isinstance(runtime_ref, Mapping):
        ref = runtime_ref.get("ref") if "ref" in runtime_ref else runtime_ref.get("id")
        if isinstance(ref, str) and ref.strip():
            return ref.strip()
    raise ValueError(f"Step {step_id}: unknown_runtime (unreadable runtimeRef)")


def _extract_expanded_graph(
    payload: Mapping[str, Any],
    *,
    strict_operation: bool,
) -> tuple[str, str, str, list[dict[str, Any]], list[tuple[str, str]]]:
    graph = payload["graph"]
    if not isinstance(graph, Mapping):
        raise ValueError("URI2Flow 'graph' must be a mapping")
    _reject_authority_claims(graph)
    raw_nodes = graph.get("nodes")
    if not isinstance(raw_nodes, Sequence) or isinstance(raw_nodes, (str, bytes)) or not raw_nodes:
        raise ValueError("URI2Flow graph.nodes must be a non-empty list")

    graph_id = str(graph.get("id") or "uri2flow-graph").strip()
    graph_title = str(graph.get("title") or graph_id).strip()
    graph_summary = str(graph.get("description") or f"Read-only import of URI2Flow graph '{graph_id}'").strip()

    steps: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    edges: list[tuple[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    deps_by_target: dict[str, list[str]] = {}

    for idx, node in enumerate(raw_nodes):
        if not isinstance(node, Mapping):
            raise ValueError(f"graph.nodes[{idx}] must be a mapping")
        _reject_authority_claims(node)
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError(f"graph.nodes[{idx}].id must be a non-empty string")
        node_id = node_id.strip()
        if node_id in seen_ids:
            raise ValueError(f"Duplicate node id '{node_id}' in URI2Flow graph")
        seen_ids.add(node_id)

        operation = node.get("operation")
        if strict_operation and operation not in ALLOWED_OPERATIONS:
            raise ValueError(
                f"Step {node_id}: unsupported operation {operation!r} "
                f"(expected one of {sorted(ALLOWED_OPERATIONS)})"
            )

        node_payload = node.get("payload")
        if node_payload is None:
            node_payload = {}
        if not isinstance(node_payload, Mapping):
            raise ValueError(f"Step {node_id}: payload must be a mapping")
        _reject_authority_claims(node_payload)

        uri = _resolve_field(node_id, {}, (), node, ("uri", "process_uri"), "uri")
        inputs_urn = _resolve_field(node_id, node_payload, ("input", "inputs_urn"), node, ("inputs_urn", "input_urn"), "inputs_urn")
        logic_urn = _resolve_field(node_id, node_payload, ("action", "logic_urn"), node, ("logic_urn",), "logic_urn")
        outputs_urn = _resolve_field(node_id, node_payload, ("output", "outputs_urn"), node, ("outputs_urn", "output_urn"), "outputs_urn")
        runtime_ref = _resolve_field(node_id, node_payload, ("runtimeRef", "runtime_ref"), node, ("runtimeRef", "runtime_ref"), "runtimeRef")

        raw_deps = node.get("depends_on")
        if raw_deps is not None:
            if not isinstance(raw_deps, list) or not all(isinstance(d, str) and d.strip() for d in raw_deps):
                raise ValueError(f"Step {node_id}: depends_on must be a list of non-empty strings")
            for dep in raw_deps:
                _append_edge(dep.strip(), node_id, edges, seen_edges, deps_by_target)

        steps.append({
            "id": node_id,
            "title": str(node.get("title") or node_id).strip(),
            "actor": "machine",
            "kind": "read",
            "description": str(node.get("description") or f"URI2Flow node {node_id}").strip(),
            "depends_on": [],
            "requires_grant": False,
            "actions": [],
            "triggers": [],
            "sensors": [],
            "uri": uri,
            "inputs_urn": inputs_urn,
            "logic_urn": logic_urn,
            "outputs_urn": outputs_urn,
            "runtimeRef": runtime_ref,
        })

    raw_edges = graph.get("edges") or []
    if not isinstance(raw_edges, list):
        raise ValueError("URI2Flow graph.edges must be a list")
    for idx, edge in enumerate(raw_edges):
        if not isinstance(edge, Mapping):
            raise ValueError(f"graph.edges[{idx}] must be a mapping")
        edge_type = edge.get("type", "depends_on")
        if edge_type != "depends_on":
            continue
        src = edge.get("from")
        dst = edge.get("to")
        if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
            raise ValueError(f"graph.edges[{idx}] requires non-empty string 'from' and 'to'")
        _append_edge(src.strip(), dst.strip(), edges, seen_edges, deps_by_target)

    for step in steps:
        step["depends_on"] = deps_by_target.get(step["id"], [])
    return graph_id, graph_title, graph_summary, steps, edges


def _extract_io_contract(
    payload: Mapping[str, Any],
) -> tuple[str, str, str, list[dict[str, Any]], list[tuple[str, str]]]:
    if payload.get("executed_on_export") is not False:
        raise ValueError("URI2Flow IO contract export requires executed_on_export=false")
    raw_ops = payload.get("operations")
    if not isinstance(raw_ops, Sequence) or isinstance(raw_ops, (str, bytes)) or not raw_ops:
        raise ValueError("URI2Flow IO contract operations must be a non-empty list")

    source_id = str(payload.get("source") or "uri2flow-io-contract").strip()
    version = str(payload.get("version") or "0.1.0").strip()
    summary = f"Read-only import of URI2Flow IO contract '{source_id}' v{version}"

    steps: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    edges: list[tuple[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    deps_by_target: dict[str, list[str]] = {}

    for idx, op in enumerate(raw_ops):
        if not isinstance(op, Mapping):
            raise ValueError(f"operations[{idx}] must be a mapping")
        _reject_authority_claims(op)
        op_id = op.get("id")
        if not isinstance(op_id, str) or not op_id.strip():
            raise ValueError(f"operations[{idx}].id must be a non-empty string")
        op_id = op_id.strip()
        if op_id in seen_ids:
            raise ValueError(f"Duplicate operation id '{op_id}' in URI2Flow IO contract")
        seen_ids.add(op_id)

        uri = _resolve_field(op_id, {}, (), op, ("uri", "process_uri"), "uri")
        inputs_urn = _resolve_field(op_id, {}, (), op, ("inputs_urn", "input_urn"), "inputs_urn")
        logic_urn = _resolve_field(op_id, {}, (), op, ("logic_urn",), "logic_urn")
        outputs_urn = _resolve_field(op_id, {}, (), op, ("outputs_urn", "output_urn"), "outputs_urn")
        runtime_ref = _resolve_field(op_id, {}, (), op, ("runtimeRef", "runtime_ref"), "runtimeRef")

        raw_deps = op.get("depends_on")
        if raw_deps is not None:
            if not isinstance(raw_deps, list) or not all(isinstance(d, str) and d.strip() for d in raw_deps):
                raise ValueError(f"Step {op_id}: depends_on must be a list of non-empty strings")
            for dep in raw_deps:
                _append_edge(dep.strip(), op_id, edges, seen_edges, deps_by_target)

        steps.append({
            "id": op_id,
            "title": str(op.get("title") or op_id).strip(),
            "actor": "machine",
            "kind": "read",
            "description": str(op.get("description") or f"URI2Flow operation {op_id}").strip(),
            "depends_on": [],
            "requires_grant": False,
            "actions": [],
            "triggers": [],
            "sensors": [],
            "uri": uri,
            "inputs_urn": inputs_urn,
            "logic_urn": logic_urn,
            "outputs_urn": outputs_urn,
            "runtimeRef": runtime_ref,
        })

    for step in steps:
        step["depends_on"] = deps_by_target.get(step["id"], [])
    return source_id, source_id, summary, steps, edges


def import_uri2flow_graph(
    payload: Mapping[str, Any],
    *,
    require_edge_urn_continuity: bool = True,
    allowed_runtime_refs: Collection[str] | None = None,
    strict_operation: bool = True,
) -> Uri2FlowImportResult:
    """Validate and convert a URI2Flow graph or IO contract into a metadata-only Tutorial."""
    if not isinstance(payload, Mapping):
        raise ValueError("URI2Flow payload must be a JSON object mapping")
    graph_digest = _canonical_digest(payload)
    _reject_authority_claims(payload)

    if isinstance(payload.get("graph"), Mapping):
        source_kind = "uri2flow_expanded_graph"
        tut_id, title, summary, steps, edges = _extract_expanded_graph(
            payload, strict_operation=strict_operation
        )
    elif payload.get("schema") == IO_CONTRACT_SCHEMA:
        source_kind = "uri2flow_io_contract_v1"
        tut_id, title, summary, steps, edges = _extract_io_contract(payload)
    else:
        raise ValueError(
            "Unsupported URI2Flow payload: expected expanded 'graph' object "
            f"or schema='{IO_CONTRACT_SCHEMA}'"
        )

    _validate_dag_and_continuity(
        steps, edges, require_edge_urn_continuity=require_edge_urn_continuity
    )

    if allowed_runtime_refs is not None:
        allowset = frozenset(ref.strip() for ref in allowed_runtime_refs)
        for step in steps:
            rt_key = _runtime_ref_key(step["runtimeRef"], step["id"])
            if rt_key not in allowset:
                raise ValueError(
                    f"Step {step['id']}: unknown_runtime '{rt_key}' not in allowed_runtime_refs"
                )

    tutorial = Tutorial.from_dict(
        {
            "schema": "cotutorial.tutorial/v1",
            "id": tut_id,
            "title": title,
            "summary": summary,
            "generator": URI2FLOW_ADAPTER_SCHEMA,
            "steps": steps,
        },
        require_urn_metadata=True,
    )
    plan_hash = tutorial.compute_plan_hash()
    return Uri2FlowImportResult(
        tutorial=tutorial,
        source_kind=source_kind,
        graph_digest=graph_digest,
        plan_hash=plan_hash,
        node_count=len(steps),
        edge_count=len(edges),
    )


def import_uri2flow_json(
    raw_json: str,
    *,
    require_edge_urn_continuity: bool = True,
    allowed_runtime_refs: Collection[str] | None = None,
    strict_operation: bool = True,
) -> Uri2FlowImportResult:
    """Strictly parse JSON (rejecting NaN/Infinity) and import as a metadata-only Tutorial."""
    if not isinstance(raw_json, str):
        raise ValueError("URI2Flow JSON input must be a string")
    try:
        parsed = json.loads(raw_json, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid URI2Flow JSON: {exc}") from exc
    return import_uri2flow_graph(
        parsed,
        require_edge_urn_continuity=require_edge_urn_continuity,
        allowed_runtime_refs=allowed_runtime_refs,
        strict_operation=strict_operation,
    )
