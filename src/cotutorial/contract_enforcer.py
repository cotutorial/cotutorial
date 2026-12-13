"""Cotutorial UriBus CONTRACT enforcer, Lockerless OperationLease client, and fail-closed CLI gate."""

from __future__ import annotations

import fnmatch
import hashlib
import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from cotutorial import redact_secrets
from cotutorial.auth import build_tellmesh_permission_url, verify_grant_receipt
from cotutorial.models import Tutorial

CONTRACT_MANDATE_SCHEMA = "uritime.contract-mandate/v1"
CONTRACT_EVAL_SCHEMA = "uritime.contract-evaluation/v1"
CONTRACT_CLOCK_SKEW_S = 60

RISK_RANK: Dict[str, int] = {
    "read_only": 0,
    "reversible": 1,
    "boundary": 2,
    "governance": 3,
}
VALID_EFFECT_CLASSES = frozenset({"read", "write", "exec", "actuate", "deploy"})
MUTATING_EFFECTS = frozenset({"write", "exec", "actuate", "deploy"})
VALID_PLACEMENTS = frozenset({"local", "lan", "mesh", "cloud"})

IMMUTABLE_FORBIDDEN_URI_PATTERNS: Tuple[str, ...] = (
    "*pr:merge*",
    "*pr:approve*",
    "*branch-protection*",
    "*delete_repo*",
    "*owner-delegation*",
    "*validator-registry*",
    "proc://governance/owner_handoff*",
)

_CONTRACT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}$")
_SCOPE_URI_RE = re.compile(r"^scope://[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+(?:/[a-z0-9._-]+){0,2}$")
_URN_RE = re.compile(r"^(urn:[a-z0-9][a-z0-9._:/-]{2,220}|ni:///[a-z0-9._-]+;[A-Za-z0-9._=-]{6,220})$")
_OUT_OF_SCOPE_MODES = frozenset({"deny", "awaiting_human"})
_FORBIDDEN_SECRET_KEYS = (
    "secret",
    "token",
    "password",
    "passwd",
    "private_key",
    "api_key",
    "credential_value",
    "authorization",
    "bearer",
    "cookie",
    "otp",
    "totp",
)


class ContractEnforcerError(RuntimeError):
    """Raised on malformed CONTRACT mandates, network transport errors, or lease failures."""


def _assert_secret_free(obj: Any, path: str = "contract_mandate") -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            key_low = str(k).lower()
            if any(part in key_low for part in _FORBIDDEN_SECRET_KEYS):
                raise ValueError(f"{path} forbids secret-bearing key {k!r}")
            _assert_secret_free(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_secret_free(item, f"{path}[{idx}]")


def _parse_utc_us(value: str) -> int:
    text = str(value or "").strip()
    if not text:
        raise ValueError("UTC timestamp must be non-empty")
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        raise ValueError(f"UTC timestamp must carry timezone offset: {text!r}")
    utc_dt = dt.astimezone(timezone.utc)
    return int(utc_dt.timestamp()) * 1_000_000 + utc_dt.microsecond


def _clean_nonempty_list(
    raw: Any,
    label: str,
    *,
    allow_empty: bool = False,
    forbid_star: bool = True,
) -> List[str]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"{label} must be a list")
    out: List[str] = []
    for item in raw:
        val = str(item).strip()
        if not val:
            continue
        if forbid_star and val in {"*", "*://*", "proc://*"}:
            raise ValueError(f"{label} forbids broad wildcard {val!r}")
        if val not in out:
            out.append(val)
    if not out and not allow_empty:
        raise ValueError(f"{label} must be non-empty")
    return out


def _matches_any(uri: str, patterns: Iterable[str]) -> bool:
    low_uri = uri.lower()
    return any(fnmatch.fnmatchcase(uri, pat) or fnmatch.fnmatchcase(low_uri, pat.lower()) for pat in patterns)


_UNSAFE_SSH_FLAGS_RE = re.compile(
    r"(StrictHostKeyChecking\s*=\s*no\b|UserKnownHostsFile\s*=\s*/dev/null\b|\bsshpass\b)",
    re.IGNORECASE,
)
_DIRECT_SSH_RE = re.compile(r"(?<![-/])\b(?:ssh|scp|sftp)\b(?![-/])")
_UNSAFE_CHMOD_RE = re.compile(
    r"\bchmod\b[^\n;&|]*(?:\b0?[0-7]{2}[2367]\b|\b[ao]\+[rwxX]*w|\ba=rwx\b)",
    re.IGNORECASE,
)
_UNSAFE_CHOWN_VHOST_RE = re.compile(
    r"\bchown\b[^\n;&|]*(?:\b(?:root|www-data)(?::[A-Za-z0-9._-]+)?\b[^\n;&|]*/var/www/vhosts/|/var/www/vhosts/[^\n;&|]*\b(?:root|www-data)\b)",
    re.IGNORECASE,
)
_RSYNC_OWNER_FLAGS_RE = re.compile(
    r"(?:^|\s)(?:-[A-Za-z]*[aogp][A-Za-z]*|--archive|--owner|--group|--perms)(?=\s|$)"
)
_UNSAFE_PLESK_REPAIR_RE = re.compile(
    r"\b(?:plesk\s+repair|httpdmng|nginx-config)\b(?:[^\n;&]|&\d+|&>)*\|\|\s*true\b",
    re.IGNORECASE,
)


