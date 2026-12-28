"""Host verifier for the isolated offline Atlas r6.39 O01 Gate B3 Compose laboratory."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

REPORT_SCHEMA = "cotutorial.b3.compose-lab-report/v1"
_FORBIDDEN_SHELLS = frozenset({"sh", "bash", "ash", "dash", "zsh", "/bin/sh", "/bin/bash"})


def _run_json(cmd: list[str]) -> dict[str, Any]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def _verify_hardening(compose_cfg: dict[str, Any]) -> None:
    services = compose_cfg.get("services")
    if not isinstance(services, dict) or set(services.keys()) != {"py-b3", "node-b3"}:
        raise RuntimeError("compose file must declare exactly py-b3 and node-b3 services")
    for name, svc in services.items():
        if svc.get("network_mode") != "none":
            raise RuntimeError(f"{name}: network_mode must be 'none'")
        if svc.get("read_only") is not True:
            raise RuntimeError(f"{name}: read_only must be true")
        if svc.get("pull_policy") != "never":
            raise RuntimeError(f"{name}: pull_policy must be 'never'")
        if "ALL" not in (svc.get("cap_drop") or []):
            raise RuntimeError(f"{name}: cap_drop must include 'ALL'")
        if "no-new-privileges:true" not in (svc.get("security_opt") or []):
            raise RuntimeError(f"{name}: security_opt must include 'no-new-privileges:true'")
        ep = svc.get("entrypoint") or []
        if any(str(tok) in _FORBIDDEN_SHELLS for tok in ep):
            raise RuntimeError(f"{name}: shell entrypoint forbidden")
        for vol in svc.get("volumes") or []:
            if vol.get("read_only") is not True:
                raise RuntimeError(f"{name}: volume mount must be read-only")


def verify_compose_lab(compose_file: Path) -> dict[str, Any]:
    compose_ver = subprocess.run(
        ["docker", "compose", "version", "--short"],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    ).stdout.strip()
    base_cmd = ["docker", "compose", "-f", str(compose_file)]
    cfg = _run_json([*base_cmd, "config", "--format", "json"])
    _verify_hardening(cfg)

    py_out = _run_json([*base_cmd, "run", "--rm", "--no-deps", "py-b3"])
    node_out = _run_json([*base_cmd, "run", "--rm", "--no-deps", "node-b3"])

    for arm in (py_out, node_out):
        if arm.get("networkIsolated") is not True:
            raise RuntimeError(f"{arm.get('arm')}: container is not network-isolated")
        if arm.get("executionAuthority") is not False or arm.get("acceptanceGranted") is not False:
            raise RuntimeError(f"{arm.get('arm')}: unexpected authority grant")
        if arm.get("productionGate") != "HOLD":
            raise RuntimeError(f"{arm.get('arm')}: productionGate must be HOLD")

    shared_negs = ("boolPrice", "fractionalPrice", "nullActive", "extraRoot")
    expected_negs = {
        "boolPrice": "boolean_vs_number",
        "fractionalPrice": "integer_required",
        "nullActive": "null_not_allowed",
        "extraRoot": "unknown_field",
    }
    checks = {
        "primaryDigestMatch": py_out["primary"]["outputDigest"] == node_out["primary"]["outputDigest"],
        "primaryTotalMatch": py_out["primary"]["totalGrosze"] == node_out["primary"]["totalGrosze"] == "10000",
        "primarySkusMatch": py_out["primary"]["matchedSkus"] == node_out["primary"]["matchedSkus"] == ["SKU-A", "SKU-C"],
        "primaryUnitCurrencyMatch": (
            py_out["primary"]["unit"] == node_out["primary"]["unit"] == "grosze"
            and py_out["primary"]["currency"] == node_out["primary"]["currency"] == "PLN"
        ),
        "unsafeBigIntMatch": (
            py_out["unsafeBigInt"]["totalGrosze"] == node_out["unsafeBigInt"]["totalGrosze"] == "9007199254740993"
            and py_out["unsafeBigInt"]["outputDigest"] == node_out["unsafeBigInt"]["outputDigest"]
        ),
        "caseOrderMatch": (
            py_out["caseOrder"]["matchedSkus"] == node_out["caseOrder"]["matchedSkus"] == ["B", "a"]
            and py_out["caseOrder"]["outputDigest"] == node_out["caseOrder"]["outputDigest"]
        ),
        "sharedNegativesMatch": all(
            py_out["negatives"][k] == node_out["negatives"][k] == expected_negs[k] for k in shared_negs
        ),
        "pythonJsonYamlPolicyParity": py_out["primary"]["jsonYamlPolicyParity"] is True,
        "pythonLeadingZeroRejected": py_out["negatives"]["leadingZeroYaml"] == "integer_required",
        "pythonForbiddenOqlRejected": py_out["negatives"]["forbiddenOql"] == "unsupported_oql_semantics",
        "markdownNonExecutable": py_out["markdown"]["executionGranted"] is False,
        "b5SuiteComplete": py_out["b5Suite"]["matchedCount"] == py_out["b5Suite"]["scenarioCount"] == 12,
    }
    if "unsafeInputBigInt" in py_out or "unsafeInputBigInt" in node_out:
        py_in = py_out.get("unsafeInputBigInt") or {}
        node_in = node_out.get("unsafeInputBigInt") or {}
        checks["unsafeInputBigIntMatch"] = (
            "unsafeInputBigInt" in py_out
            and "unsafeInputBigInt" in node_out
            and py_in.get("totalGrosze") == node_in.get("totalGrosze") == "22527005336107228493"
            and py_in.get("outputDigest") == node_in.get("outputDigest")
        )
    verdict = "MATCH" if all(checks.values()) else "MISMATCH"
    return {
        "schema": REPORT_SCHEMA,
        "verdict": verdict,
        "dockerComposeVersion": compose_ver,
        "python": py_out,
        "node": node_out,
        "parity": checks,
        "executionAuthority": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-file", type=Path, default=Path("compose.b3-lab.yml"))
    args = parser.parse_args(argv)
    report = verify_compose_lab(args.compose_file)
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["verdict"] == "MATCH" else 1


if __name__ == "__main__":
    raise SystemExit(main())
