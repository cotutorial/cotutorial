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

function fail(code) {
  console.log(JSON.stringify({ error: code }));
  process.exit(2);
}

function parseStrictJson(src) {
  let i = 0;
  const ws = () => { while (i < src.length && ' \t\r\n'.includes(src[i])) i++; };
  function readStr() {
    const start = i++;
    while (i < src.length) {
      if (src[i] === '\\') { i += 2; continue; }
      if (src[i] === '"') return JSON.parse(src.slice(start, ++i));
      i++;
    }
    fail('invalid_json');
  }
  function readVal() {
    ws();
    const ch = src[i];
    if (ch === '{') {
      i++; ws();
      const obj = {};
      if (src[i] === '}') { i++; return obj; }
      for (;;) {
        ws();
        if (src[i] !== '"') fail('invalid_json');
        const k = readStr();
        if (Object.prototype.hasOwnProperty.call(obj, k)) fail('duplicate_key');
        ws();
        if (src[i++] !== ':') fail('invalid_json');
        obj[k] = readVal();
        ws();
        if (src[i] === '}') { i++; return obj; }
        if (src[i++] !== ',') fail('invalid_json');
      }
    }
    if (ch === '[') {
      i++; ws();
      const arr = [];
      if (src[i] === ']') { i++; return arr; }
      for (;;) {
        arr.push(readVal());
        ws();
        if (src[i] === ']') { i++; return arr; }
        if (src[i++] !== ',') fail('invalid_json');
      }
    }
    if (ch === '"') return readStr();
    if (src.startsWith('true', i)) { i += 4; return true; }
    if (src.startsWith('false', i)) { i += 5; return false; }
    if (src.startsWith('null', i)) { i += 4; return null; }
    const numMatch = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/.exec(src.slice(i));
    if (!numMatch) fail('invalid_json');
    const tok = numMatch[0];
    i += tok.length;
    if (/^-?(?:0|[1-9][0-9]*)$/.test(tok)) return BigInt(tok);
    return Number(tok);
  }
  const out = readVal();
  ws();
  if (i !== src.length) fail('invalid_json');
  return out;
}

function canonical(value) {
  if (typeof value === 'bigint') return value.toString();
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value !== null && typeof value === 'object') {
    const keys = Object.keys(value).sort();
    return '{' + keys.map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}';
  }
  return JSON.stringify(value);
}

const input = parseStrictJson(process.argv[1]);
if (!input || typeof input !== 'object' || Array.isArray(input)) fail('object_required');
if (input.schema !== 'cotutorial.multi-dsl.product-list/v1') fail('version_conflict');
for (const k of Object.keys(input)) {
  if (k !== 'schema' && k !== 'items') fail('unknown_field');
}
if (!Array.isArray(input.items) || input.items.length === 0) fail('missing_items');

const REQUIRED = ['sku', 'quantity', 'unitPriceGrosze', 'unit', 'currency'];
const ALLOWED = new Set([...REQUIRED, 'active']);
const SKU_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const seenSkus = new Set();
const normalized = [];

for (const item of input.items) {
  if (!item || typeof item !== 'object' || Array.isArray(item)) fail('object_required');
  for (const k of Object.keys(item)) {
    if (!ALLOWED.has(k)) fail('unknown_field');
  }
  for (const req of REQUIRED) {
    if (!Object.prototype.hasOwnProperty.call(item, req)) fail('missing_required_field');
    if (item[req] === null) fail('null_not_allowed');
  }
  if (typeof item.sku !== 'string' || !SKU_RE.test(item.sku)) fail('invalid_sku');
  if (seenSkus.has(item.sku)) fail('duplicate_sku');
  seenSkus.add(item.sku);
  if (typeof item.quantity === 'boolean') fail('boolean_vs_number');
  if (typeof item.quantity !== 'bigint') fail('integer_required');
  if (item.quantity <= 0n) fail('invalid_integer_range');
  if (typeof item.unitPriceGrosze === 'boolean') fail('boolean_vs_number');
  if (typeof item.unitPriceGrosze !== 'bigint') fail('integer_required');
  if (item.unitPriceGrosze < 0n) fail('invalid_integer_range');
  if (item.unit !== 'grosze') fail('unit_mismatch');
  if (item.currency !== 'PLN') fail('currency_mismatch');
  let active = true;
  if (Object.prototype.hasOwnProperty.call(item, 'active')) {
    if (item.active === null) fail('null_not_allowed');
    if (typeof item.active !== 'boolean') fail('boolean_required');
    active = item.active;
  }
  normalized.push({
    sku: item.sku,
    quantity: item.quantity,
    unitPriceGrosze: item.unitPriceGrosze,
    unit: 'grosze',
    currency: 'PLN',
    active,
  });
}

const matched = normalized
  .filter(item => item.active === true && item.unitPriceGrosze >= 2500n)
  .sort((a, b) => (a.sku < b.sku ? -1 : a.sku > b.sku ? 1 : 0));
