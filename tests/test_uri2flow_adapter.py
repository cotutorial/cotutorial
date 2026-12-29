# SPDX-License-Identifier: Apache-2.0
"""Tests for the read-only, metadata-only tellmesh/uri2flow graph consumer adapter."""

from __future__ import annotations

import copy
import json
import unittest

from cotutorial.uri2flow_adapter import (
    IO_CONTRACT_SCHEMA,
    URI2FLOW_ADAPTER_SCHEMA,
    import_uri2flow_graph,
    import_uri2flow_json,
)

_ALLOWED_RUNTIME = frozenset({"urn:example:runtime:policy-static:v1"})


def _products_graph(description: str = "Two items at 7.50 PLN and one at 22.00 PLN = 37.00 PLN.") -> dict:
    return {
        "nl2uri": {"version": 1, "kind": "workflow_graph", "source": "compact_uri_flow"},
        "graph": {
            "id": "products",
            "version": 1,
            "kind": "workflow",
            "description": description,
            "nodes": [
                {
                    "id": "total",
                    "uri": "https://example.invalid/process/product-total/v2",
                    "operation": "resolve",
                    "kind": "query",
                    "payload": {
                        "input": "urn:example:uri2flow:schema:product-lines:v1",
                        "action": "urn:example:uri2flow:logic:product-total:policy-v1",
                        "output": "urn:example:uri2flow:schema:money:v1",
                        "runtimeRef": "urn:example:runtime:policy-static:v1",
                    },
                },
                {
                    "id": "label",
                    "uri": "https://example.invalid/process/currency-label/v2",
                    "operation": "resolve",
                    "kind": "query",
                    "payload": {
                        "input": "urn:example:uri2flow:schema:money:v1",
                        "action": "urn:example:uri2flow:logic:currency-label:policy-v1",
                        "output": "urn:example:uri2flow:schema:summary:v1",
                        "runtimeRef": "urn:example:runtime:policy-static:v1",
                    },
                    "depends_on": ["total"],
                },
            ],
            "edges": [{"from": "total", "to": "label", "type": "depends_on"}],
        },
    }


def _io_contract_export() -> dict:
    return {
        "schema": IO_CONTRACT_SCHEMA,
        "source": "atlas-r645-parity",
        "version": "0.1.0",
        "executed_on_export": False,
        "status": "VALIDATED_DRAFT",
        "deployment_status": "NOT_DEPLOYED",
        "operations": [
            {
                "id": "step-1",
                "inputs": ["workflow_spec"],
                "outputs": ["step_artifact"],
                "uri": "uritime://atlas/r645/step-1",
                "inputs_urn": "urn:uritime:io:workflow-spec:v1",
                "logic_urn": "urn:uritime:logic:extract-metadata:v1",
                "outputs_urn": "urn:uritime:io:step-artifact:v1",
                "runtimeRef": "urn:uritime:runtime:metadata-only:v1",
            },
            {
                "id": "step-2",
                "inputs": ["step_artifact"],
                "outputs": ["qualification_report"],
                "depends_on": ["step-1"],
                "uri": "uritime://atlas/r645/step-2",
                "inputs_urn": "urn:uritime:io:step-artifact:v1",
                "logic_urn": "urn:uritime:logic:qualify-report:v1",
                "outputs_urn": "urn:uritime:io:qualification-report:v1",
                "runtimeRef": "urn:uritime:runtime:metadata-only:v1",
            },
        ],
    }


