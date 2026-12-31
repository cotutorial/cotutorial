"""Reusable, secret-free helpers for Aftermarket.pl registrar panel operations.

Complements `cotutorial.curllm_bridge` (which covers `premium.pl`) and encodes
observed panel safeguards without storing credentials or bypassing challenges:
- Exact URL builders for domain inventory, NS delegation, glue hosts, and DNSSEC
- Polish IDN-safe domain row parsing
- Fail-closed DNSSEC `DS` guard (`PLS-DNS-005`) before changing nameservers
- Exclusive attempt marker creation preventing automatic POST replay on timeout
- Cookie-banner (`#mjp_cookie`) and `elementFromPoint` obstruction check JS
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlencode

AFTERMARKET_ORIGIN = "https://www.aftermarket.pl"
_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9ąćęłńóśźż-]+(?:\.[a-z0-9ąćęłńóśźż-]+)+$", re.IGNORECASE)
_EXCLUDED_HOSTS = frozenset(
    {
        "aftermarket.pl",
        "www.aftermarket.pl",
        "ns1.aftermarket.pl",
        "ns2.aftermarket.pl",
        "ns1.premium.pl",
        "ns2.premium.pl",
    }
)
_EXCLUDED_SUFFIXES = (".ns.cloudflare.com", ".ui-dns.de", ".ui-dns.biz", ".ui-dns.com", ".ui-dns.org")


def _normalize_domain(domain: str) -> str:
    norm = str(domain or "").strip().rstrip(".").lower()
    if not norm or "*" in norm or not _DOMAIN_LABEL_RE.match(norm):
        raise ValueError(f"Invalid domain name: {domain!r}")
    return norm


def aftermarket_domain_list_url() -> str:
    return f"{AFTERMARKET_ORIGIN}/Domain/List/"


def aftermarket_ns_url(domain: str) -> str:
    return f"{AFTERMARKET_ORIGIN}/Domain/NS/?{urlencode({'domain': _normalize_domain(domain)})}"


def aftermarket_dnssec_list_url(domain: str) -> str:
    return f"{AFTERMARKET_ORIGIN}/Domain/DNSSEC/List/?{urlencode({'domain': _normalize_domain(domain)})}"


def aftermarket_dnssec_enable_url(domain: str) -> str:
    """Managed DNSSEC toggle URL (separate from custom external DS keys in `/List/`)."""
    return f"{AFTERMARKET_ORIGIN}/Domain/DNSSEC/Enable/?{urlencode({'domain': _normalize_domain(domain)})}"


def aftermarket_host_list_url(domain: str) -> str:
    return f"{AFTERMARKET_ORIGIN}/Domain/Host/List/?{urlencode({'domain': _normalize_domain(domain)})}"


def parse_domain_list_rows(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """Extract unique domains (including Polish IDNs), expiry timestamps, and NS strings."""
    found: List[Dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        raw_cells = row.get("tds") if isinstance(row, Mapping) else None
        if not isinstance(raw_cells, list):
            continue
        cells = [str(cell).strip() for cell in raw_cells if str(cell).strip()]
        if len(cells) < 2:
            continue
        candidate = cells[0].lower().split()[0]
        if (
            not _DOMAIN_LABEL_RE.match(candidate)
            or candidate in _EXCLUDED_HOSTS
            or candidate.endswith(_EXCLUDED_SUFFIXES)
            or candidate in seen
        ):
            continue
        seen.add(candidate)
        found.append(
            {
                "domain": candidate,
                "expires": cells[1] if len(cells) > 1 else "",
                "ns": cells[2] if len(cells) > 2 else "",
            }
        )
    return found


def check_ns_cutover_allowed(
    domain: str,
    before_ns: Sequence[str],
    target_ns: Sequence[str],
    ds_status: Mapping[str, Any],
) -> Dict[str, Any]:
    """Fail-closed PLS-DNS-005 gate before changing nameservers at Aftermarket.pl."""
    norm = _normalize_domain(domain)
    norm_before = sorted({str(x).strip().rstrip(".").lower() for x in before_ns if str(x).strip()})
    norm_target = sorted({str(x).strip().rstrip(".").lower() for x in target_ns if str(x).strip()})
    if not norm_target:
        return {"allowed": False, "domain": norm, "code": "PLS-DNS-EMPTY-TARGET", "before_ns": norm_before}
    if norm_before == norm_target:
        return {"allowed": False, "domain": norm, "code": "PLS-DNS-ALREADY-SET", "target_ns": norm_target}
    if not bool(ds_status.get("safe_to_delegate", False)) or bool(ds_status.get("has_ds", True)):
        return {
            "allowed": False,
            "domain": norm,
            "code": "PLS-DNS-005",
            "reason": "Parent DS records still present or unverified; disable DNSSEC and wait at least one DS TTL first.",
            "max_ttl": int(ds_status.get("max_ttl") or 86400),
            "target_ns": norm_target,
        }
    return {
        "allowed": True,
        "domain": norm,
        "code": "OK",
        "before_ns": norm_before,
        "target_ns": norm_target,
    }


def reserve_attempt_marker(path: str | Path, payload: Mapping[str, Any]) -> Path:
    """Atomically reserve one submission marker so a timed-out POST is never replayed blindly."""
    marker = Path(path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    record = dict(payload)
    record.setdefault("reserved_at_unix", int(time.time()))
    with marker.open("x", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    return marker


def click_obstruction_check_js() -> str:
    """Return JS verifying `elementFromPoint` hits the target submit button (not `#mjp_cookie`)."""
    return (
        "(el) => {"
        "  const r = el.getBoundingClientRect();"
        "  const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
        "  return {ok: !!top && (top === el || el.contains(top)),"
        "          topTag: top ? top.tagName : null,"
        "          topId: top ? top.id : null,"
        "          topCls: top ? String(top.className || '') : null};"
        "}"
    )


def cookie_banner_dismiss_js(preferred_labels: Optional[Sequence[str]] = None) -> str:
    """Return JS clicking the least-permissive visible control inside `#mjp_cookie`."""
    labels = list(preferred_labels or ("tylko niezbędne", "odrzuć", "niezbędne", "zamknij"))
    return (
        "() => {"
        "  const root = document.querySelector('#mjp_cookie');"
        "  if (!root) return {found: false, clicked: null};"
        f"  const prefs = {json.dumps([s.lower() for s in labels], ensure_ascii=False)};"
        "  const nodes = [...root.querySelectorAll('button, a, input[type=button]')];"
        "  for (const kw of prefs) {"
        "    for (const el of nodes) {"
        "      const txt = ((el.tagName === 'INPUT' ? el.value : el.innerText) || '').trim().toLowerCase();"
        "      if (txt.includes(kw) && !txt.includes('kontakt') && !txt.includes('polityk')) {"
        "        el.click();"
        "        return {found: true, clicked: txt};"
        "      }"
        "    }"
        "  }"
        "  return {found: true, clicked: null};"
        "}"
    )
