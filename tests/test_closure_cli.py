"""Tests for the read-only fail-closed `cotutorial.closure_cli` entrypoint (Atlas r6.39 O01 B2-B5)."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from cotutorial import closure_cli
from cotutorial.closure_b5 import (
    PRINTOS_INPUT_SCHEMA,
    URIREFLECT_INPUT_SCHEMA,
    build_b5_scenarios,
    run_deterministic_b5_suite,
)
from cotutorial.multi_dsl_contract import PRODUCT_CONTRACT_SCHEMA

PRODUCTS = {
    "schema": PRODUCT_CONTRACT_SCHEMA,
    "items": [
        {"sku": "FAB-C3", "quantity": 1, "unitPriceGrosze": 5000, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-A1", "quantity": 2, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-B2", "quantity": 3, "unitPriceGrosze": 1200, "unit": "grosze", "currency": "PLN", "active": True},
    ],
}

YAML_PRODUCTS = (
    "schema: cotutorial.multi-dsl.product-list/v1\n"
    "items:\n"
    "  - sku: FAB-C3\n    quantity: 1\n    unitPriceGrosze: 5000\n    unit: grosze\n    currency: PLN\n    active: true\n"
    "  - sku: FAB-A1\n    quantity: 2\n    unitPriceGrosze: 2500\n    unit: grosze\n    currency: PLN\n    active: true\n"
    "  - sku: FAB-B2\n    quantity: 3\n    unitPriceGrosze: 1200\n    unit: grosze\n    currency: PLN\n    active: true\n"
)

POLICY_TEXT = (
    "POLICY cli-policy\n"
    'REQUIRE unit == "grosze"\n'
    'REQUIRE currency == "PLN"\n'
    "FILTER active == true\n"
    "FILTER unitPriceGrosze >= 2500\n"
    "SUM quantity * unitPriceGrosze AS totalGrosze\n"
)

OQL_QUERY = "SELECT sku, quantity, unitPriceGrosze WHERE active == true AND unitPriceGrosze >= 2500 ORDER BY sku ASC"


def _invoke(argv: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = closure_cli.main(argv)
    return rc, json.loads(buf.getvalue())


class ClosureCliTests(unittest.TestCase):
    def test_scenarios_and_run_b5_subcommands(self) -> None:
        suite = run_deterministic_b5_suite()
        rc, manifest = _invoke(["scenarios"])
        self.assertEqual(rc, 0)
        self.assertEqual(manifest["scenarioCount"], 12)
        self.assertEqual(manifest["validCount"], 8)
        self.assertEqual(manifest["negativeCount"], 4)
        self.assertEqual(manifest["suiteDigest"], suite["suiteDigest"])
        self.assertIs(manifest["executionAuthority"], False)
        self.assertIs(manifest["acceptanceGranted"], False)
        self.assertEqual(manifest["productionGate"], "HOLD")

        rc_run, out = _invoke(["run-b5"])
        self.assertEqual(rc_run, 0)
        self.assertEqual(out["matchedCount"], 12)
        self.assertEqual(out["deterministicMatchRate"], 1.0)
        self.assertEqual(out["suiteDigest"], suite["suiteDigest"])

        # Subprocess smoke test via python -m cotutorial.closure_cli
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "cotutorial.closure_cli", "run-b5"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        sub_out = json.loads(proc.stdout)
        self.assertEqual(sub_out["suiteDigest"], suite["suiteDigest"])

    def test_score_subcommand_not_run_scored_incomplete_and_rejections(self) -> None:
        suite = run_deterministic_b5_suite()
        scenarios = build_b5_scenarios()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_path = root / "empty.json"
            empty_path.write_text("[]", encoding="utf-8")
            rc, not_run = _invoke(["score", "--model", "model-a", "--observations", str(empty_path)])
            self.assertEqual(rc, 0)
            self.assertEqual(not_run["modelBenchmarkStatus"], "NOT_RUN")
            self.assertIsNone(not_run["tokensTotal"])
            self.assertIsNone(not_run["costUsd"])

            obs = [
                {
                    "scenarioId": sc["scenarioId"],
                    "intent": sc["expectedIntent"],
                    "outcome": sc["expect"],
                    "outputDigest": row["outputDigest"],
                    "errorCode": row["errorCode"],
                    "retries": 0,
                    "latencyMs": (idx + 1) * 10,
                    "tokens": 100,
                    "costUsd": 0.001,
                }
                for idx, (sc, row) in enumerate(zip(scenarios, suite["results"]))
            ]
            full_path = root / "full.json"
            full_path.write_text(json.dumps(obs), encoding="utf-8")
            rc_full, scored = _invoke([
                "score",
                "--model",
                "model-a",
                "--observations",
                str(full_path),
                "--baseline-digest",
                suite["suiteDigest"],
            ])
            self.assertEqual(rc_full, 0)
            self.assertEqual(scored["modelBenchmarkStatus"], "SCORED")
            self.assertIs(scored["comparableToBaseline"], True)
            self.assertEqual(scored["latencyP50Ms"], 60.0)
            self.assertEqual(scored["latencyP95Ms"], 120.0)
            self.assertEqual(scored["tokensTotal"], 1200)
            self.assertEqual(scored["costUsd"], 0.012)

            partial_path = root / "partial.json"
            partial_path.write_text(json.dumps(obs[:3]), encoding="utf-8")
            rc_part, partial = _invoke(["score", "--model", "model-a", "--observations", str(partial_path)])
            self.assertEqual(rc_part, 1)
            self.assertEqual(partial["modelBenchmarkStatus"], "INCOMPLETE")

            dup_path = root / "dup.json"
            dup_path.write_text('[{"scenarioId": "B5-01", "scenarioId": "B5-02"}]', encoding="utf-8")
            rc_dup, err_dup = _invoke(["score", "--model", "model-a", "--observations", str(dup_path)])
            self.assertEqual(rc_dup, 2)
            self.assertIs(err_dup["ok"], False)
            self.assertEqual(err_dup["code"], "duplicate_key")

            bad_bool = [{**obs[0], "tokens": True}]
            bool_path = root / "bool.json"
            bool_path.write_text(json.dumps(bad_bool), encoding="utf-8")
            rc_bool, err_bool = _invoke(["score", "--model", "model-a", "--observations", str(bool_path)])
            self.assertEqual(rc_bool, 2)
            self.assertIs(err_bool["ok"], False)
            self.assertEqual(err_bool["code"], "boolean_vs_number")

    def test_eval_products_json_yaml_and_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_json = root / "products.json"
            p_yaml = root / "products.yaml"
            p_policy = root / "policy.dsl"
            p_json.write_text(json.dumps(PRODUCTS), encoding="utf-8")
            p_yaml.write_text(YAML_PRODUCTS, encoding="utf-8")
            p_policy.write_text(POLICY_TEXT, encoding="utf-8")

            rc_j, out_j = _invoke(["eval-products", "--format", "json", "--input", str(p_json), "--oql", OQL_QUERY])
            rc_y, out_y = _invoke(["eval-products", "--format", "yaml", "--input", str(p_yaml), "--oql", OQL_QUERY])
            self.assertEqual((rc_j, rc_y), (0, 0))
            self.assertEqual(out_j["outputDigest"], out_y["outputDigest"])
            self.assertEqual(out_j["totalGrosze"], 10000)
            self.assertIs(out_j["executionAuthority"], False)

            rc_p, out_p = _invoke(["eval-products", "--format", "json", "--input", str(p_json), "--policy", str(p_policy)])
            self.assertEqual(rc_p, 0)
            self.assertEqual(out_p["outputDigest"], out_j["outputDigest"])

            rc_f, out_f = _invoke([
                "eval-products",
                "--format",
                "yaml",
                "--input",
                str(p_yaml),
                "--fabless-min-grosze",
                "2500",
            ])
            self.assertEqual(rc_f, 0)
            self.assertEqual(out_f["consumer"], "fabless")
            self.assertEqual(out_f["totalGrosze"], 10000)
            self.assertEqual(out_f["productionGate"], "HOLD")

            # Ambiguous YAML leading-zero integer rejected
            bad_yaml = root / "bad.yaml"
            bad_yaml.write_text(YAML_PRODUCTS.replace("5000", "010000"), encoding="utf-8")
            rc_by, err_by = _invoke(["eval-products", "--format", "yaml", "--input", str(bad_yaml), "--oql", OQL_QUERY])
            self.assertEqual(rc_by, 2)
            self.assertIs(err_by["ok"], False)
            self.assertEqual(err_by["code"], "integer_required")

            # Fractional JSON rejected cleanly
            bad_frac = root / "frac.json"
            bad_frac.write_text(json.dumps(PRODUCTS).replace("5000", "5000.25"), encoding="utf-8")
            rc_bf, err_bf = _invoke(["eval-products", "--format", "json", "--input", str(bad_frac), "--oql", OQL_QUERY])
            self.assertEqual(rc_bf, 2)
            self.assertEqual(err_bf["code"], "integer_required")

            # Forbidden OQL mutation rejected
            rc_del, err_del = _invoke([
                "eval-products",
                "--format",
                "json",
                "--input",
                str(p_json),
                "--oql",
                "DELETE FROM products WHERE active == true",
            ])
            self.assertEqual(rc_del, 2)
            self.assertEqual(err_del["code"], "unsupported_oql_semantics")

    def test_eval_consumer_printos_urireflect_and_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            idle = {
                "schema": PRINTOS_INPUT_SCHEMA,
                "deviceId": "printos-cli-01",
                "model": "SyntheticX",
                "state": "idle",
                "bedTempC": 22,
                "nozzleTempC": 21,
                "queueLength": 0,
                "unit": "degC",
            }
            p_idle = root / "printos_idle.json"
            p_idle.write_text(json.dumps(idle), encoding="utf-8")
            rc, out = _invoke(["eval-consumer", "--consumer", "printos", "--input", str(p_idle)])
            self.assertEqual(rc, 0)
            self.assertEqual(out["stateStatus"], "KNOWN")
            self.assertIs(out["readyForSyntheticJob"], True)

            p_unk = root / "printos_unk.json"
            p_unk.write_text(json.dumps({**idle, "state": "mystery_state"}), encoding="utf-8")
            rc_u, out_u = _invoke(["eval-consumer", "--consumer", "printos", "--input", str(p_unk)])
            self.assertEqual(rc_u, 0)
            self.assertEqual(out_u["stateStatus"], "UNKNOWN")
            self.assertIs(out_u["readyForSyntheticJob"], False)

            reflect = {
                "schema": URIREFLECT_INPUT_SCHEMA,
                "repository": "cotutorial/cotutorial",
                "sourceRevision": "c" * 40,
                "passed": 10,
                "failed": 0,
                "skipped": 0,
                "unknown": 0,
                "total": 10,
            }
            p_ref = root / "reflect.json"
            p_ref.write_text(json.dumps(reflect), encoding="utf-8")
            rc_r, out_r = _invoke(["eval-consumer", "--consumer", "urireflect", "--input", str(p_ref)])
            self.assertEqual(rc_r, 0)
            self.assertEqual(out_r["verdict"], "MATCH")
            self.assertIs(out_r["acceptanceGranted"], False)
            self.assertIs(out_r["completionClaimed"], False)

            p_bool = root / "printos_bool.json"
            p_bool.write_text(json.dumps({**idle, "queueLength": True}), encoding="utf-8")
            rc_b, err_b = _invoke(["eval-consumer", "--consumer", "printos", "--input", str(p_bool)])
            self.assertEqual(rc_b, 2)
            self.assertEqual(err_b["code"], "boolean_vs_number")

            p_mis = root / "reflect_mis.json"
            p_mis.write_text(json.dumps({**reflect, "passed": 9}), encoding="utf-8")
            rc_m, err_m = _invoke(["eval-consumer", "--consumer", "urireflect", "--input", str(p_mis)])
            self.assertEqual(rc_m, 2)
            self.assertEqual(err_m["code"], "count_mismatch")

            p_nan = root / "nan.json"
            p_nan.write_text('{"schema": "x", "bad": NaN}', encoding="utf-8")
            rc_n, err_n = _invoke(["eval-consumer", "--consumer", "printos", "--input", str(p_nan)])
            self.assertEqual(rc_n, 2)
            self.assertEqual(err_n["code"], "invalid_json")

            rc_missing, err_missing = _invoke(["eval-consumer", "--consumer", "printos", "--input", str(root / "nope.json")])
            self.assertEqual(rc_missing, 2)
            self.assertEqual(err_missing["code"], "invalid_input")
