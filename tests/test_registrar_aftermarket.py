"""Offline unit tests for cotutorial.registrar_aftermarket helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial.registrar_aftermarket import (
    aftermarket_dnssec_enable_url,
    aftermarket_dnssec_list_url,
    aftermarket_domain_list_url,
    aftermarket_host_list_url,
    aftermarket_ns_url,
    check_ns_cutover_allowed,
    click_obstruction_check_js,
    cookie_banner_dismiss_js,
    parse_domain_list_rows,
    reserve_attempt_marker,
)


def test_url_builders_and_validation() -> None:
    assert aftermarket_domain_list_url() == "https://www.aftermarket.pl/Domain/List/"
    assert aftermarket_ns_url("MikroUslugi.pl.") == "https://www.aftermarket.pl/Domain/NS/?domain=mikrouslugi.pl"
    assert aftermarket_dnssec_list_url("fabless.pl") == "https://www.aftermarket.pl/Domain/DNSSEC/List/?domain=fabless.pl"
    assert aftermarket_dnssec_enable_url("mikrouslugi.pl") == "https://www.aftermarket.pl/Domain/DNSSEC/Enable/?domain=mikrouslugi.pl"
    assert aftermarket_host_list_url("fabless.pl") == "https://www.aftermarket.pl/Domain/Host/List/?domain=fabless.pl"
    with pytest.raises(ValueError):
        aftermarket_ns_url("*.example.pl")


def test_parse_domain_list_rows_includes_idn_and_filters_ns() -> None:
    rows = [
        {"tds": ["", "mikrouslugi.pl", "2027-12-29 12:41:02", "ns1.aftermarket.pl, ns2.aftermarket.pl"]},
        {"tds": ["wdrożenie.pl", "2027-11-02 20:51:54", "ns1.aftermarket.pl, ns2.aftermarket.pl"]},
        {"tds": ["aftermarket.pl", "2030-01-01", "ns1.aftermarket.pl"]},
        {"tds": ["apollo.ns.cloudflare.com", "2030-01-01", ""]},
        {"tds": ["mikrouslugi.pl", "2027-12-29 12:41:02", "ns1.aftermarket.pl, ns2.aftermarket.pl"]},
    ]
    parsed = parse_domain_list_rows(rows)
    assert [item["domain"] for item in parsed] == ["mikrouslugi.pl", "wdrożenie.pl"]


def test_check_ns_cutover_allowed_enforces_pls_dns_005() -> None:
    blocked = check_ns_cutover_allowed(
        "mikrouslugi.pl",
        ["ns1.aftermarket.pl", "ns2.aftermarket.pl"],
        ["apollo.ns.cloudflare.com", "rita.ns.cloudflare.com"],
        {"has_ds": True, "safe_to_delegate": False, "max_ttl": 86400},
    )
    assert blocked["allowed"] is False
    assert blocked["code"] == "PLS-DNS-005"

    allowed = check_ns_cutover_allowed(
        "fabless.pl",
        ["ns1.aftermarket.pl", "ns2.aftermarket.pl"],
        ["apollo.ns.cloudflare.com", "rita.ns.cloudflare.com"],
        {"has_ds": False, "safe_to_delegate": True, "max_ttl": 0},
    )
    assert allowed["allowed"] is True
    assert allowed["code"] == "OK"

    noop = check_ns_cutover_allowed(
        "fabless.pl",
        ["apollo.ns.cloudflare.com", "rita.ns.cloudflare.com"],
        ["rita.ns.cloudflare.com", "apollo.ns.cloudflare.com"],
        {"has_ds": False, "safe_to_delegate": True},
    )
    assert noop["allowed"] is False
    assert noop["code"] == "PLS-DNS-ALREADY-SET"


def test_reserve_attempt_marker_and_js_helpers(tmp_path: Path) -> None:
    marker = tmp_path / "attempts" / "fabless.attempt.json"
    reserve_attempt_marker(marker, {"domain": "fabless.pl", "action": "ns"})
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["domain"] == "fabless.pl"
    assert isinstance(data["reserved_at_unix"], int)
    with pytest.raises(FileExistsError):
        reserve_attempt_marker(marker, {"domain": "fabless.pl", "action": "ns"})
    assert "elementFromPoint" in click_obstruction_check_js()
    assert "#mjp_cookie" in cookie_banner_dismiss_js()
    assert "tylko niezbędne" in cookie_banner_dismiss_js()
