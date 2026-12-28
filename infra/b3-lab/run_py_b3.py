"""Isolated offline Python arm for the Atlas r6.39 O01 Gate B3 Compose laboratory."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from cotutorial.closure_b5 import evaluate_fabless_quote, run_deterministic_b5_suite
from cotutorial.multi_dsl_contract import (
    ContractError,
    evaluate_oql,
    evaluate_policy_dsl,
    inspect_markdown_document,
    load_products_json,
    load_products_yaml,
)


def _check_network_isolated() -> bool:
    routes = Path("/proc/net/route").read_text(encoding="utf-8").splitlines()
    return len(routes) <= 1


def _capture_rejection(fn: Any) -> str:
    try:
        fn()
    except ContractError as exc:
        return exc.code
    raise RuntimeError("expected ContractError rejection")


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ContractError("duplicate_key")
        obj[key] = value
    return obj


def _reject_non_finite(token: str) -> Any:
    raise ContractError(f"non_finite:{token}")


def main() -> int:
    fixtures = json.loads(
        Path("/lab/fixtures.json").read_text(encoding="utf-8"),
        object_pairs_hook=_no_duplicate_pairs,
        parse_constant=_reject_non_finite,
    )
    oql = fixtures["oqlQuery"]
    policy = fixtures["policyDsl"]

    doc_json = load_products_json(json.dumps(fixtures["products"]))
    doc_yaml = load_products_yaml(fixtures["productsYaml"])
    res_json = evaluate_oql(doc_json, oql)
    res_yaml = evaluate_oql(doc_yaml, oql)
    res_policy = evaluate_policy_dsl(doc_json, policy)
    res_fabless = evaluate_fabless_quote(doc_json, min_price_grosze=2500, require_active=True)

    json_yaml_policy_parity = (
        res_json["outputDigest"] == res_yaml["outputDigest"] == res_policy["outputDigest"]
        and res_fabless["totalGrosze"] == res_json["totalGrosze"]
        and res_fabless["matchedSkus"] == res_json["matchedSkus"]
    )

    unsafe_res = evaluate_oql(load_products_json(json.dumps(fixtures["unsafeBigInt"])), oql)
    unsafe_input_res = (
        evaluate_oql(load_products_json(json.dumps(fixtures["unsafeInputBigInt"])), oql)
        if "unsafeInputBigInt" in fixtures
        else None
    )
    order_res = evaluate_oql(load_products_json(json.dumps(fixtures["caseOrder"])), oql)
    negs = fixtures["negatives"]

    neg_results = {
        "boolPrice": _capture_rejection(lambda: evaluate_oql(load_products_json(negs["boolPrice"]), oql)),
        "fractionalPrice": _capture_rejection(lambda: evaluate_oql(load_products_json(negs["fractionalPrice"]), oql)),
        "nullActive": _capture_rejection(lambda: evaluate_oql(load_products_json(negs["nullActive"]), oql)),
        "extraRoot": _capture_rejection(lambda: evaluate_oql(load_products_json(negs["extraRoot"]), oql)),
        "leadingZeroYaml": _capture_rejection(lambda: load_products_yaml(negs["leadingZeroYaml"])),
        "forbiddenOql": _capture_rejection(lambda: evaluate_oql(doc_json, negs["forbiddenOql"])),
    }

    md = inspect_markdown_document(negs["markdownDoc"])
    b5 = run_deterministic_b5_suite()

    report = {
        "schema": "cotutorial.b3.lab-arm/v1",
        "arm": "python",
        "runtimeVersion": sys.version.split()[0],
        "networkIsolated": _check_network_isolated(),
        "primary": {
            "totalGrosze": str(res_json["totalGrosze"]),
            "matchedSkus": res_json["matchedSkus"],
            "unit": res_json["unit"],
            "currency": res_json["currency"],
            "outputDigest": res_json["outputDigest"],
            "jsonYamlPolicyParity": json_yaml_policy_parity,
        },
        "unsafeBigInt": {
            "totalGrosze": str(unsafe_res["totalGrosze"]),
            "outputDigest": unsafe_res["outputDigest"],
        },
        **(
            {
                "unsafeInputBigInt": {
                    "totalGrosze": str(unsafe_input_res["totalGrosze"]),
                    "outputDigest": unsafe_input_res["outputDigest"],
                }
            }
            if unsafe_input_res is not None
            else {}
        ),
        "caseOrder": {
            "matchedSkus": order_res["matchedSkus"],
            "outputDigest": order_res["outputDigest"],
        },
        "negatives": neg_results,
        "markdown": {
            "classification": md["classification"],
            "executionGranted": md["executionGranted"],
        },
        "b5Suite": {
            "matchedCount": b5["matchedCount"],
            "scenarioCount": b5["scenarioCount"],
            "suiteDigest": b5["suiteDigest"],
        },
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    }
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
