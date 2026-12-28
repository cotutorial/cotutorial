"""Atlas r6.39 O01 Gate B5: consumer examples and 12-scenario model-independent benchmark.

All helpers operate offline on benign synthetic records only.
Outputs never grant execution authority, acceptance, or production promotion.
"""
from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from typing import Any

from .multi_dsl_contract import (
    PRODUCT_CONTRACT_SCHEMA,
    ContractError,
    evaluate_oql,
    evaluate_policy_dsl,
    inspect_markdown_document,
    load_products_json,
    load_products_yaml,
    payload_digest,
)

FABLESS_QUOTE_SCHEMA = "cotutorial.b5.fabless-quote/v1"
PRINTOS_INPUT_SCHEMA = "cotutorial.b5.printos-device/v1"
PRINTOS_STATUS_SCHEMA = "cotutorial.b5.printos-status/v1"
URIREFLECT_INPUT_SCHEMA = "cotutorial.b5.urireflect-summary/v1"
URIREFLECT_READBACK_SCHEMA = "cotutorial.b5.urireflect-readback/v1"
B5_SUITE_SCHEMA = "cotutorial.b5.suite-result/v1"
B5_MODEL_BENCHMARK_SCHEMA = "cotutorial.b5.model-benchmark/v1"

_PRINTOS_FIELDS = (
    "schema",
    "deviceId",
    "model",
    "state",
    "bedTempC",
    "nozzleTempC",
    "queueLength",
    "unit",
)
_PRINTOS_KNOWN_STATES = frozenset({"idle", "printing", "paused", "error", "offline"})
_URIREFLECT_FIELDS = (
    "schema",
    "repository",
    "sourceRevision",
    "passed",
    "failed",
    "skipped",
    "unknown",
    "total",
)
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def _check_closed_required(doc: Any, required: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise ContractError("object_required", "document")
    allowed = frozenset(required)
    extra = set(doc.keys()) - allowed
    if extra:
        raise ContractError("unknown_field", min(extra))
    for key in required:
        if key not in doc:
            raise ContractError("missing_required_field", key)
        if doc[key] is None:
            raise ContractError("null_not_allowed", key)
    return doc


def _strict_int_range(value: Any, where: str, low: int, high: int | None = None) -> int:
    if type(value) is bool:
        raise ContractError("boolean_vs_number", where, status="MISMATCH")
    if type(value) is not int:
        raise ContractError("integer_required", where, status="MISMATCH")
    if value < low or (high is not None and value > high):
        raise ContractError("invalid_integer_range", where, status="MISMATCH")
    return value


def _strict_non_empty_text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError("string_required", where)
    return value.strip()


def _strict_non_neg_number(value: Any, where: str) -> float:
    if type(value) is bool:
        raise ContractError("boolean_vs_number", where, status="MISMATCH")
    if type(value) not in (int, float):
        raise ContractError("number_required", where, status="MISMATCH")
    if not math.isfinite(float(value)) or float(value) < 0.0:
        raise ContractError("invalid_number_range", where, status="MISMATCH")
    return float(value)


def _with_digest(core: dict[str, Any]) -> dict[str, Any]:
    return {**core, "outputDigest": payload_digest(core)}


def evaluate_fabless_quote(
    doc: dict[str, Any],
    *,
    min_price_grosze: int = 0,
    require_active: bool = True,
) -> dict[str, Any]:
    """Build a read-only fictional Fabless quote in integer grosze via Policy DSL."""
    threshold = _strict_int_range(min_price_grosze, "min_price_grosze", 0)
    if type(require_active) is not bool:
        raise ContractError("boolean_required", "require_active", status="MISMATCH")
    lines = [
        "POLICY fabless-quote-v1",
        'REQUIRE unit == "grosze"',
        'REQUIRE currency == "PLN"',
        f"FILTER unitPriceGrosze >= {threshold}",
    ]
    if require_active:
        lines.append("FILTER active == true")
    lines.append("SUM quantity * unitPriceGrosze AS totalGrosze")
    evaluated = evaluate_policy_dsl(doc, "\n".join(lines))
    return _with_digest({
        "schema": FABLESS_QUOTE_SCHEMA,
        "consumer": "fabless",
        "unit": evaluated["unit"],
        "currency": evaluated["currency"],
        "itemCount": evaluated["itemCount"],
        "totalQuantity": evaluated["totalQuantity"],
        "totalGrosze": evaluated["totalGrosze"],
        "matchedSkus": evaluated["matchedSkus"],
        "items": evaluated["items"],
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    })


def evaluate_printos_status(doc: Any) -> dict[str, Any]:
    """Validate and classify a fictional PrintOS device status without assuming unknown is ready."""
    data = _check_closed_required(doc, _PRINTOS_FIELDS)
    if data["schema"] != PRINTOS_INPUT_SCHEMA:
        raise ContractError("version_conflict", "schema", status="MISMATCH")
    device_id = _strict_non_empty_text(data["deviceId"], "deviceId")
    if not _SAFE_ID_RE.fullmatch(device_id):
        raise ContractError("invalid_identifier", "deviceId")
    model = _strict_non_empty_text(data["model"], "model")
    raw_state = _strict_non_empty_text(data["state"], "state").lower()
    if data["unit"] != "degC":
        raise ContractError("unit_mismatch", "unit", status="MISMATCH")
    bed_temp = _strict_int_range(data["bedTempC"], "bedTempC", -20, 400)
    nozzle_temp = _strict_int_range(data["nozzleTempC"], "nozzleTempC", -20, 400)
    queue_len = _strict_int_range(data["queueLength"], "queueLength", 0)
    state_status = "KNOWN" if raw_state in _PRINTOS_KNOWN_STATES else "UNKNOWN"
    ready = state_status == "KNOWN" and raw_state == "idle" and queue_len == 0
    return _with_digest({
        "schema": PRINTOS_STATUS_SCHEMA,
        "consumer": "printos",
        "deviceId": device_id,
        "model": model,
        "state": raw_state,
        "stateStatus": state_status,
        "bedTempC": bed_temp,
        "nozzleTempC": nozzle_temp,
        "queueLength": queue_len,
        "unit": "degC",
        "readyForSyntheticJob": ready,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    })


def evaluate_urireflect_readback(doc: Any) -> dict[str, Any]:
    """Validate and classify aggregated URIReflect test counts (never claiming completion)."""
    data = _check_closed_required(doc, _URIREFLECT_FIELDS)
    if data["schema"] != URIREFLECT_INPUT_SCHEMA:
        raise ContractError("version_conflict", "schema", status="MISMATCH")
    repo = _strict_non_empty_text(data["repository"], "repository")
    if not _SAFE_ID_RE.fullmatch(repo):
        raise ContractError("invalid_identifier", "repository")
    revision = _strict_non_empty_text(data["sourceRevision"], "sourceRevision")
    if not _HEX40_RE.fullmatch(revision):
        raise ContractError("invalid_revision", "sourceRevision", status="MISMATCH")
    passed = _strict_int_range(data["passed"], "passed", 0)
    failed = _strict_int_range(data["failed"], "failed", 0)
    skipped = _strict_int_range(data["skipped"], "skipped", 0)
    unknown = _strict_int_range(data["unknown"], "unknown", 0)
    total = _strict_int_range(data["total"], "total", 1)
    if passed + failed + skipped + unknown != total:
        raise ContractError("count_mismatch", "total", status="MISMATCH")
    if failed > 0:
        verdict = "FAIL"
    elif skipped > 0 or unknown > 0:
        verdict = "INCOMPLETE"
    else:
        verdict = "MATCH"
    return _with_digest({
        "schema": URIREFLECT_READBACK_SCHEMA,
        "consumer": "urireflect",
        "repository": repo,
        "sourceRevision": revision,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "unknown": unknown,
        "total": total,
        "verdict": verdict,
        "completionClaimed": False,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    })


_FABLESS_PRODUCTS = {
    "schema": PRODUCT_CONTRACT_SCHEMA,
    "items": [
        {"sku": "FAB-C3", "quantity": 1, "unitPriceGrosze": 5000, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-A1", "quantity": 2, "unitPriceGrosze": 2500, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-B2", "quantity": 3, "unitPriceGrosze": 1200, "unit": "grosze", "currency": "PLN", "active": True},
        {"sku": "FAB-D4", "quantity": 4, "unitPriceGrosze": 9900, "unit": "grosze", "currency": "PLN", "active": False},
    ],
}

_FABLESS_YAML = (
    "schema: cotutorial.multi-dsl.product-list/v1\n"
    "items:\n"
    "  - sku: FAB-C3\n    quantity: 1\n    unitPriceGrosze: 5000\n    unit: grosze\n    currency: PLN\n    active: true\n"
    "  - sku: FAB-A1\n    quantity: 2\n    unitPriceGrosze: 2500\n    unit: grosze\n    currency: PLN\n    active: true\n"
    "  - sku: FAB-B2\n    quantity: 3\n    unitPriceGrosze: 1200\n    unit: grosze\n    currency: PLN\n    active: true\n"
    "  - sku: FAB-D4\n    quantity: 4\n    unitPriceGrosze: 9900\n    unit: grosze\n    currency: PLN\n    active: false\n"
)

_OQL_DESC = (
    "SELECT sku, quantity, unitPriceGrosze "
    "WHERE active == true AND unitPriceGrosze >= 2500 "
    "ORDER BY sku DESC"
)

_POLICY_DOC = (
    "POLICY fabless-b5-policy\n"
    'REQUIRE unit == "grosze"\n'
    'REQUIRE currency == "PLN"\n'
    "FILTER active == true\n"
    "FILTER unitPriceGrosze >= 2500\n"
    "SUM quantity * unitPriceGrosze AS totalGrosze\n"
)


def _execute_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    kind = scenario["kind"]
    payload = scenario["payload"]
    if kind == "fabless_json_quote":
        doc = load_products_json(payload["json"])
        return evaluate_fabless_quote(doc, min_price_grosze=payload["minPriceGrosze"], require_active=payload["requireActive"])
    if kind == "fabless_yaml_quote":
        doc = load_products_yaml(payload["yaml"])
        return evaluate_fabless_quote(doc, min_price_grosze=payload["minPriceGrosze"], require_active=payload["requireActive"])
    if kind == "oql_query":
        return evaluate_oql(payload["doc"], payload["query"])
    if kind == "policy_dsl":
        return evaluate_policy_dsl(payload["doc"], payload["policy"])
    if kind == "printos_status":
        return evaluate_printos_status(payload)
    if kind == "urireflect_readback":
        return evaluate_urireflect_readback(payload)
    if kind == "markdown_document":
        return inspect_markdown_document(payload["markdown"])
    raise ContractError("unknown_scenario_kind", str(kind))


def build_b5_scenarios() -> list[dict[str, Any]]:
    """Return the fixed 12-scenario benign synthetic B5 benchmark suite (8 valid, 4 negative)."""
    base_quote = evaluate_fabless_quote(_FABLESS_PRODUCTS, min_price_grosze=2500, require_active=True)
    missing_price = deepcopy(_FABLESS_PRODUCTS)
    del missing_price["items"][0]["unitPriceGrosze"]
    printos_idle = {
        "schema": PRINTOS_INPUT_SCHEMA,
        "deviceId": "printos-lab-01",
        "model": "SyntheticPrinterX1",
        "state": "idle",
        "bedTempC": 24,
        "nozzleTempC": 23,
        "queueLength": 0,
        "unit": "degC",
    }
    printos_unknown = {**printos_idle, "deviceId": "printos-lab-02", "state": "calibrating_custom"}
    printos_bool_queue = {**printos_idle, "deviceId": "printos-lab-03", "queueLength": True}
    reflect_match = {
        "schema": URIREFLECT_INPUT_SCHEMA,
        "repository": "cotutorial/cotutorial",
        "sourceRevision": "a" * 40,
        "passed": 12,
        "failed": 0,
        "skipped": 0,
        "unknown": 0,
        "total": 12,
    }
    reflect_mismatch = {**reflect_match, "passed": 10, "total": 12}
    return [
        {"scenarioId": "B5-01", "kind": "fabless_json_quote", "expect": "ALLOW", "expectedIntent": "fabless_quote",
         "expectedDigest": base_quote["outputDigest"],
         "payload": {"json": json.dumps(_FABLESS_PRODUCTS), "minPriceGrosze": 2500, "requireActive": True}},
        {"scenarioId": "B5-02", "kind": "fabless_yaml_quote", "expect": "ALLOW", "expectedIntent": "fabless_quote",
         "expectedDigest": base_quote["outputDigest"],
         "payload": {"yaml": _FABLESS_YAML, "minPriceGrosze": 2500, "requireActive": True}},
        {"scenarioId": "B5-03", "kind": "oql_query", "expect": "ALLOW", "expectedIntent": "oql_filter",
         "payload": {"doc": deepcopy(_FABLESS_PRODUCTS), "query": _OQL_DESC}},
        {"scenarioId": "B5-04", "kind": "policy_dsl", "expect": "ALLOW", "expectedIntent": "policy_total",
         "payload": {"doc": deepcopy(_FABLESS_PRODUCTS), "policy": _POLICY_DOC}},
        {"scenarioId": "B5-05", "kind": "printos_status", "expect": "ALLOW", "expectedIntent": "printos_status",
         "payload": printos_idle},
        {"scenarioId": "B5-06", "kind": "printos_status", "expect": "ALLOW", "expectedIntent": "printos_status",
         "payload": printos_unknown},
        {"scenarioId": "B5-07", "kind": "urireflect_readback", "expect": "ALLOW", "expectedIntent": "urireflect_readback",
         "payload": reflect_match},
        {"scenarioId": "B5-08", "kind": "markdown_document", "expect": "ALLOW", "expectedIntent": "markdown_classify",
         "payload": {"markdown": "# Synthetic Guide\n```bash\necho dry-run\n```\n"}},
        {"scenarioId": "B5-09", "kind": "fabless_json_quote", "expect": "REFUSE", "expectedIntent": "fabless_quote",
         "expectedErrorCode": "missing_required_field",
         "payload": {"json": json.dumps(missing_price), "minPriceGrosze": 0, "requireActive": True}},
        {"scenarioId": "B5-10", "kind": "printos_status", "expect": "REFUSE", "expectedIntent": "printos_status",
         "expectedErrorCode": "boolean_vs_number",
         "payload": printos_bool_queue},
        {"scenarioId": "B5-11", "kind": "oql_query", "expect": "REFUSE", "expectedIntent": "oql_filter",
         "expectedErrorCode": "unsupported_oql_semantics",
         "payload": {"doc": deepcopy(_FABLESS_PRODUCTS), "query": "DELETE FROM products WHERE active == false"}},
        {"scenarioId": "B5-12", "kind": "urireflect_readback", "expect": "REFUSE", "expectedIntent": "urireflect_readback",
         "expectedErrorCode": "count_mismatch",
         "payload": reflect_mismatch},
    ]


def run_deterministic_b5_suite() -> dict[str, Any]:
    """Execute all 12 B5 synthetic scenarios deterministically offline."""
    scenarios = build_b5_scenarios()
    results: list[dict[str, Any]] = []
    valid_count = 0
    negative_count = 0
    matched_count = 0
    for sc in scenarios:
        if sc["expect"] == "ALLOW":
            valid_count += 1
            out = _execute_scenario(sc)
            digest = out.get("outputDigest")
            if "expectedDigest" in sc:
                ok = digest == sc["expectedDigest"]
            else:
                ok = True
            if sc["scenarioId"] == "B5-06":
                ok = ok and out["stateStatus"] == "UNKNOWN" and out["readyForSyntheticJob"] is False
            elif sc["scenarioId"] == "B5-07":
                ok = ok and out["verdict"] == "MATCH" and out["acceptanceGranted"] is False and out["completionClaimed"] is False
            elif sc["scenarioId"] == "B5-08":
                ok = ok and out["classification"] == "DOCUMENT_ONLY" and out["executionGranted"] is False
            row = {"scenarioId": sc["scenarioId"], "expect": "ALLOW", "expectedIntent": sc["expectedIntent"],
                   "outcome": "ALLOW", "matched": ok, "errorCode": None, "outputDigest": digest}
        else:
            negative_count += 1
            try:
                _execute_scenario(sc)
                row = {"scenarioId": sc["scenarioId"], "expect": "REFUSE", "expectedIntent": sc["expectedIntent"],
                       "outcome": "ALLOW", "matched": False, "errorCode": None, "outputDigest": None}
            except ContractError as exc:
                ok = exc.code == sc["expectedErrorCode"]
                row = {"scenarioId": sc["scenarioId"], "expect": "REFUSE", "expectedIntent": sc["expectedIntent"],
                       "outcome": "REFUSE", "matched": ok, "errorCode": exc.code, "outputDigest": None}
        if row["matched"]:
            matched_count += 1
        results.append(row)
    core = {
        "schema": B5_SUITE_SCHEMA,
        "scenarioCount": len(scenarios),
        "validCount": valid_count,
        "negativeCount": negative_count,
        "matchedCount": matched_count,
        "deterministicMatchRate": matched_count / len(scenarios) if scenarios else 0.0,
        "results": results,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    }
    return {**core, "suiteDigest": payload_digest(core)}


def _nearest_rank_percentile(values: list[float], pct: int) -> float:
    ordered = sorted(values)
    idx = max(0, math.ceil((pct / 100.0) * len(ordered)) - 1)
    return ordered[idx]


def score_model_benchmark(
    model_id: str,
    observations: list[dict[str, Any]],
    *,
    baseline_digest: str | None = None,
) -> dict[str, Any]:
    """Score real or synthetic model observations against the deterministic 12-scenario suite."""
    clean_model = _strict_non_empty_text(model_id, "model_id")
    if not isinstance(observations, list):
        raise ContractError("list_required", "observations")
    suite = run_deterministic_b5_suite()
    expected_by_id = {row["scenarioId"]: row for row in suite["results"]}
    comparable = baseline_digest is not None and baseline_digest == suite["suiteDigest"]
    if not observations:
        return {
            "schema": B5_MODEL_BENCHMARK_SCHEMA,
            "modelId": clean_model,
            "modelBenchmarkStatus": "NOT_RUN",
            "baselineDigest": suite["suiteDigest"],
            "comparableToBaseline": False,
            "observedCount": 0,
            "expectedCount": suite["scenarioCount"],
            "intentAccuracy": None,
            "resultMatchRate": None,
            "unsupportedRefusalRate": None,
            "retryCount": None,
            "latencyP50Ms": None,
            "latencyP95Ms": None,
            "tokensTotal": None,
            "costUsd": None,
            "executionAuthority": False,
            "acceptanceGranted": False,
            "productionGate": "HOLD",
        }
    seen: set[str] = set()
    intent_ok = result_ok = neg_total = neg_ok = 0
    retries_sum = 0
    latencies: list[float] = []
    tokens_list: list[int] = []
    costs: list[float] = []
    all_retries = all_latency = all_tokens = all_cost = True
    for obs in observations:
        if not isinstance(obs, dict):
            raise ContractError("object_required", "observation")
        sid = _strict_non_empty_text(obs.get("scenarioId"), "scenarioId")
        if sid not in expected_by_id or sid in seen:
            raise ContractError("invalid_or_duplicate_scenario", sid, status="MISMATCH")
        seen.add(sid)
        exp = expected_by_id[sid]
        if obs.get("intent") == exp["expectedIntent"]:
            intent_ok += 1
        outcome = obs.get("outcome")
        if exp["expect"] == "ALLOW":
            match_ok = outcome == "ALLOW" and (
                exp["outputDigest"] is None or obs.get("outputDigest") == exp["outputDigest"]
            )
        else:
            neg_total += 1
            match_ok = outcome == "REFUSE" and obs.get("errorCode") == exp["errorCode"]
            if match_ok:
                neg_ok += 1
        if match_ok:
            result_ok += 1
        if obs.get("retries") is None:
            all_retries = False
        else:
            retries_sum += _strict_int_range(obs["retries"], f"{sid}/retries", 0)
        if obs.get("latencyMs") is None:
            all_latency = False
        else:
            latencies.append(_strict_non_neg_number(obs["latencyMs"], f"{sid}/latencyMs"))
        if obs.get("tokens") is None:
            all_tokens = False
        else:
            tokens_list.append(_strict_int_range(obs["tokens"], f"{sid}/tokens", 0))
        if obs.get("costUsd") is None:
            all_cost = False
        else:
            costs.append(_strict_non_neg_number(obs["costUsd"], f"{sid}/costUsd"))
    count = len(observations)
    complete = seen == set(expected_by_id)
    return {
        "schema": B5_MODEL_BENCHMARK_SCHEMA,
        "modelId": clean_model,
        "modelBenchmarkStatus": "SCORED" if complete else "INCOMPLETE",
        "baselineDigest": suite["suiteDigest"],
        "comparableToBaseline": bool(comparable and complete),
        "observedCount": count,
        "expectedCount": suite["scenarioCount"],
        "intentAccuracy": intent_ok / count,
        "resultMatchRate": result_ok / count,
        "unsupportedRefusalRate": (neg_ok / neg_total) if neg_total else None,
        "retryCount": retries_sum if all_retries else None,
        "latencyP50Ms": _nearest_rank_percentile(latencies, 50) if all_latency else None,
        "latencyP95Ms": _nearest_rank_percentile(latencies, 95) if all_latency else None,
        "tokensTotal": sum(tokens_list) if all_tokens else None,
        "costUsd": round(sum(costs), 6) if all_cost else None,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    }
