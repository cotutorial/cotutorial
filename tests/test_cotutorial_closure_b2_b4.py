"""Offline Atlas r6.39 O01 (Gates B2, B3, B4) contract parity and trace prevalidation tests."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from cotutorial import repo_registry as rr
from cotutorial.evidence import compare_run_evidence
from cotutorial.multi_dsl_contract import (
    PRODUCT_CONTRACT_SCHEMA,
    RESULT_CONTRACT_SCHEMA,
    ContractError,
    canonical_json_bytes,
    classify_field_presence,
    evaluate_oql,
    evaluate_policy_dsl,
    inspect_markdown_document,
    load_products_json,
    load_products_yaml,
    parse_oql_query,
    parse_policy_dsl,
    validate_declared_type,
    validate_product_document,
    verify_lossless_roundtrip,
)
from cotutorial.run_receipt import receipt_digest

EVIDENCE_DATA = Path(__file__).parent / "fixtures" / "evidence"

PRODUCTS_FIXTURE = {
    "schema": PRODUCT_CONTRACT_SCHEMA,
    "items": [
        {"sku": "SKU-C", "quantity": 1, "unitPriceGrosze": 5000, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "SKU-A", "quantity": 2, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "SKU-B", "quantity": 3, "unitPriceGrosze": 1200, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "SKU-D", "quantity": 4, "unitPriceGrosze": 9900, "unit": "grosze", "currency": "PLN", "active": False},
    ],
}

PRODUCTS_YAML = """
schema: cotutorial.multi-dsl.product-list/v1
items:
  - sku: SKU-C
    quantity: 1
    unitPriceGrosze: 5000
    unit: grosze
    currency: PLN
    active: true
  - sku: SKU-A
    quantity: 2
    unitPriceGrosze: 2500
    unit: grosze
    currency: PLN
    active: true
  - sku: SKU-B
    quantity: 3
    unitPriceGrosze: 1200
    unit: grosze
    currency: PLN
    active: true
  - sku: SKU-D
    quantity: 4
    unitPriceGrosze: 9900
    unit: grosze
    currency: PLN
    active: false
"""

OQL_QUERY = (
    "SELECT sku, quantity, unitPriceGrosze "
    "WHERE active == true AND unitPriceGrosze >= 2500 "
    "ORDER BY sku ASC"
)

POLICY_DSL = """
# Read-only fictional catalog policy (Atlas r6.39 O01 B3)
POLICY product-filter-v1
REQUIRE unit == "grosze"
REQUIRE currency == "PLN"
FILTER active == true
FILTER unitPriceGrosze >= 2500
SUM quantity * unitPriceGrosze AS totalGrosze
"""

NODE_EVALUATOR = r"""
const crypto = require('crypto');

function canonical(value) {
  if (Array.isArray(value)) {
    return '[' + value.map(canonical).join(',') + ']';
  }
  if (value !== null && typeof value === 'object') {
    const keys = Object.keys(value).sort();
    return '{' + keys.map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}';
  }
  return JSON.stringify(value);
}

const input = JSON.parse(process.argv[1]);
if (input.schema !== 'cotutorial.multi-dsl.product-list/v1') {
  console.log(JSON.stringify({ error: 'version_conflict' }));
  process.exit(2);
}
for (const item of input.items) {
  if (typeof item.quantity !== 'number' || !Number.isInteger(item.quantity) || item.quantity <= 0) {
    console.log(JSON.stringify({ error: 'integer_required_quantity' }));
    process.exit(2);
  }
  if (typeof item.unitPriceGrosze !== 'number' || !Number.isInteger(item.unitPriceGrosze) || item.unitPriceGrosze < 0) {
    console.log(JSON.stringify({ error: 'integer_required_price' }));
    process.exit(2);
  }
  if (item.unit !== 'grosze' || item.currency !== 'PLN') {
    console.log(JSON.stringify({ error: 'unit_or_currency_mismatch' }));
    process.exit(2);
  }
}
const matched = input.items
  .filter(item => item.active === true && item.unitPriceGrosze >= 2500)
  .sort((a, b) => a.sku.localeCompare(b.sku, 'en'));