def inspect_transport_and_fs_command(
    command: str,
    *,
    require_operation_lease: bool = False,
) -> Optional[Tuple[str, str]]:
    """Fail-closed CI-like gate inspecting shell/action commands for unsafe SSH transport or host FS patterns."""
    cmd = str(command or "").strip()
    if not cmd:
        return None
    if _UNSAFE_SSH_FLAGS_RE.search(cmd):
        return (
            "CONTRACT_UNSAFE_SSH_TRANSPORT",
            "command uses disabled host-key checking or sshpass",
        )
    if require_operation_lease:
        for m in _DIRECT_SSH_RE.finditer(cmd):
            prefix = cmd[: m.start()]
            if not re.search(r"\blockerless\s+$", prefix):
                return (
                    "CONTRACT_UNSAFE_SSH_TRANSPORT",
                    "direct ssh/scp/sftp forbidden when require_operation_lease=true; route through lockerless ssh / Cotutorial OperationLease",
                )
    if _UNSAFE_CHMOD_RE.search(cmd):
        return (
            "CONTRACT_UNSAFE_FS_PERMISSIONS",
            "command sets world-writable file/directory permissions",
        )
    if _UNSAFE_CHOWN_VHOST_RE.search(cmd):
        return (
            "CONTRACT_UNSAFE_FS_PERMISSIONS",
            "command changes ownership inside /var/www/vhosts/ to root or www-data",
        )
    for seg in re.split(r"(?:&&|\|\||[;\n|])", cmd):
        if re.search(r"\brsync\b", seg) and ("/var/www/vhosts/" in seg or "httpdocs" in seg):
            if _RSYNC_OWNER_FLAGS_RE.search(seg) and not (
                "--no-owner" in seg and "--no-group" in seg and "--no-perms" in seg
            ):
                return (
                    "CONTRACT_UNSAFE_FS_PERMISSIONS",
                    "rsync into Plesk/webroot must pass --no-owner --no-group --no-perms (never -a/-o/-g/-p as root)",
                )
    if _UNSAFE_PLESK_REPAIR_RE.search(cmd):
        return (
            "CONTRACT_UNSAFE_PLESK_REPAIR",
            "silencing plesk repair / httpdmng / nginx-config with '|| true' is forbidden",
        )
    return None


def is_immutable_owner_only_uri(uri: str) -> bool:
    """Return True when URI matches the immutable hardcoded owner-only denylist."""
    return _matches_any(str(uri or ""), IMMUTABLE_FORBIDDEN_URI_PATTERNS)