const core = {
  schema: 'cotutorial.multi-dsl.product-totals/v1',
  unit: 'grosze',
  currency: 'PLN',
  itemCount: BigInt(matched.length),
  totalQuantity: matched.reduce((s, r) => s + r.quantity, 0n),
  totalGrosze: matched.reduce((s, r) => s + r.quantity * r.unitPriceGrosze, 0n),
  matchedSkus: matched.map(r => r.sku),
  items: matched,
  executionAuthority: false,
};
const digest = 'sha256:' + crypto.createHash('sha256').update(canonical(core), 'utf8').digest('hex');
console.log(canonical({ ...core, outputDigest: digest }));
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
        self.assertEqual(json.loads(proc_bool.stdout)["error"], "boolean_vs_number")

        bad_null = deepcopy(PRODUCTS_FIXTURE)
        bad_null["items"][0]["quantity"] = None
        proc_null = subprocess.run([node, "-e", NODE_EVALUATOR, json.dumps(bad_null)], capture_output=True, text=True, check=False)
        self.assertEqual(proc_null.returncode, 2)
        self.assertEqual(json.loads(proc_null.stdout)["error"], "null_not_allowed")

    def test_differential_b2_five_arm_parity_all_witness_cases(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node, "node runtime is required for B2 differential parity")
        cases = [
            ("unsafe_one_cent", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "Z", "quantity": 3, "unitPriceGrosze": 3002399751580331, "unit": "grosze", "currency": "PLN", "active": True}]}, 9007199254740993),
            ("unsafe_accumulation", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "Y", "quantity": 1, "unitPriceGrosze": 9007199254738493, "unit": "grosze", "currency": "PLN", "active": True}, {"sku": "Z", "quantity": 1, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True}]}, 9007199254740993),
            ("quantity_outside_js_exact", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "Q", "quantity": 9007199254740993, "unitPriceGrosze": 2501, "unit": "grosze", "currency": "PLN", "active": True}]}, 9007199254740993 * 2501),
            ("multiply_outside_js_exact", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "M", "quantity": 3002399751580331, "unitPriceGrosze": 3001, "unit": "grosze", "currency": "PLN", "active": True}]}, 3002399751580331 * 3001),
            ("no_active", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "A", "quantity": 1, "unitPriceGrosze": 2700, "unit": "grosze", "currency": "PLN"}]}, 2700),
            ("case_order", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "a", "quantity": 1, "unitPriceGrosze": 5000, "unit": "grosze", "currency": "PLN", "active": True}, {"sku": "B", "quantity": 1, "unitPriceGrosze": 2700, "unit": "grosze", "currency": "PLN", "active": True}]}, 7700),
            ("null_active", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "X", "quantity": 1, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": None}]}, None),
            ("duplicate_id", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "X", "quantity": 1, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True}, {"sku": "X", "quantity": 1, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True}]}, None),
            ("extra_field", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "A", "quantity": 1, "unitPriceGrosze": 2700, "unit": "grosze", "currency": "PLN", "active": True, "typo": False}]}, None),
            ("fractional", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "A", "quantity": 1, "unitPriceGrosze": 2700.25, "unit": "grosze", "currency": "PLN", "active": True}]}, None),
            ("empty", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": []}, None),
            ("utf_sku", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "\u0106", "quantity": 1, "unitPriceGrosze": 2600, "unit": "grosze", "currency": "PLN", "active": True}]}, None),
            ("root_extra", {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "A", "quantity": 1, "unitPriceGrosze": 2700, "unit": "grosze", "currency": "PLN", "active": True}], "executionAuthority": True}, None),
        ]

        def to_yaml(doc: dict) -> str:
            lines = ["items:"]
            for row in doc["items"]:
                keys = sorted(row.keys())
                for idx, k in enumerate(keys):
                    val = row[k]
                    rendered = "true" if val is True else ("false" if val is False else ("null" if val is None else (json.dumps(val) if isinstance(val, str) else str(val))))
                    prefix = "- " if idx == 0 else "  "
                    lines.append(f"{prefix}{k}: {rendered}")
            if not doc["items"]:
                lines = ["items: []"]
            for k in sorted(doc.keys()):
                if k != "items":
                    val = doc[k]
                    rendered = "true" if val is True else ("false" if val is False else str(val))
                    lines.append(f"{k}: {rendered}")
            return "\n".join(lines) + "\n"

        for name, data, expected_total in cases:
            with self.subTest(case=name):
                raw_json = json.dumps(data, separators=(",", ":"))
                yaml_text = to_yaml(data)
                proc = subprocess.run([node, "-e", NODE_EVALUATOR, raw_json], capture_output=True, text=True, check=False)
                if expected_total is None:
                    for fn in (
                        lambda r=raw_json: evaluate_oql(load_products_json(r), OQL_QUERY),
                        lambda y=yaml_text: evaluate_oql(load_products_yaml(y), OQL_QUERY),
                        lambda d=data: evaluate_oql(d, OQL_QUERY),
                        lambda d=data: evaluate_policy_dsl(d, POLICY_DSL),
                    ):
                        with self.assertRaises(ContractError):
                            fn()
                    self.assertEqual(proc.returncode, 2, f"{name}: node unexpectedly accepted")
                else:
                    outs = [
                        evaluate_oql(load_products_json(raw_json), OQL_QUERY),
                        evaluate_oql(load_products_yaml(yaml_text), OQL_QUERY),
                        evaluate_oql(data, OQL_QUERY),
                        evaluate_policy_dsl(data, POLICY_DSL),
                    ]
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    outs.append(json.loads(proc.stdout))
                    self.assertEqual({o["totalGrosze"] for o in outs}, {expected_total})
                    self.assertEqual(len({o["outputDigest"] for o in outs}), 1)
                    self.assertTrue(all(o["executionAuthority"] is False for o in outs))
                    if name == "case_order":
                        self.assertEqual(outs[0]["matchedSkus"], ["B", "a"])

    def test_yaml_canonical_integer_grammar_and_auxiliary_probes(self) -> None:
        lexemes = {
            "standard": ("2700", True),
            "plain_leading_zero": ("010000", False),
            "explicit_plus": ("+2700", False),
            "with_separator": ("2_700", False),
            "inline_comment": ("2700 # cena", False),
            "quoted_integer": ('"2700"', False),
            "zero": ("0", True),
            "boolean": ("true", False),
            "embedded_hex": ("0xA8C", False),
            "min_price": ("2500", True),
            "max_js": ("9007199254740991", True),
            "fraction": ("2700.5", False),
            "null": ("null", False),
            "negative": ("-1", False),
            "single": ("2701", True),
        }
        for name, (lex, should_pass) in lexemes.items():
            with self.subTest(lexeme=name):
                text = (
                    f"schema: {PRODUCT_CONTRACT_SCHEMA}\nitems:\n"
                    f"  - sku: ABC\n    quantity: 1\n    unitPriceGrosze: {lex}\n"
                    f"    unit: grosze\n    currency: PLN\n    active: true\n"
                )
                if should_pass:
                    self.assertEqual(load_products_yaml(text)["items"][0]["unitPriceGrosze"], int(lex))
                else:
                    with self.assertRaises(ContractError):
                        load_products_yaml(text)

        base = {"schema": PRODUCT_CONTRACT_SCHEMA, "items": [{"sku": "A", "quantity": 1, "unitPriceGrosze": 2700, "unit": "grosze", "currency": "PLN", "active": True}]}
        raw_base = json.dumps(base)
        with self.assertRaises(ContractError) as ctx:
            load_products_json(raw_base.replace('"quantity": 1', '"quantity": 2, "quantity": 1'))
        self.assertEqual(ctx.exception.code, "duplicate_key")
        with self.assertRaises(ContractError) as ctx:
            load_products_yaml("items:\n- quantity: 2\n  quantity: 1\n  sku: A\n  unitPriceGrosze: 2700\n  unit: grosze\n  currency: PLN\nschema: " + PRODUCT_CONTRACT_SCHEMA + "\n")
        self.assertEqual(ctx.exception.code, "duplicate_key")
        with self.assertRaises(ContractError) as ctx:
            load_products_yaml(f"schema: {PRODUCT_CONTRACT_SCHEMA}\n3: bad\n")
        self.assertEqual(ctx.exception.code, "invalid_yaml")
        with self.assertRaises(ContractError) as ctx:
            from cotutorial.multi_dsl_contract import evaluate_products
            evaluate_products(base, order="SIDEWAYS")
        self.assertEqual(ctx.exception.code, "unsupported_order")
        with self.assertRaises(ContractError) as ctx:
            from cotutorial.multi_dsl_contract import evaluate_products
            evaluate_products(base, predicates=[{"field": "fiction", "op": "==", "value": 1}])
        self.assertEqual(ctx.exception.code, "unsupported_filter")
        with self.assertRaises(ContractError) as ctx:
            evaluate_oql({**base, "executionAuthority": True}, OQL_QUERY)
        self.assertEqual(ctx.exception.code, "unknown_field")
        with self.assertRaises(ContractError) as ctx:
            evaluate_oql({**base, "inputDigest": "sha256:" + "1" * 64}, OQL_QUERY)
        self.assertEqual(ctx.exception.code, "digest_mismatch")
        with self.assertRaises(ContractError) as ctx:
            evaluate_policy_dsl(base, POLICY_DSL + "\nSUM quantity * unitPriceGrosze AS totalGrosze")
        self.assertEqual(ctx.exception.code, "unsupported_policy_dsl_semantics")
        with self.assertRaises(ContractError) as ctx:
            evaluate_oql(base, 'SELECT sku, quantity, unitPriceGrosze WHERE sku == "A" parallel "A"')
        self.assertEqual(ctx.exception.code, "invalid_literal")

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
