"""Atlas r6.39 O01 Gate B5 consumer examples, benchmark scorer, YAML fallback, and uribus Decimal tests."""
from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from cotutorial import evidence
from cotutorial.closure_b5 import (
    PRINTOS_INPUT_SCHEMA,
    URIREFLECT_INPUT_SCHEMA,
    build_b5_scenarios,
    evaluate_fabless_quote,
    evaluate_printos_status,
    evaluate_urireflect_readback,
    run_deterministic_b5_suite,
    score_model_benchmark,
)
from cotutorial.multi_dsl_contract import (
    PRODUCT_CONTRACT_SCHEMA,
    ContractError,
    _parse_products_yaml_subset,
    load_products_yaml,
)

PRODUCTS = {
    "schema": PRODUCT_CONTRACT_SCHEMA,
    "items": [
        {"sku": "FAB-C3", "quantity": 1, "unitPriceGrosze": 5000, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-A1", "quantity": 2, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-B2", "quantity": 3, "unitPriceGrosze": 1200, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-D4", "quantity": 4, "unitPriceGrosze": 9900, "unit": "grosze", "currency": "PLN", "active": False},
    ],
}

YAML_SAMPLE = """
schema: cotutorial.multi-dsl.product-list/v1
items:
  - sku: FAB-C3
    quantity: 1
    unitPriceGrosze: 5000
    unit: grosze
    currency: PLN
    active: true
  - sku: FAB-A1
    quantity: 2
    unitPriceGrosze: 2500
    unit: grosze
    currency: PLN
    active: true
"""


class GateB5ConsumersTests(unittest.TestCase):
    def test_fabless_quote_valid_and_rejections(self) -> None:
        quote = evaluate_fabless_quote(PRODUCTS, min_price_grosze=2500, require_active=True)
        self.assertEqual(quote["consumer"], "fabless")
        self.assertEqual(quote["matchedSkus"], ["FAB-A1", "FAB-C3"])
        self.assertEqual(quote["totalQuantity"], 3)
        self.assertEqual(quote["totalGrosze"], 10000)
        self.assertEqual(quote["unit"], "grosze")
        self.assertEqual(quote["currency"], "PLN")
        self.assertIs(quote["executionAuthority"], False)
        self.assertIs(quote["acceptanceGranted"], False)
        self.assertEqual(quote["productionGate"], "HOLD")

        for bad_kwargs, expected_code in (
            ({"min_price_grosze": True}, "boolean_vs_number"),
            ({"min_price_grosze": 12.5}, "integer_required"),
            ({"require_active": 1}, "boolean_required"),
        ):
            with self.assertRaises(ContractError) as ctx:
                evaluate_fabless_quote(PRODUCTS, **bad_kwargs)
            self.assertEqual(ctx.exception.code, expected_code)

        for field, bad_val, expected_code in (
            ("unit", "pln", "unit_mismatch"),
            ("currency", "EUR", "currency_mismatch"),
            ("quantity", None, "null_not_allowed"),
        ):
            mut = deepcopy(PRODUCTS)
            mut["items"][0][field] = bad_val
            with self.assertRaises(ContractError) as ctx:
                evaluate_fabless_quote(mut)
            self.assertEqual(ctx.exception.code, expected_code)

    def test_printos_status_known_unknown_and_rejections(self) -> None:
        base = {
            "schema": PRINTOS_INPUT_SCHEMA,
            "deviceId": "printos-lab-01",
            "model": "SyntheticPrinterX1",
            "state": "idle",
            "bedTempC": 24,
            "nozzleTempC": 23,
            "queueLength": 0,
            "unit": "degC",
        }
        ok = evaluate_printos_status(base)
        self.assertEqual(ok["stateStatus"], "KNOWN")
        self.assertIs(ok["readyForSyntheticJob"], True)
        self.assertIs(ok["executionAuthority"], False)
        self.assertIs(ok["acceptanceGranted"], False)
        self.assertEqual(ok["productionGate"], "HOLD")

        unk = evaluate_printos_status({**base, "state": "custom_vendor_state"})
        self.assertEqual(unk["stateStatus"], "UNKNOWN")
        self.assertIs(unk["readyForSyntheticJob"], False)

        for mut, code in (
            ({**base, "schema": "cotutorial.b5.printos-device/v2"}, "version_conflict"),
            ({**base, "queueLength": True}, "boolean_vs_number"),
            ({**base, "bedTempC": None}, "null_not_allowed"),
            ({**base, "unit": "degF"}, "unit_mismatch"),
            ({**base, "extra": "x"}, "unknown_field"),
        ):
            with self.assertRaises(ContractError) as ctx:
                evaluate_printos_status(mut)
            self.assertEqual(ctx.exception.code, code)

    def test_urireflect_readback_verdicts_and_rejections(self) -> None:
        base = {
            "schema": URIREFLECT_INPUT_SCHEMA,
            "repository": "cotutorial/cotutorial",
            "sourceRevision": "b" * 40,
            "passed": 10,
            "failed": 0,
            "skipped": 0,
            "unknown": 0,
            "total": 10,
        }
        matched = evaluate_urireflect_readback(base)
        self.assertEqual(matched["verdict"], "MATCH")
        self.assertIs(matched["completionClaimed"], False)
        self.assertIs(matched["acceptanceGranted"], False)
        self.assertIs(matched["executionAuthority"], False)
        self.assertEqual(matched["productionGate"], "HOLD")

        failed = evaluate_urireflect_readback({**base, "passed": 9, "failed": 1})
        self.assertEqual(failed["verdict"], "FAIL")

        incomplete = evaluate_urireflect_readback({**base, "passed": 9, "skipped": 1})
        self.assertEqual(incomplete["verdict"], "INCOMPLETE")

        for mut, code in (
            ({**base, "passed": 8}, "count_mismatch"),
            ({**base, "sourceRevision": "short"}, "invalid_revision"),
            ({**base, "passed": True}, "boolean_vs_number"),
        ):
            with self.assertRaises(ContractError) as ctx:
                evaluate_urireflect_readback(mut)
            self.assertEqual(ctx.exception.code, code)


class GateB5SuiteAndScorerTests(unittest.TestCase):
    def test_deterministic_12_scenario_suite_matches_and_json_yaml_parity(self) -> None:
        suite = run_deterministic_b5_suite()
        self.assertEqual(suite["scenarioCount"], 12)
        self.assertEqual(suite["validCount"], 8)
        self.assertEqual(suite["negativeCount"], 4)
        self.assertEqual(suite["matchedCount"], 12)
        self.assertEqual(suite["deterministicMatchRate"], 1.0)
        self.assertIs(suite["executionAuthority"], False)
        self.assertIs(suite["acceptanceGranted"], False)
        self.assertEqual(suite["productionGate"], "HOLD")

        by_id = {row["scenarioId"]: row for row in suite["results"]}
        self.assertEqual(by_id["B5-01"]["outputDigest"], by_id["B5-02"]["outputDigest"])
        self.assertEqual(by_id["B5-09"]["errorCode"], "missing_required_field")
        self.assertEqual(by_id["B5-10"]["errorCode"], "boolean_vs_number")
        self.assertEqual(by_id["B5-11"]["errorCode"], "unsupported_oql_semantics")
        self.assertEqual(by_id["B5-12"]["errorCode"], "count_mismatch")

    def test_score_model_benchmark_not_run_unmeasured_and_measured(self) -> None:
        not_run = score_model_benchmark("model-alpha", [])
        self.assertEqual(not_run["modelBenchmarkStatus"], "NOT_RUN")
        self.assertIs(not_run["comparableToBaseline"], False)
        for key in (
            "intentAccuracy",
            "resultMatchRate",
            "unsupportedRefusalRate",
            "retryCount",
            "latencyP50Ms",
            "latencyP95Ms",
            "tokensTotal",
            "costUsd",
        ):
            self.assertIsNone(not_run[key])

        suite = run_deterministic_b5_suite()
        scenarios = build_b5_scenarios()
        obs_unmeasured = [
            {
                "scenarioId": sc["scenarioId"],
                "intent": sc["expectedIntent"],
                "outcome": sc["expect"],
                "outputDigest": row["outputDigest"],
                "errorCode": row["errorCode"],
            }
            for sc, row in zip(scenarios, suite["results"])
        ]
        scored_nulls = score_model_benchmark("model-alpha", obs_unmeasured, baseline_digest=suite["suiteDigest"])
        self.assertEqual(scored_nulls["modelBenchmarkStatus"], "SCORED")
        self.assertIs(scored_nulls["comparableToBaseline"], True)
        self.assertEqual(scored_nulls["intentAccuracy"], 1.0)
        self.assertEqual(scored_nulls["resultMatchRate"], 1.0)
        self.assertEqual(scored_nulls["unsupportedRefusalRate"], 1.0)
        self.assertIsNone(scored_nulls["retryCount"])
        self.assertIsNone(scored_nulls["latencyP50Ms"])
        self.assertIsNone(scored_nulls["latencyP95Ms"])
        self.assertIsNone(scored_nulls["tokensTotal"])
        self.assertIsNone(scored_nulls["costUsd"])

        obs_measured = [
            {**row, "retries": 0, "latencyMs": (idx + 1) * 10, "tokens": 100, "costUsd": 0.001}
            for idx, row in enumerate(obs_unmeasured)
        ]
        scored_full = score_model_benchmark("model-beta", obs_measured, baseline_digest=suite["suiteDigest"])
        self.assertEqual(scored_full["retryCount"], 0)
        self.assertEqual(scored_full["latencyP50Ms"], 60.0)
        self.assertEqual(scored_full["latencyP95Ms"], 120.0)
        self.assertEqual(scored_full["tokensTotal"], 1200)
        self.assertEqual(scored_full["costUsd"], 0.012)
        self.assertIs(scored_full["comparableToBaseline"], True)

        wrong_base = score_model_benchmark("model-beta", obs_measured, baseline_digest="sha256:" + "0" * 64)
        self.assertIs(wrong_base["comparableToBaseline"], False)

        partial = score_model_benchmark("model-beta", obs_measured[:3], baseline_digest=suite["suiteDigest"])
        self.assertEqual(partial["modelBenchmarkStatus"], "INCOMPLETE")
        self.assertIs(partial["comparableToBaseline"], False)

        bad_metric = deepcopy(obs_measured)
        bad_metric[0]["tokens"] = True
        with self.assertRaises(ContractError) as ctx:
            score_model_benchmark("model-beta", bad_metric)
        self.assertEqual(ctx.exception.code, "boolean_vs_number")

        neg_metric = deepcopy(obs_measured)
        neg_metric[0]["costUsd"] = -1.0
        with self.assertRaises(ContractError) as ctx:
            score_model_benchmark("model-beta", neg_metric)
        self.assertEqual(ctx.exception.code, "invalid_number_range")


class YamlSubsetAndUribusReaderTests(unittest.TestCase):
    def test_yaml_subset_parses_and_rejects_bool_trap_and_tabs(self) -> None:
        loaded = load_products_yaml(YAML_SAMPLE)
        self.assertEqual(len(loaded["items"]), 2)
        self.assertEqual(loaded["items"][0]["sku"], "FAB-C3")

        with self.assertRaises(ContractError) as ctx:
            load_products_yaml(YAML_SAMPLE.replace("sku: FAB-C3", "sku: yes"))
        self.assertEqual(ctx.exception.code, "invalid_sku")

        with self.assertRaises(ContractError) as ctx:
            _parse_products_yaml_subset("schema: v1\n\titems:\n")
        self.assertEqual(ctx.exception.code, "invalid_yaml")

    def test_evidence_read_events_passes_parse_float_decimal_and_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            line = '{"schema": "uritime.uribus.record/v1", "metadata": {"result": 0.1234567890123456789}}'
            path.write_text(line + "\n", encoding="utf-8")

            seen_kwargs: list[dict] = []

            def fake_new(p: Path, *, strict: bool = True, parse_float=None):
                seen_kwargs.append({"strict": strict, "parse_float": parse_float})
                return [json.loads(line, parse_float=parse_float)]

            with patch("uribus.records.read_jsonl", side_effect=fake_new):
                rows = evidence._read_events(path, "uribus")
            self.assertEqual(seen_kwargs[0]["parse_float"], Decimal)
            self.assertIs(type(rows[0]["metadata"]["result"]), Decimal)

            def fake_old(p: Path, *, strict: bool = True):
                return [json.loads(line)]

            with patch("uribus.records.read_jsonl", side_effect=fake_old):
                rows_old = evidence._read_events(path, "uribus")
            self.assertIs(type(rows_old[0]["metadata"]["result"]), Decimal)
            self.assertEqual(rows_old[0]["metadata"]["result"], Decimal("0.1234567890123456789"))