def validate_endpoint_url(url: str, *, label: str = "endpoint") -> str:
    """Allow https:// or loopback http:// only; refuse remote cleartext HTTP."""
    text = str(url or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(text)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError(f"{label} URL requires a host")
    if scheme == "https":
        return text
    if scheme == "http":
        if host == "localhost":
            return text
        try:
            if ipaddress.ip_address(host).is_loopback:
                return text
        except ValueError:
            pass
        raise ValueError(f"{label} refuses remote cleartext HTTP URL: {text!r}")
    raise ValueError(f"{label} requires https:// or loopback http:// scheme: {text!r}")


def normalize_contract_mandate(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate and canonicalize a `uritime.contract-mandate/v1` document (secret-free)."""
    if not isinstance(raw, Mapping):
        raise ValueError("contract mandate must be a mapping")
    raw_dict = dict(raw)
    _assert_secret_free(raw_dict, "contract_mandate")

    if str(raw_dict.get("schema") or "").strip() != CONTRACT_MANDATE_SCHEMA:
        raise ValueError(f"mandate schema must be {CONTRACT_MANDATE_SCHEMA!r}")
    contract_id = str(raw_dict.get("contract_id") or "").strip()
    if not _CONTRACT_ID_RE.fullmatch(contract_id):
        raise ValueError("invalid mandate contract_id")
    scope_uri = str(raw_dict.get("scope_uri") or "").strip()
    if not _SCOPE_URI_RE.fullmatch(scope_uri):
        raise ValueError("invalid mandate scope_uri")

    grantor_raw = raw_dict.get("grantor")
    if not isinstance(grantor_raw, Mapping):
        raise ValueError("mandate grantor must be an object")
    grantor_principal = str(grantor_raw.get("principal") or "").strip()
    grantor_issuer = str(grantor_raw.get("issuer") or "").strip()
    if not grantor_principal or not grantor_issuer or "*" in grantor_principal:
        raise ValueError("mandate grantor requires non-empty principal and issuer")
    auth_strength = _clean_nonempty_list(
        grantor_raw.get("auth_strength") or ["personauth_oidc"],
        "grantor.auth_strength",
    )

    grantees = _clean_nonempty_list(raw_dict.get("grantees"), "grantees", forbid_star=True)

    tw = raw_dict.get("time_window")
    if not isinstance(tw, Mapping):
        raise ValueError("mandate time_window must be an object")
    effective = str(tw.get("effective") or "").strip()
    expires = str(tw.get("expires") or "").strip()
    if not effective or not expires:
        raise ValueError("mandate time_window requires effective and expires")
    eff_us = _parse_utc_us(effective)
    exp_us = _parse_utc_us(expires)
    if exp_us <= eff_us:
        raise ValueError("mandate expires must follow effective")
    max_step_ttl_s = tw.get("max_step_ttl_s", 300)
    if isinstance(max_step_ttl_s, bool) or not isinstance(max_step_ttl_s, int) or max_step_ttl_s < 1:
        raise ValueError("time_window.max_step_ttl_s must be an integer >= 1")

    res = raw_dict.get("resources")
    if not isinstance(res, Mapping):
        raise ValueError("mandate resources must be an object")
    allowed_uris = _clean_nonempty_list(
        res.get("allowed_uri_patterns"),
        "resources.allowed_uri_patterns",
        forbid_star=True,
    )
    forbidden_uris = _clean_nonempty_list(
        res.get("forbidden_uri_patterns") or [],
        "resources.forbidden_uri_patterns",
        allow_empty=True,
        forbid_star=False,
    )
    allowed_effects = sorted(
        e.lower() for e in _clean_nonempty_list(res.get("allowed_effects"), "resources.allowed_effects", forbid_star=True)
    )
    if set(allowed_effects) - VALID_EFFECT_CLASSES:
        raise ValueError(f"invalid resources.allowed_effects: {allowed_effects}")
    allowed_placements = sorted(
        p.lower()
        for p in _clean_nonempty_list(
            res.get("allowed_placements") or ["local"],
            "resources.allowed_placements",
            forbid_star=True,
        )
    )
    if set(allowed_placements) - VALID_PLACEMENTS:
        raise ValueError(f"invalid resources.allowed_placements: {allowed_placements}")

    creds = raw_dict.get("credentials") or {}
    if not isinstance(creds, Mapping):
        raise ValueError("mandate credentials must be an object")
    raw_cred_refs = _clean_nonempty_list(
        creds.get("allowed_credential_refs") or [],
        "credentials.allowed_credential_refs",
        allow_empty=True,
        forbid_star=True,
    )
    cred_refs: List[str] = []
    for ref in raw_cred_refs:
        if "*" in ref:
            raise ValueError(f"credential_ref must not contain wildcards: {ref!r}")
        if not _URN_RE.fullmatch(ref):
            raise ValueError(f"invalid credential_ref URN: {ref!r}")
        cred_refs.append(ref)
    require_lease = bool(creds.get("require_operation_lease", False))
    lease_ttl_s = creds.get("lease_ttl_s", 120)
    if isinstance(lease_ttl_s, bool) or not isinstance(lease_ttl_s, int) or not (1 <= lease_ttl_s <= 3600):
        raise ValueError("credentials.lease_ttl_s must be between 1 and 3600")

    rules = raw_dict.get("rules") or {}
    if not isinstance(rules, Mapping):
        raise ValueError("mandate rules must be an object")
    max_risk_class = str(rules.get("max_risk_class") or "reversible").strip().lower()
    if max_risk_class not in RISK_RANK:
        raise ValueError(f"invalid rules.max_risk_class: {max_risk_class!r}")
    max_calls = rules.get("max_calls", 1)
    max_mutations = rules.get("max_mutations", 0)
    rate_limit = rules.get("rate_limit_per_min", 60)
    max_depth = rules.get("max_delegation_depth", 1)
    for label, val, floor in (
        ("rules.max_calls", max_calls, 1),
        ("rules.max_mutations", max_mutations, 0),
        ("rules.rate_limit_per_min", rate_limit, 1),
        ("rules.max_delegation_depth", max_depth, 1),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < floor:
            raise ValueError(f"{label} must be an integer >= {floor}")
    allow_subdelegation = bool(rules.get("allow_subdelegation", False))
    require_plan_log_pair = bool(rules.get("require_plan_log_pair", True))
    on_out_of_scope = str(rules.get("on_out_of_scope") or "awaiting_human").strip().lower()
    if on_out_of_scope not in _OUT_OF_SCOPE_MODES:
        raise ValueError(f"invalid rules.on_out_of_scope: {on_out_of_scope!r}")

    return {
        "schema": CONTRACT_MANDATE_SCHEMA,
        "contract_id": contract_id,
        "scope_uri": scope_uri,
        "grantor": {"principal": grantor_principal, "issuer": grantor_issuer, "auth_strength": auth_strength},
        "grantees": grantees,
        "time_window": {"effective": effective, "expires": expires, "max_step_ttl_s": max_step_ttl_s},
        "resources": {
            "allowed_uri_patterns": allowed_uris,
            "forbidden_uri_patterns": forbidden_uris,
            "allowed_effects": allowed_effects,
            "allowed_placements": allowed_placements,
        },
        "credentials": {
            "allowed_credential_refs": cred_refs,
            "require_operation_lease": require_lease,
            "lease_ttl_s": lease_ttl_s,
        },
        "rules": {
            "max_risk_class": max_risk_class,
            "max_calls": max_calls,
            "max_mutations": max_mutations,
            "rate_limit_per_min": rate_limit,
            "max_delegation_depth": max_depth,
            "allow_subdelegation": allow_subdelegation,
            "require_plan_log_pair": require_plan_log_pair,
            "on_out_of_scope": on_out_of_scope,
        },
    }


def canonical_mandate_bytes(mandate: Mapping[str, Any]) -> bytes:
    """Serialize a normalized contract mandate as canonical compact UTF-8 JSON."""
    normalized = normalize_contract_mandate(mandate)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_mandate_digest(mandate: Mapping[str, Any]) -> str:
    """Compute canonical `sha256:<64hex>` digest matching `urtlog.contracts.compute_mandate_digest`."""
    return "sha256:" + hashlib.sha256(canonical_mandate_bytes(mandate)).hexdigest()


def _http_post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    headers: Optional[Mapping[str, str]] = None,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    raw_bytes = json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=raw_bytes, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                raise ContractEnforcerError(f"Expected JSON object from {url}")
            return data
    except urllib.error.HTTPError as exc:
        err_raw = exc.read().decode("utf-8", errors="replace")
        safe_err = redact_secrets(err_raw[:300])
        raise ContractEnforcerError(f"POST {url} returned HTTP {exc.code}: {safe_err}") from exc
    except ContractEnforcerError:
        raise
    except Exception as exc:
        raise ContractEnforcerError(f"POST {url} failed: {redact_secrets(str(exc))}") from exc


def resolve_contract_from_uribus(
    contract_id: str,
    *,
    uribus_url: str,
    token: Optional[str] = None,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """Resolve active contract state, mandate, and usage via `proc://uribus/contracts/resolve`."""
    cid = str(contract_id or "").strip()
    if not _CONTRACT_ID_RE.fullmatch(cid):
        raise ValueError(f"Invalid contract_id: {contract_id!r}")
    base = validate_endpoint_url(uribus_url, label="uribus_url")
    headers: Dict[str, str] = {}
    eff_token = (token or os.environ.get("URIBUS_TOKEN", "") or os.environ.get("URTLOG_TOKEN", "")).strip()
    if eff_token:
        headers["Authorization"] = f"Bearer {eff_token}"
    data = _http_post_json(
        f"{base}/v1/uribus/call",
        {"uri": "proc://uribus/contracts/resolve", "arguments": {"contract_id": cid}},
        headers=headers,
        timeout=timeout,
    )
    if data.get("ok") is False and "result" not in data:
        raise ContractEnforcerError(f"UriBus error resolving contract {cid!r}: {redact_secrets(json.dumps(data))}")
    result = data.get("result") if isinstance(data.get("result"), dict) else data
    if not isinstance(result, dict) or not result.get("found") or not isinstance(result.get("contract"), dict):
        raise ContractEnforcerError(f"Contract {cid!r} not found on UriBus {base}")
    return result


def request_operation_lease(
    *,
    base_url: str,
    operation: str,
    payload_hash: str,
    contract_id: str,
    contract_digest: str,
    entry: str,
    field: str,
    scope: str,
    grant_proof_token: str,
    actor: str,
    call_id: str,
    ttl: int = 120,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """Request a contract-bound short-lived secret via Lockerless `POST /internal/operation-lease`."""
    base = validate_endpoint_url(base_url, label="lockerless base_url")
    if isinstance(ttl, bool) or not isinstance(ttl, int) or not (1 <= ttl <= 3600):
        raise ValueError("OperationLease ttl must be an integer between 1 and 3600")
    for label, val in (
        ("operation", operation),
        ("payload_hash", payload_hash),
        ("contract_id", contract_id),
        ("contract_digest", contract_digest),
        ("entry", entry),
        ("field", field),
        ("scope", scope),
        ("grant_proof_token", grant_proof_token),
        ("actor", actor),
        ("call_id", call_id),
    ):
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"OperationLease {label} must be non-empty")
    if not contract_digest.strip().startswith("sha256:"):
        raise ValueError("OperationLease contract_digest must start with 'sha256:'")
    for label, val in (("entry", entry), ("field", field), ("scope", scope)):
        if "*" in val:
            raise ValueError(f"OperationLease {label} refuses wildcards: {val!r}")

    data = _http_post_json(
        f"{base}/internal/operation-lease",
        {
            "operation": operation.strip(),
            "payload_hash": payload_hash.strip(),
            "contract_id": contract_id.strip(),
            "contract_digest": contract_digest.strip(),
            "entry": entry.strip(),
            "field": field.strip(),
            "scope": scope.strip(),
            "actor": actor.strip(),
            "call_id": call_id.strip(),
            "ttl": ttl,
        },
        headers={
            "Authorization": f"Bearer {grant_proof_token.strip()}",
            "X-Operation-Lease": "1",
        },
        timeout=timeout,
    )
    if not data.get("ok"):
        raise ContractEnforcerError(f"OperationLease rejected: {redact_secrets(json.dumps(data))}")
    return data


@dataclass(frozen=True)
class ContractStepDecision:
    """Single step verdict returned by `ContractEnforcer.evaluate_step`."""

    step_id: str
    allowed: bool
    verdict: str  # "allow" | "awaiting_human" | "deny" | "human_boundary"
    code: str
    reason: str
    uri: str
    effect: str
    contract_id: str
    contract_digest: str
    tellmesh_url: Optional[str] = None
    grants_merge_authority: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _deny_decision(
    *,
    step_id: str,
    uri: str,
    effect: str,
    contract_id: str,
    contract_digest: str,
    code: str,
    reason: str,
    awaiting_human: bool = False,
) -> ContractStepDecision:
    tellmesh_url = (
        build_tellmesh_permission_url(uri, effect=effect, reason=f"{code}:{contract_id}")
        if awaiting_human
        else None
    )
    return ContractStepDecision(
        step_id=step_id,
        allowed=False,
        verdict="awaiting_human" if awaiting_human else "deny",
        code=code,
        reason=reason,
        uri=uri,
        effect=effect,
        contract_id=contract_id,
        contract_digest=contract_digest,
        tellmesh_url=tellmesh_url,
        grants_merge_authority=False,
    )


class ContractEnforcer:
    """Client-side 8-point fail-closed CONTRACT gate mirroring `urtlog.contracts.evaluate_contract_step`."""

    def __init__(
        self,
        mandate: Mapping[str, Any],
        *,
        status: str = "active",
        expected_digest: Optional[str] = None,
        calls_used: int = 0,
        mutations_used: int = 0,
    ) -> None:
        self.mandate = normalize_contract_mandate(mandate)
        self.digest = compute_mandate_digest(self.mandate)
        if expected_digest and expected_digest.strip().lower() != self.digest:
            raise ValueError(f"Contract digest mismatch: {self.digest} != {expected_digest.strip().lower()}")
        self.status = str(status or "active").strip().lower()
        self.calls_used = max(0, int(calls_used))
        self.mutations_used = max(0, int(mutations_used))

    def _verify_receipt_binding(
        self,
        *,
        receipt_token: Optional[str],
        uri: str,
        effect: str,
        actor: str,
        hmac_secret: Optional[str],
        require_hmac: bool,
        now: int,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
        grantor = self.mandate["grantor"]["principal"]
        if grantor == actor:
            return None, ("CONTRACT_SELF_APPROVAL_DENIED", "grantor and executor cannot be the same principal")
        if not receipt_token or not str(receipt_token).strip():
            return None, ("CONTRACT_RECEIPT_MISSING", "TellMesh approval receipt (`--grant`) is required")
        try:
            payload = verify_grant_receipt(
                str(receipt_token).strip(),
                required_uri=uri,
                required_effect=effect,
                hmac_secret=hmac_secret,
                require_hmac=require_hmac,
                now=now,
            )
        except Exception as exc:
            return None, ("CONTRACT_RECEIPT_INVALID", str(exc))

        if str(payload.get("contract_id") or "").strip() != self.mandate["contract_id"]:
            return None, ("CONTRACT_RECEIPT_MISMATCH", "receipt contract_id does not match mandate")
        if str(payload.get("contract_digest") or "").strip().lower() != self.digest:
            return None, ("CONTRACT_RECEIPT_DIGEST_MISMATCH", "receipt contract_digest does not match mandate")
        if str(payload.get("scope_uri") or "").strip() != self.mandate["scope_uri"]:
            return None, ("CONTRACT_RECEIPT_SCOPE_MISMATCH", "receipt scope_uri does not match mandate")
        approved_by = str(payload.get("approved_by") or "").strip()
        if approved_by and approved_by != grantor:
            return None, ("CONTRACT_GRANTOR_MISMATCH", f"receipt approved_by {approved_by!r} != grantor {grantor!r}")
        if approved_by == actor:
            return None, ("CONTRACT_SELF_APPROVAL_DENIED", "receipt approved_by cannot match executing actor")
        return payload, None

    def evaluate_step(
        self,
        *,
        step_id: str,
        uri: str,
        actor: str,
        effect: str = "read",
        placement: str = "local",
        risk_class: str = "reversible",
        credential_refs: Iterable[str] = (),
        receipt_token: Optional[str] = None,
        hmac_secret: Optional[str] = None,
        require_hmac: bool = True,
        consume: bool = True,
        now: Optional[int] = None,
        command: str = "",
    ) -> ContractStepDecision:
        """Evaluate one operation against all fail-closed CONTRACT gates."""
        cid = self.mandate["contract_id"]
        eff_norm = str(effect or "read").strip().lower()
        eff_actor = str(actor or "").strip()
        is_mutating = eff_norm in MUTATING_EFFECTS
        now_s = int(time.time() if now is None else now)

        def fail(code: str, reason: str, *, awaiting_human: bool = False) -> ContractStepDecision:
            return _deny_decision(
                step_id=step_id,
                uri=uri,
                effect=eff_norm,
                contract_id=cid,
                contract_digest=self.digest,
                code=code,
                reason=reason,
                awaiting_human=awaiting_human,
            )

        # Gate 1: Immutable owner-only boundary FIRST (cannot be approved even with receipt)
        if is_immutable_owner_only_uri(uri):
            return fail("CONTRACT_IMMUTABLE_FORBIDDEN", f"immutable owner-only URI forbidden: {uri!r}")

        # Gate 1b: Deterministic SSH transport & host filesystem policy check
        if command:
            require_lease = bool(self.mandate.get("credentials", {}).get("require_operation_lease", False))
            cmd_violation = inspect_transport_and_fs_command(command, require_operation_lease=require_lease)
            if cmd_violation is not None:
                return fail(cmd_violation[0], cmd_violation[1])

        # Gate 2: Contract status
        if self.status != "active":
            return fail("CONTRACT_NOT_ACTIVE", f"contract status is {self.status!r}, expected 'active'")

        # Gate 3: Time window `[effective - 60s, expires)`
        now_us = now_s * 1_000_000
        eff_us = _parse_utc_us(self.mandate["time_window"]["effective"])
        exp_us = _parse_utc_us(self.mandate["time_window"]["expires"])
        if now_us < eff_us - (CONTRACT_CLOCK_SKEW_S * 1_000_000):
            return fail("CONTRACT_NOT_YET_EFFECTIVE", "contract is not yet effective")
        if now_us >= exp_us:
            return fail("CONTRACT_EXPIRED", "contract time window has expired")

        # Gate 4: TellMesh `tmrcpt1.` signature + contract/digest/scope/grantor binding
        receipt_payload, receipt_err = self._verify_receipt_binding(
            receipt_token=receipt_token,
            uri=uri,
            effect=eff_norm,
            actor=eff_actor,
            hmac_secret=hmac_secret,
            require_hmac=require_hmac,
            now=now_s,
        )
        if receipt_err is not None:
            return fail(receipt_err[0], receipt_err[1])

        # Gate 5: Grantee membership
        if eff_actor not in self.mandate["grantees"]:
            return fail("CONTRACT_GRANTEE_MISMATCH", f"actor {eff_actor!r} is not an authorized grantee")

        # Gate 6: Resource, effect, placement, risk, and credential scope checks
        on_oos_wait = self.mandate["rules"]["on_out_of_scope"] == "awaiting_human"
        res = self.mandate["resources"]
        if _matches_any(uri, res["forbidden_uri_patterns"]):
            return fail("CONTRACT_URI_FORBIDDEN", f"uri {uri!r} matched forbidden_uri_patterns", awaiting_human=on_oos_wait)
        if not _matches_any(uri, res["allowed_uri_patterns"]):
            return fail(
                "CONTRACT_OUT_OF_SCOPE",
                f"uri {uri!r} outside contract allowed_uri_patterns",
                awaiting_human=on_oos_wait,
            )
        if eff_norm not in res["allowed_effects"]:
            return fail(
                "CONTRACT_OUT_OF_SCOPE",
                f"effect {eff_norm!r} not permitted by contract",
                awaiting_human=on_oos_wait,
            )
        if placement.strip().lower() not in res["allowed_placements"]:
            return fail(
                "CONTRACT_OUT_OF_SCOPE",
                f"placement {placement!r} not permitted by contract",
                awaiting_human=on_oos_wait,
            )
        req_risk = risk_class.strip().lower()
        if req_risk not in RISK_RANK or RISK_RANK[req_risk] > RISK_RANK[self.mandate["rules"]["max_risk_class"]]:
            return fail(
                "CONTRACT_OUT_OF_SCOPE",
                f"risk_class {risk_class!r} exceeds contract max_risk_class",
                awaiting_human=on_oos_wait,
            )
        disallowed_creds = {str(c).strip() for c in credential_refs if str(c).strip()} - set(
            self.mandate["credentials"]["allowed_credential_refs"]
        )
        if disallowed_creds:
            return fail(
                "CONTRACT_OUT_OF_SCOPE",
                f"credential_refs {sorted(disallowed_creds)} outside contract",
                awaiting_human=on_oos_wait,
            )

        # Gate 7: Quota budget enforcement (narrowed by optional receipt `max_calls`)
        effective_max_calls = self.mandate["rules"]["max_calls"]
        if receipt_payload and receipt_payload.get("max_calls") is not None:
            rcpt_max = int(receipt_payload["max_calls"])
            if rcpt_max >= 1:
                effective_max_calls = min(effective_max_calls, rcpt_max)
        if self.calls_used + 1 > effective_max_calls:
            return fail("CONTRACT_MAX_CALLS_EXCEEDED", "contract max_calls budget exhausted", awaiting_human=on_oos_wait)
        if is_mutating and (self.mutations_used + 1 > self.mandate["rules"]["max_mutations"]):
            return fail(
                "CONTRACT_MAX_MUTATIONS_EXCEEDED",
                "contract max_mutations budget exhausted",
                awaiting_human=on_oos_wait,
            )

        # Gate 8: Consume budget when committing decision
        if consume:
            self.calls_used += 1
            if is_mutating:
                self.mutations_used += 1

        return ContractStepDecision(
            step_id=step_id,
            allowed=True,
            verdict="allow",
            code="ALLOWED",
            reason=f"authorized under contract {cid}",
            uri=uri,
            effect=eff_norm,
            contract_id=cid,
            contract_digest=self.digest,
            grants_merge_authority=False,
        )

    def _step_operations_with_commands(
        self, tut: Tutorial
    ) -> List[Tuple[str, str, str, str, str, str, Tuple[str, ...], str]]:
        ops: List[Tuple[str, str, str, str, str, str, Tuple[str, ...], str]] = []
        for step in tut.steps:
            explicit_uri = ""
            probe_cmd = ""
            if isinstance(step.probe, Mapping):
                if step.probe.get("uri"):
                    explicit_uri = str(step.probe["uri"]).strip()
                if str(step.probe.get("type") or "").strip().lower() == "shell" and step.probe.get("command"):
                    probe_cmd = str(step.probe.get("command") or "").strip()
            if step.actions:
                for act in step.actions:
                    if not isinstance(act, Mapping):
                        continue
                    uri = str(act.get("uri") or explicit_uri or f"proc://cotutorial/{tut.id}/step/{step.id}").strip()
                    effect = str(act.get("effect") or ("write" if step.kind == "write" else "read")).strip().lower()
                    placement = str(act.get("placement") or "local").strip().lower()
                    risk_class = str(act.get("risk_class") or ("reversible" if step.kind == "write" else "read_only")).strip().lower()
                    cred_refs = tuple(str(c).strip() for c in (act.get("credential_refs") or []) if str(c).strip())
                    payload = act.get("payload") if isinstance(act.get("payload"), Mapping) else {}
                    act_cmd = str(payload.get("command") or act.get("command") or probe_cmd or "").strip()
                    ops.append((step.id, step.actor, uri, effect, placement, risk_class, cred_refs, act_cmd))
                if not any(isinstance(a, Mapping) for a in step.actions):
                    uri = explicit_uri or f"proc://cotutorial/{tut.id}/step/{step.id}"
                    effect = "write" if step.kind == "write" else "read"
                    ops.append((step.id, step.actor, uri, effect, "local", "read_only", (), probe_cmd))
            else:
                uri = explicit_uri or f"proc://cotutorial/{tut.id}/step/{step.id}"
                effect = "write" if step.kind == "write" else "read"
                risk_class = "reversible" if step.kind == "write" else "read_only"
                ops.append((step.id, step.actor, uri, effect, "local", risk_class, (), probe_cmd))
        return ops

    def _step_operations(self, tut: Tutorial) -> List[Tuple[str, str, str, str, str, str, Tuple[str, ...]]]:
        return [op[:7] for op in self._step_operations_with_commands(tut)]

    def evaluate_tutorial(
        self,
        tut: Tutorial,
        *,
        actor: str,
        receipt_token: Optional[str] = None,
        hmac_secret: Optional[str] = None,
        require_hmac: bool = True,
        now: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Pre-flight evaluate all steps of a Tutorial against this CONTRACT (atomic quota check)."""
        saved_calls, saved_mut = self.calls_used, self.mutations_used
        decisions: List[Dict[str, Any]] = []
        blocking: Optional[Dict[str, Any]] = None

        for step_id, step_actor, uri, effect, placement, risk_class, cred_refs, cmd in self._step_operations_with_commands(tut):
            if step_actor == "human":
                if is_immutable_owner_only_uri(uri):
                    decision = _deny_decision(
                        step_id=step_id,
                        uri=uri,
                        effect=effect,
                        contract_id=self.mandate["contract_id"],
                        contract_digest=self.digest,
                        code="CONTRACT_IMMUTABLE_FORBIDDEN",
                        reason=f"immutable owner-only URI forbidden: {uri!r}",
                    )
                    decisions.append(decision.to_dict())
                    blocking = decision.to_dict()
                    break
                decisions.append(
                    ContractStepDecision(
                        step_id=step_id,
                        allowed=True,
                        verdict="human_boundary",
                        code="HUMAN_BOUNDARY",
                        reason="human step remains guarded by human approval",
                        uri=uri,
                        effect=effect,
                        contract_id=self.mandate["contract_id"],
                        contract_digest=self.digest,
                    ).to_dict()
                )
                continue

            decision = self.evaluate_step(
                step_id=step_id,
                uri=uri,
                actor=actor,
                effect=effect,
                placement=placement,
                risk_class=risk_class,
                credential_refs=cred_refs,
                receipt_token=receipt_token,
                hmac_secret=hmac_secret,
                require_hmac=require_hmac,
                consume=True,
                now=now,
                command=cmd,
            )
            decisions.append(decision.to_dict())
            if not decision.allowed:
                blocking = decision.to_dict()
                break

        if blocking is not None:
            self.calls_used, self.mutations_used = saved_calls, saved_mut

        return {
            "schema": CONTRACT_EVAL_SCHEMA,
            "allowed": blocking is None,
            "verdict": "allow" if blocking is None else blocking["verdict"],
            "contract_id": self.mandate["contract_id"],
            "contract_digest": self.digest,
            "scope_uri": self.mandate["scope_uri"],
            "steps": decisions,
            "blocking_step": blocking,
            "tellmesh_url": blocking.get("tellmesh_url") if blocking else None,
            "calls_used": self.calls_used,
            "mutations_used": self.mutations_used,
            "grants_merge_authority": False,
        }


def load_contract_mandate(
    *,
    contract_id: str = "",
    mandate_path: str = "",
    uribus_url: str = "",
    uribus_token: Optional[str] = None,
) -> Tuple[Dict[str, Any], str, Optional[str], int, int]:
    """Load and validate a CONTRACT mandate from file (`--contract-mandate`) or UriBus (`--uribus-url`)."""
    cid = str(contract_id or "").strip()
    mpath = str(mandate_path or "").strip()
    ubase = str(uribus_url or "").strip()

    if mpath:
        path = Path(mpath).expanduser()
        if not path.is_file():
            raise ContractEnforcerError(f"Contract mandate file not found: {mpath}")
        raw_obj = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw_obj, Mapping):
            raise ContractEnforcerError("Contract mandate JSON must be an object")
        mandate_raw: Mapping[str, Any] = raw_obj.get("mandate") if isinstance(raw_obj.get("mandate"), Mapping) else raw_obj
        mandate = normalize_contract_mandate(mandate_raw)
        if cid and mandate["contract_id"] != cid:
            raise ContractEnforcerError(
                f"--contract {cid!r} does not match mandate contract_id {mandate['contract_id']!r}"
            )
        status = str(raw_obj.get("status") or "active").strip().lower()
        expected_digest = str(raw_obj.get("digest") or "").strip().lower() or None
        calls_used = int(raw_obj.get("calls_used") or 0)
        mutations_used = int(raw_obj.get("mutations_used") or 0)
        return mandate, status, expected_digest, calls_used, mutations_used

    if not cid:
        raise ContractEnforcerError("Provide --contract <id> or --contract-mandate <path>")
    if not ubase:
        raise ContractEnforcerError("Resolving --contract by id without --contract-mandate requires --uribus-url")

    resolved = resolve_contract_from_uribus(cid, uribus_url=ubase, token=uribus_token)
    contract_state = resolved["contract"]
    mandate_raw = contract_state.get("mandate")
    if not isinstance(mandate_raw, Mapping):
        raise ContractEnforcerError(f"Resolved contract {cid!r} lacks embedded mandate document")
    mandate = normalize_contract_mandate(mandate_raw)
    usage = resolved.get("usage") if isinstance(resolved.get("usage"), Mapping) else {}
    return (
        mandate,
        str(contract_state.get("status") or "active").strip().lower(),
        str(contract_state.get("digest") or "").strip().lower() or None,
        int(usage.get("calls_used") or 0),
        int(usage.get("mutations_used") or 0),
    )


__all__ = [
    "CONTRACT_CLOCK_SKEW_S",
    "CONTRACT_EVAL_SCHEMA",
    "CONTRACT_MANDATE_SCHEMA",
    "ContractEnforcer",
    "ContractEnforcerError",
    "ContractStepDecision",
    "IMMUTABLE_FORBIDDEN_URI_PATTERNS",
    "MUTATING_EFFECTS",
    "RISK_RANK",
    "VALID_EFFECT_CLASSES",
    "VALID_PLACEMENTS",
    "canonical_mandate_bytes",
    "compute_mandate_digest",
    "inspect_transport_and_fs_command",
    "is_immutable_owner_only_uri",
    "load_contract_mandate",
    "normalize_contract_mandate",
    "request_operation_lease",
    "resolve_contract_from_uribus",
    "validate_endpoint_url",
]
