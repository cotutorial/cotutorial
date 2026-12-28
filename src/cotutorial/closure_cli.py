"""Read-only, fail-closed CLI entrypoint for Atlas r6.39 O01 B2-B5 contracts and benchmark suite.

Pure stdlib wrapper over `cotutorial.multi_dsl_contract` and `cotutorial.closure_b5`.
No default directories, no globs, no network calls, no shell execution, and zero authority grants.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .closure_b5 import (
    build_b5_scenarios,
    evaluate_fabless_quote,
    evaluate_printos_status,
    evaluate_urireflect_readback,
    run_deterministic_b5_suite,
    score_model_benchmark,
)
from .multi_dsl_contract import (
    ContractError,
    _no_duplicate_pairs,
    evaluate_oql,
    evaluate_policy_dsl,
    load_products_json,
    load_products_yaml,
)

SCENARIO_MANIFEST_SCHEMA = "cotutorial.b5.scenario-manifest/v1"


def _reject_non_finite(token: str) -> Any:
    raise ContractError("invalid_json", f"non_finite:{token}")


def _load_strict_json(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_reject_non_finite,
        )
    except ContractError:
        raise
    except ValueError as exc:
        raise ContractError("invalid_json", "input") from exc


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, sort_keys=True, indent=2, allow_nan=False))


def _error_payload(code: str, status: str, where: str = "", error: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status": status,
        "code": code,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    }
    if where:
        out["where"] = where
    if error:
        out["error"] = error
    return out


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("scenarios", help="Print the fixed 12-scenario B5 manifest and suiteDigest.")
    sub.add_parser("run-b5", help="Run the deterministic offline 12-scenario B5 suite.")

    score = sub.add_parser("score", help="Score model observations against the deterministic B5 suite.")
    score.add_argument("--model", required=True, help="Model identifier.")
    score.add_argument("--observations", required=True, type=Path, help="Explicit JSON observations file.")
    score.add_argument("--baseline-digest", help="Expected suiteDigest for baseline comparability.")

    products = sub.add_parser("eval-products", help="Validate and evaluate a synthetic product document.")
    products.add_argument("--format", required=True, choices=("json", "yaml"))
    products.add_argument("--input", required=True, type=Path)
    mode = products.add_mutually_exclusive_group(required=True)
    mode.add_argument("--oql", help="Restricted read-only OQL SELECT/WHERE/ORDER BY query.")
    mode.add_argument("--policy", type=Path, help="Restricted read-only Policy DSL file.")
    mode.add_argument("--fabless-min-grosze", type=int, help="Fabless quote threshold in integer grosze.")
    products.add_argument(
        "--include-inactive",
        action="store_true",
        help="Include inactive items when evaluating --fabless-min-grosze.",
    )

    consumer = sub.add_parser("eval-consumer", help="Evaluate a synthetic PrintOS or URIReflect record.")
    consumer.add_argument("--consumer", required=True, choices=("printos", "urireflect"))
    consumer.add_argument("--input", required=True, type=Path)

    return parser


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "scenarios":
        suite = run_deterministic_b5_suite()
        _emit({
            "schema": SCENARIO_MANIFEST_SCHEMA,
            "scenarioCount": suite["scenarioCount"],
            "validCount": suite["validCount"],
            "negativeCount": suite["negativeCount"],
            "suiteDigest": suite["suiteDigest"],
            "scenarios": build_b5_scenarios(),
            "executionAuthority": False,
            "acceptanceGranted": False,
            "productionGate": "HOLD",
        })
        return 0

    if args.command == "run-b5":
        suite = run_deterministic_b5_suite()
        _emit(suite)
        return 0 if suite["matchedCount"] == suite["scenarioCount"] else 1

    if args.command == "score":
        observations = _load_strict_json(args.observations)
        scored = score_model_benchmark(
            args.model,
            observations,
            baseline_digest=args.baseline_digest,
        )
        _emit(scored)
        return 0 if scored["modelBenchmarkStatus"] in ("SCORED", "NOT_RUN") else 1

    if args.command == "eval-products":
        raw_text = args.input.read_text(encoding="utf-8")
        doc = load_products_json(raw_text) if args.format == "json" else load_products_yaml(raw_text)
        if args.oql is not None:
            result = evaluate_oql(doc, args.oql)
        elif args.policy is not None:
            result = evaluate_policy_dsl(doc, args.policy.read_text(encoding="utf-8"))
        else:
            result = evaluate_fabless_quote(
                doc,
                min_price_grosze=args.fabless_min_grosze,
                require_active=not args.include_inactive,
            )
        _emit(result)
        return 0

    if args.command == "eval-consumer":
        doc = _load_strict_json(args.input)
        if args.consumer == "printos":
            result = evaluate_printos_status(doc)
        else:
            result = evaluate_urireflect_readback(doc)
        _emit(result)
        return 0

    raise ContractError("unknown_command", str(args.command))


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except ContractError as exc:
        _emit(_error_payload(exc.code, exc.status, exc.where))
        return 2
    except (OSError, ValueError) as exc:
        _emit(_error_payload("invalid_input", "REJECTED", error=type(exc).__name__))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
