"""Bind a per-device TellMesh CLI token to OQLLM without ever showing it.

A TellMesh CLI token is limited to one device, while OQLLM keeps a shared `tellmesh_cli` binding for the
device it was first connected with. For another device the owner clicks a TellMesh link that stores that
device's token in Lockerless (entry `tellmesh-oqllm-<device>`); this module then mints a Lockerless service
token scoped to that single entry and registers it in the private OQLLM vault as `tellmesh_cli.<device>`,
which the relay prefers for that device. No secret is printed or written anywhere.

    python3 -m cotutorial.oqllm_bind --device jetson-867e [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cotutorial.oqllm_bridge import DEFAULT_OQLLM_API, resolve_oqllm_token
from cotutorial.oqllm_probe import Fetch, _default_fetch, _json

DEVICE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
TELLMESH_BASE = "https://tellmesh.com"
LOCKERLESS_BASE = "https://lockerless.com"

# Runner signature: (argv) -> (returncode, stdout)
Runner = Callable[[Sequence[str]], Tuple[int, str]]


def _default_runner(argv: Sequence[str]) -> Tuple[int, str]:
    proc = subprocess.run(list(argv), capture_output=True, text=True, timeout=60, check=False)
    return proc.returncode, proc.stdout


def device_entry(device: str) -> str:
    return f"tellmesh-oqllm-{device}"


def device_purpose(device: str) -> str:
    return f"tellmesh_cli.{device}"


def device_connect_url(device: str, *, group: str = "llm") -> str:
    """One-click TellMesh link: token (scope control, 24 h) + pre-grant for it, saved to Lockerless only.

    Device mode without `return_to` keeps the Lockerless banner from sending the owner back to OQLLM,
    which would otherwise overwrite the shared `tellmesh_cli` binding with this device's token.
    """
    if not DEVICE_RE.match(device):
        raise ValueError(f"invalid device id: {device!r}")
    query = urllib.parse.urlencode({
        "device": device,
        "scope": "control",
        "ttl": "24h",
        "group": group,
        "target_mode": "device",
        "pregrant_effect": "read",
        "save_to": "lockerless",
        "lockerless_entry": device_entry(device),
        "grant_pregrant": "1",
        "auto_connect": "1",
        "auto_redirect": "1",
    })
    return f"{TELLMESH_BASE}/login/connect.html?{query}"


def _lockerless_json(runner: Runner, argv: Sequence[str]) -> Dict[str, Any]:
    rc, out = runner(argv)
    if rc != 0:
        raise RuntimeError(f"`{' '.join(argv[:2])}` failed (exit {rc})")
    data = _json(out)
    if not data:
        raise RuntimeError(f"`{' '.join(argv[:2])}` returned no JSON")
    return data


def bind_device(
    device: str,
    *,
    api_base: str = DEFAULT_OQLLM_API,
    api_key: Optional[str] = None,
    days: int = 90,
    runner: Runner = _default_runner,
    fetch: Fetch = _default_fetch,
) -> Dict[str, Any]:
    """Register `tellmesh_cli.<device>` in the private OQLLM vault; never returns or prints a secret."""
    dev = device.strip().lower()
    if not DEVICE_RE.match(dev):
        raise ValueError(f"invalid device id: {device!r}")
    key = api_key or resolve_oqllm_token()
    if not key:
        raise RuntimeError("OQLLM API key not configured (OQLLM_API_KEY or ~/.config/oqllm/credentials.json).")
    entry, purpose = device_entry(dev), device_purpose(dev)
    base: Dict[str, Any] = {"device": dev, "entry": entry, "purpose": purpose}

    listing = _lockerless_json(runner, ["lockerless", "list"])
    present = next((s for s in (listing.get("secrets") or []) if isinstance(s, dict) and s.get("name") == entry), None)
    if present is None or "token" not in (present.get("fields") or []):
        return {**base, "state": "entry_missing", "reason": f"Lockerless nie ma wpisu {entry} z polem token", "connect_url": device_connect_url(dev)}

    label = f"oqllm-{entry}"
    created = _lockerless_json(runner, ["lockerless", "token", "--label", label, "--entries", entry, "--days", str(int(days))])
    svc, new_id = str(created.get("token") or ""), created.get("id")
    if not svc or new_id is None:
        raise RuntimeError("Lockerless did not return a service token")
    body = json.dumps({
        "purpose": purpose,
        "lockerless_origin": LOCKERLESS_BASE,
        "entry_name": entry,
        "field_name": "token",
        "secret_origin": TELLMESH_BASE,
        "lockerless_service_token": svc,
        "verify": True,
    }).encode()
    status, text = fetch("POST", f"{api_base}/v1/mesh/?action=vault", {"X-API-Key": key, "Content-Type": "application/json"}, body, 60.0)
    if status != 200:
        runner(["lockerless", "revoke-token", "--id", str(new_id)])  # the token never reached OQLLM
        detail = (_json(text).get("message") or text[:160]).strip()
        return {**base, "state": "error", "http": status, "reason": f"OQLLM odrzucil wiazanie: {detail}"}

    revoked: List[Any] = []
    try:  # older tokens of this very entry are no longer used by anyone
        for tok in _lockerless_json(runner, ["lockerless", "tokens"]).get("tokens") or []:
            if isinstance(tok, dict) and tok.get("label") == label and tok.get("id") != new_id:
                rc, _ = runner(["lockerless", "revoke-token", "--id", str(tok.get("id"))])
                if rc == 0:
                    revoked.append(tok.get("id"))
    except RuntimeError:
        pass
    binding = _json(text).get("binding") or {}
    return {**base, "state": "bound", "binding": {k: binding.get(k) for k in ("purpose", "entry_name", "field_name", "token_prefix")}, "lease_verified": bool(_json(text).get("lease_verified")), "revoked_old_tokens": revoked}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m cotutorial.oqllm_bind", description=__doc__.splitlines()[0])
    ap.add_argument("--device", required=True, help="TellMesh device id, for example jetson-867e")
    ap.add_argument("--days", type=int, default=90, help="Lifetime of the Lockerless service token handed to OQLLM")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = bind_device(args.device, days=args.days)
    except Exception as exc:
        print(f"oqllm_bind: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif result["state"] == "bound":
        b = result["binding"]
        print(f"[bound] {result['purpose']} -> Lockerless {result['entry']} (lease verified={result['lease_verified']}, token {b.get('token_prefix')}...)")
    elif result["state"] == "entry_missing":
        print(f"[entry_missing] {result['reason']}. Otworz najpierw:\n!{result['connect_url']}")
    else:
        print(f"[error] {result['reason']}")
    return 0 if result["state"] == "bound" else 2


if __name__ == "__main__":
    raise SystemExit(main())