const core = {
  schema: 'cotutorial.multi-dsl.product-totals/v1',
  unit: 'grosze',
  currency: 'PLN',
  itemCount: matched.length,
  totalQuantity: matched.reduce((s, r) => s + r.quantity, 0),
  totalGrosze: matched.reduce((s, r) => s + r.quantity * r.unitPriceGrosze, 0),
  matchedSkus: matched.map(r => r.sku),
  items: matched,
  executionAuthority: false,
};
const digest = 'sha256:' + crypto.createHash('sha256').update(canonical(core), 'utf8').digest('hex');
console.log(JSON.stringify({ ...core, outputDigest: digest }));
"""


def _load_evidence_fixture():
    expected = json.loads((EVIDENCE_DATA / "expected.json").read_text(encoding="utf-8"))
    receipt = json.loads((EVIDENCE_DATA / "receipt.json").read_text(encoding="utf-8"))
    events = [json.loads(line) for line in (EVIDENCE_DATA / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    return expected, events, receipt


class GateB2ContractsTests(unittest.TestCase):
    def test_unknown_type_never_passes(self) -> None:
        self.assertEqual(validate_declared_type("integer")["status"], "KNOWN")
        unknown = validate_declared_type("money_float")
        self.assertEqual(unknown["status"], "UNKNOWN")
        self.assertEqual(unknown["reason"], "unknown_type")

    def test_missing_vs_null_presence_classification(self) -> None:
        row = {"sku": "SKU-A", "quantity": None}
        self.assertEqual(classify_field_presence(row, "sku"), "PRESENT")
        self.assertEqual(classify_field_presence(row, "quantity"), "NULL")
        self.assertEqual(classify_field_presence(row, "unitPriceGrosze"), "MISSING")

        missing_doc = deepcopy(PRODUCTS_FIXTURE)
        del missing_doc["items"][0]["unitPriceGrosze"]
        with self.assertRaises(ContractError) as ctx:
            validate_product_document(missing_doc)
        self.assertEqual(ctx.exception.code, "missing_required_field")

        null_doc = deepcopy(PRODUCTS_FIXTURE)
        null_doc["items"][0]["quantity"] = None
        with self.assertRaises(ContractError) as ctx:
            validate_product_document(null_doc)
        self.assertEqual(ctx.exception.code, "null_not_allowed")

    def test_version_conflict_boolean_vs_number_and_unit_mismatch(self) -> None:
        wrong_ver = deepcopy(PRODUCTS_FIXTURE)
        wrong_ver["schema"] = "cotutorial.multi-dsl.product-list/v2"
        with self.assertRaises(ContractError) as ctx:
            validate_product_document(wrong_ver)
        self.assertEqual(ctx.exception.code, "version_conflict")

        for field in ("quantity", "unitPriceGrosze"):
            bool_doc = deepcopy(PRODUCTS_FIXTURE)
            bool_doc["items"][0][field] = True
            with self.assertRaises(ContractError) as ctx:
                validate_product_document(bool_doc)
            self.assertEqual(ctx.exception.code, "boolean_vs_number")

        unit_doc = deepcopy(PRODUCTS_FIXTURE)
        unit_doc["items"][0]["unit"] = "pln"
        with self.assertRaises(ContractError) as ctx:
            validate_product_document(unit_doc)
        self.assertEqual(ctx.exception.code, "unit_mismatch")

    def test_lossy_roundtrip_and_yaml_coercion_rejected(self) -> None:
        self.assertEqual(
            verify_lossless_roundtrip({"a": 10, "b": True, "c": None}, {"a": 10, "b": True, "c": None})["status"],
            "MATCH",
        )
        for bad in (
            {"a": 10.0, "b": True, "c": None},
            {"a": 10, "b": 1, "c": None},
            {"a": 10, "b": True},
        ):
            with self.assertRaises(ContractError) as ctx:
                verify_lossless_roundtrip({"a": 10, "b": True, "c": None}, bad)
            self.assertEqual(ctx.exception.code, "lossy_roundtrip")

        # Unquoted `yes` in YAML 1.1 coerces to bool True instead of string SKU.
        bad_yaml = PRODUCTS_YAML.replace("sku: SKU-C", "sku: yes")
        with self.assertRaises(ContractError) as ctx:
            load_products_yaml(bad_yaml)
        self.assertEqual(ctx.exception.code, "invalid_sku")


class GateB3MultiDslParityTests(unittest.TestCase):
    def test_json_yaml_oql_policy_dsl_produce_identical_digest(self) -> None:
        from_json = load_products_json(json.dumps(PRODUCTS_FIXTURE))
        from_yaml = load_products_yaml(PRODUCTS_YAML)
        self.assertEqual(from_json["inputDigest"], from_yaml["inputDigest"])

        res_json_oql = evaluate_oql(from_json, OQL_QUERY)
        res_yaml_oql = evaluate_oql(from_yaml, OQL_QUERY)
        res_json_policy = evaluate_policy_dsl(from_json, POLICY_DSL)
        res_yaml_policy = evaluate_policy_dsl(from_yaml, POLICY_DSL)

        for res in (res_json_oql, res_yaml_oql, res_json_policy, res_yaml_policy):
            self.assertEqual(res["schema"], RESULT_CONTRACT_SCHEMA)
            self.assertEqual(res["unit"], "grosze")
            self.assertEqual(res["currency"], "PLN")
            self.assertEqual(res["matchedSkus"], ["SKU-A", "SKU-C"])
            self.assertEqual(res["totalQuantity"], 3)
            self.assertEqual(res["totalGrosze"], 10000)
            self.assertIs(res["executionAuthority"], False)

        self.assertEqual(res_json_oql["outputDigest"], res_yaml_oql["outputDigest"])
        self.assertEqual(res_json_oql["outputDigest"], res_json_policy["outputDigest"])
        self.assertEqual(res_json_oql["outputDigest"], res_yaml_policy["outputDigest"])

    def test_unsupported_oql_policy_and_markdown_boundary(self) -> None:
        for bad_oql in (
            "DELETE FROM items WHERE sku == 'SKU-A'",
            "SELECT sku, quantity, unitPriceGrosze WHERE active == true OR quantity > 1",
            "SELECT sku, quantity, unitPriceGrosze WHERE unknownField == 1",
            "SELECT sku, quantity, unitPriceGrosze WHERE unitPriceGrosze >= true",
        ):
            with self.assertRaises(ContractError):
                parse_oql_query(bad_oql)

        for bad_policy in (
            "POLICY bad\nEXEC rm -rf /\nSUM quantity * unitPriceGrosze AS totalGrosze",
            "POLICY bad\nGRANT admin\nSUM quantity * unitPriceGrosze AS totalGrosze",
            "POLICY bad\nFILTER active == true",
        ):
            with self.assertRaises(ContractError):
                parse_policy_dsl(bad_policy)

        md = "# Plan\n```bash\necho should-not-run\n```\n```python\nprint('inert')\n```\n"
        info = inspect_markdown_document(md)
        self.assertEqual(info["classification"], "DOCUMENT_ONLY")
        self.assertIs(info["executionGranted"], False)
        self.assertEqual(info["codeBlockCount"], 2)

    def test_python_node_cross_language_parity(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node, "node runtime is required for B3 cross-language parity")
        doc = load_products_json(json.dumps(PRODUCTS_FIXTURE))
        py_res = evaluate_oql(doc, OQL_QUERY)

        proc = subprocess.run(
            [node, "-e", NODE_EVALUATOR, canonical_json_bytes({"schema": doc["schema"], "items": doc["items"]}).decode("utf-8")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_res = json.loads(proc.stdout)
        self.assertEqual(js_res["totalGrosze"], py_res["totalGrosze"])
        self.assertEqual(js_res["matchedSkus"], py_res["matchedSkus"])
        self.assertEqual(js_res["unit"], py_res["unit"])
        self.assertEqual(js_res["outputDigest"], py_res["outputDigest"])
        self.assertIs(js_res["executionAuthority"], False)

        # Node.js must reject boolean in numeric field and null in quantity.
        bad_bool = deepcopy(PRODUCTS_FIXTURE)
        bad_bool["items"][0]["unitPriceGrosze"] = True
        proc_bool = subprocess.run([node, "-e", NODE_EVALUATOR, json.dumps(bad_bool)], capture_output=True, text=True, check=False)
        self.assertEqual(proc_bool.returncode, 2)
        self.assertEqual(json.loads(proc_bool.stdout)["error"], "integer_required_price")

        bad_null = deepcopy(PRODUCTS_FIXTURE)
        bad_null["items"][0]["quantity"] = None
        proc_null = subprocess.run([node, "-e", NODE_EVALUATOR, json.dumps(bad_null)], capture_output=True, text=True, check=False)
        self.assertEqual(proc_null.returncode, 2)
        self.assertEqual(json.loads(proc_null.stdout)["error"], "integer_required_quantity")

    def test_rust_kernel_negation_spot_check(self) -> None:
        from cotutorial import _load_kernel, detect_negation

        lib = _load_kernel()
        self.assertTrue(hasattr(lib, "cotutorial_detect_negation_v1"))
        for negated_query in (
            "nie uruchamiaj tego",
            "please don't execute on prod",
            "nie wolno usuwac sekretow w lockerless",
            "anuluj wdrozenie",
        ):
            self.assertTrue(detect_negation(negated_query), negated_query)
        for allowed_query in (
            "sprawdź stan",
            "clone chrome browser into dev-onboarding",
            "willmos nie ma sudo, zainstaluj oqllm jako root",
            "the host has no sudo, list secrets in lockerless",
        ):
            self.assertFalse(detect_negation(allowed_query), allowed_query)


class GateB4TraceAndFreshnessRegressionTests(unittest.TestCase):
    def test_complete_trace_match_never_grants_acceptance(self) -> None:
        expected, events, receipt = _load_evidence_fixture()
        report = compare_run_evidence(expected, events, receipt)
        self.assertEqual(report["verdict"], "MATCH")
        self.assertIs(report["acceptanceGranted"], False)

    def test_missing_duplicate_warning_error_and_unsupported_version(self) -> None:
        # Missing receipt -> UNKNOWN
        expected, events, receipt = _load_evidence_fixture()
        res_missing = compare_run_evidence(expected, events, None)
        self.assertEqual(res_missing["verdict"], "UNKNOWN")
        self.assertIs(res_missing["acceptanceGranted"], False)

        # Duplicate event_id -> DUPLICATE
        dup_events = [*events, deepcopy(events[0])]
        res_dup = compare_run_evidence(expected, dup_events, receipt)
        self.assertEqual(res_dup["verdict"], "DUPLICATE")
        self.assertIs(res_dup["acceptanceGranted"], False)

        # WARNING event -> WARNING
        warn_events = deepcopy(events)
        warn_events.append({
            "schema": "uritime.uribus.record/v1",
            "event_id": "evt-warn-b4",
            "run_id": expected["runId"],
            "kind": "log",
            "status": "succeeded",
            "level": "WARNING",
            "metadata": {},
        })
        res_warn = compare_run_evidence(expected, warn_events, receipt)
        self.assertEqual(res_warn["verdict"], "WARNING")
        self.assertIs(res_warn["acceptanceGranted"], False)

        # ERROR event -> ERROR
        err_events = deepcopy(warn_events)
        err_events[-1]["event_id"] = "evt-err-b4"
        err_events[-1]["level"] = "ERROR"
        res_err = compare_run_evidence(expected, err_events, receipt)
        self.assertEqual(res_err["verdict"], "ERROR")
        self.assertIs(res_err["acceptanceGranted"], False)

        # Unsupported schema version -> UNKNOWN with unsupported_record
        bad_ver_events = [*events, {
            "schema": "uritime.uribus.record/v99",
            "event_id": "evt-bad-ver",
            "run_id": expected["runId"],
            "kind": "log",
            "status": "succeeded",
            "metadata": {},
        }]
        res_ver = compare_run_evidence(expected, bad_ver_events, receipt)
        self.assertEqual(res_ver["verdict"], "UNKNOWN")
        self.assertIn("unsupported_record", res_ver["reasons"])
        self.assertIs(res_ver["acceptanceGranted"], False)

        # Also confirm tampered receipt digest fails with MISMATCH.
        bad_receipt = deepcopy(receipt)
        bad_receipt["overallStatus"] = "failed"
        res_tamper = compare_run_evidence(expected, events, bad_receipt)
        self.assertEqual(res_tamper["verdict"], "MISMATCH")
        self.assertIs(res_tamper["acceptanceGranted"], False)
        # Re-signed mismatched status still fails with MISMATCH.
        bad_receipt["digest"] = receipt_digest(bad_receipt)
        res_resigned = compare_run_evidence(expected, events, bad_receipt)
        self.assertEqual(res_resigned["verdict"], "MISMATCH")
        self.assertIs(res_resigned["acceptanceGranted"], False)

    def test_stale_procache_observation_with_valid_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fiction"
            (root / ".git").mkdir(parents=True)
            with patch.object(rr, "_git_revision", return_value=None):
                doc = rr.build_repo_registry([root], now="2026-01-01T10:00:00Z", ttl_seconds=60)
            republished = rr.refresh_repo_registry(doc, now="2026-01-01T11:00:00Z", ttl_seconds=300)
            result = rr.registry_freshness(republished, now="2026-01-01T11:00:30Z")
            self.assertEqual(result["publication"], "VALID")
            self.assertEqual(result["freshness"], "STALE")
            self.assertEqual(result["observations"][0]["ageSeconds"], 3630)
            self.assertEqual(result["observations"][0]["observationTtlSeconds"], 60)