class TestUri2FlowAdapter(unittest.TestCase):
    def test_expanded_graph_roundtrip_and_boundaries(self) -> None:
        graph = _products_graph()
        res1 = import_uri2flow_graph(graph, allowed_runtime_refs=_ALLOWED_RUNTIME)
        res2 = import_uri2flow_graph(graph, allowed_runtime_refs=_ALLOWED_RUNTIME)

        self.assertEqual(res1.schema, URI2FLOW_ADAPTER_SCHEMA)
        self.assertEqual(res1.source_kind, "uri2flow_expanded_graph")
        self.assertEqual(res1.node_count, 2)
        self.assertEqual(res1.edge_count, 1)
        self.assertEqual(res1.plan_hash, res2.plan_hash)
        self.assertEqual(res1.graph_digest, res2.graph_digest)
        self.assertTrue(res1.graph_digest.startswith("sha256:"))

        self.assertTrue(res1.metadata_only)
        self.assertFalse(res1.executed)
        self.assertFalse(res1.execution_allowed)
        self.assertFalse(res1.acceptance_granted)
        self.assertEqual(res1.production_gate, "HOLD")

        d = res1.to_dict()
        steps = d["tutorial"]["steps"]
        self.assertEqual(steps[0]["uri"], "https://example.invalid/process/product-total/v2")
        self.assertEqual(steps[0]["inputs_urn"], "urn:example:uri2flow:schema:product-lines:v1")
        self.assertEqual(steps[0]["logic_urn"], "urn:example:uri2flow:logic:product-total:policy-v1")
        self.assertEqual(steps[0]["outputs_urn"], "urn:example:uri2flow:schema:money:v1")
        self.assertEqual(steps[0]["runtimeRef"], "urn:example:runtime:policy-static:v1")
        self.assertEqual(steps[0]["kind"], "read")
        self.assertEqual(steps[0]["actions"], [])
        self.assertEqual(steps[1]["depends_on"], ["total"])

    def test_language_descriptions_preserve_plan_hash_and_steps(self) -> None:
        pl = import_uri2flow_graph(_products_graph("Dwie sztuki po 7,50 PLN i jedna za 22,00 PLN."))
        de = import_uri2flow_graph(_products_graph("Zwei Stück zu 7,50 PLN und eines zu 22,00 PLN."))
        en = import_uri2flow_graph(_products_graph("Two items at 7.50 PLN and one at 22.00 PLN."))

        self.assertEqual(pl.plan_hash, de.plan_hash)
        self.assertEqual(pl.plan_hash, en.plan_hash)
        self.assertEqual(pl.to_dict()["tutorial"]["steps"], de.to_dict()["tutorial"]["steps"])
        self.assertEqual(pl.to_dict()["tutorial"]["steps"], en.to_dict()["tutorial"]["steps"])
        self.assertNotEqual(pl.graph_digest, en.graph_digest)

    def test_io_contract_export_import_and_reject_executed(self) -> None:
        exp = _io_contract_export()
        res = import_uri2flow_graph(
            exp,
            allowed_runtime_refs={"urn:uritime:runtime:metadata-only:v1"},
        )
        self.assertEqual(res.source_kind, "uri2flow_io_contract_v1")
        self.assertEqual(res.node_count, 2)
        self.assertEqual(res.edge_count, 1)
        steps = res.to_dict()["tutorial"]["steps"]
        self.assertEqual(steps[0]["uri"], "uritime://atlas/r645/step-1")
        self.assertEqual(steps[1]["depends_on"], ["step-1"])

        bad = copy.deepcopy(exp)
        bad["executed_on_export"] = True
        with self.assertRaisesRegex(ValueError, "executed_on_export"):
            import_uri2flow_graph(bad)

    def test_missing_reference_rejected(self) -> None:
        for field_name in ("input", "action", "output", "runtimeRef"):
            with self.subTest(missing=field_name):
                bad = _products_graph()
                bad["graph"]["nodes"][0]["payload"].pop(field_name)
                with self.assertRaisesRegex(ValueError, "missing_reference"):
                    import_uri2flow_graph(bad)

        bad_uri = _products_graph()
        bad_uri["graph"]["nodes"][0].pop("uri")
        with self.assertRaisesRegex(ValueError, "missing_reference"):
            import_uri2flow_graph(bad_uri)

    def test_type_conflict_edge_urn_mismatch(self) -> None:
        bad = _products_graph()
        bad["graph"]["nodes"][1]["payload"]["input"] = "urn:example:uri2flow:schema:wrong:v1"
        with self.assertRaisesRegex(ValueError, "type_conflict"):
            import_uri2flow_graph(bad)

        # Allowed only when continuity check is explicitly disabled
        res = import_uri2flow_graph(bad, require_edge_urn_continuity=False)
        self.assertEqual(res.node_count, 2)

    def test_unknown_runtime_rejected(self) -> None:
        bad = _products_graph()
        bad["graph"]["nodes"][0]["payload"]["runtimeRef"] = "urn:example:runtime:unknown:v9"
        with self.assertRaisesRegex(ValueError, "unknown_runtime"):
            import_uri2flow_graph(bad, allowed_runtime_refs=_ALLOWED_RUNTIME)

    def test_non_resolve_operation_check(self) -> None:
        bad = _products_graph()
        bad["graph"]["nodes"][0]["operation"] = "read"
        with self.assertRaisesRegex(ValueError, "unsupported operation"):
            import_uri2flow_graph(bad)

        res = import_uri2flow_graph(bad, strict_operation=False)
        self.assertEqual(res.node_count, 2)

    def test_security_and_authority_rejections(self) -> None:
        for mut_name, mut, pattern in [
            ("secret_api_key", lambda p: p["graph"]["nodes"][0]["payload"].update({"runtimeRef": {"id": "rt", "version": "1", "api_key": "nope"}}), "forbidden secret field"),
            ("runtime_mode_exec", lambda p: p["graph"]["nodes"][0]["payload"].update({"runtimeRef": {"id": "rt", "version": "1", "mode": "exec"}}), "forbidden"),
            ("runtime_exec_allowed", lambda p: p["graph"]["nodes"][0]["payload"].update({"runtimeRef": {"id": "rt", "version": "1", "execution_allowed": True}}), "execution_allowed"),
            ("top_execution_allowed", lambda p: p.update({"execution_allowed": True}), "execution_allowed"),
            ("top_acceptance_granted", lambda p: p.update({"acceptance_granted": True}), "acceptance_granted"),
        ]:
            with self.subTest(case=mut_name):
                bad = _products_graph()
                mut(bad)
                with self.assertRaisesRegex(ValueError, pattern):
                    import_uri2flow_graph(bad)

    def test_dag_and_structural_rejections(self) -> None:
        # Cycle total -> label -> total
        cyc = _products_graph()
        cyc["graph"]["edges"].append({"from": "label", "to": "total", "type": "depends_on"})
        cyc["graph"]["nodes"][0]["payload"]["input"] = "urn:example:uri2flow:schema:summary:v1"
        with self.assertRaisesRegex(ValueError, "cycle"):
            import_uri2flow_graph(cyc)

        # Self dependency
        self_dep = _products_graph()
        self_dep["graph"]["nodes"][0]["depends_on"] = ["total"]
        with self.assertRaisesRegex(ValueError, "Self-dependency"):
            import_uri2flow_graph(self_dep)

        # Unknown endpoint
        unk = _products_graph()
        unk["graph"]["nodes"][1]["depends_on"] = ["ghost"]
        with self.assertRaisesRegex(ValueError, "Unknown edge endpoint"):
            import_uri2flow_graph(unk)

        # Duplicate node ID
        dup = _products_graph()
        dup["graph"]["nodes"][1]["id"] = "total"
        with self.assertRaisesRegex(ValueError, "Duplicate node id"):
            import_uri2flow_graph(dup)

        # Empty nodes
        empty = _products_graph()
        empty["graph"]["nodes"] = []
        with self.assertRaisesRegex(ValueError, "non-empty list"):
            import_uri2flow_graph(empty)

        # NaN / Infinity in JSON
        raw_nan = json.dumps(_products_graph()).replace('"version": 1', '"version": NaN', 1)
        with self.assertRaisesRegex(ValueError, "NaN"):
            import_uri2flow_json(raw_nan)

        # Conflicting payload vs top-level node URN
        conflict = _products_graph()
        conflict["graph"]["nodes"][0]["inputs_urn"] = "urn:example:uri2flow:schema:other:v1"
        with self.assertRaisesRegex(ValueError, "conflicting values"):
            import_uri2flow_graph(conflict)
