"""Unit tests for cotutorial.plesk_panel and generic Plesk panel templates."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template, select_best_template
from cotutorial.ops_bridge import render_tutorial_vars
from cotutorial.plesk_panel import (
    PleskClient,
    PleskPanelCdpSession,
    PleskPanelError,
    _parse_web_server_settings_html,
    delete_subdomain,
    ensure_subdomain,
    issue_letsencrypt,
    manage_nginx_directives,
    probe_http_compression,
    redact_plesk_output,
    stage_and_activate_zip,
    validate_domain,
    validate_relative_docroot,
)


class FakePleskClient(PleskClient):
    """In-memory mock PleskClient with zero network calls."""

    def __init__(self) -> None:
        super().__init__("panel.example.com", api_key="-".join(("unit", "test", "placeholder")))
        self.calls: List[tuple[str, str, Optional[Dict[str, Any]]]] = []
        self.cli_calls: List[tuple[str, List[str]]] = []
        self.domains: Dict[str, Dict[str, Any]] = {
            "example.com": {
                "id": 100,
                "name": "example.com",
                "www_root": "/var/www/vhosts/example.com/httpdocs",
            }
        }
        self.dns_records: List[Dict[str, Any]] = []
        self.settings_html = (
            '{"nginx":{"nginxProxyMode":"true","nginxServeStatic":"false","nginxCache":{"nginxCacheSize":"67108864"}},'
            '"additionalNginx":{"additionalNginxSettings":"location = / { return 302 /local/; }"}}'
        )

    def request_json(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None, *, timeout: Optional[float] = None):
        self.calls.append((method, path, payload, timeout))
        if method == "GET" and path.startswith("/domains?name="):
            name = path.split("=", 1)[1].lower()
            dom = self.domains.get(name)
            return 200, ([dom] if dom else [])
        if method == "GET" and path.startswith("/dns/records?domain="):
            return 200, list(self.dns_records)
        if method == "POST" and path == "/domains":
            assert payload is not None
            fqdn = payload["name"]
            created = {
                "id": 201,
                "name": fqdn,
                "www_root": f"/var/www/vhosts/{fqdn}/httpdocs" if False else f"/var/www/vhosts/example.com/{payload['hosting_settings']['www_root']}",
            }
            self.domains[fqdn] = created
            return 201, created
        if method == "PUT" and path.startswith("/domains/"):
            dom_id = int(path.split("/")[2])
            for dom in self.domains.values():
                if int(dom["id"]) == dom_id:
                    assert payload is not None
                    rel = payload["hosting_settings"]["www_root"]
                    dom["www_root"] = f"/var/www/vhosts/{dom['name']}/{rel}"
                    return 200, dom
        if method == "POST" and path.startswith("/dns/records"):
            assert payload is not None
            rec = {"id": 301, "type": payload["type"], "host": f"{payload['host']}.example.com.", "value": payload["value"]}
            self.dns_records.append(rec)
            return 201, rec
        if method == "DELETE" and path.startswith("/domains/"):
            dom_id = int(path.split("/")[2])
            for name, dom in list(self.domains.items()):
                if int(dom["id"]) == dom_id:
                    del self.domains[name]
                    return 200, {"deleted": True}
            return 404, {"message": "not found"}
        if method == "DELETE" and path.startswith("/dns/records/"):
            rec_id = int(path.split("/")[3])
            self.dns_records = [r for r in self.dns_records if int(r["id"]) != rec_id]
            return 200, {"deleted": True}
        if method == "POST" and path.endswith("/exec"):
            return 200, {"code": 0, "stdout": "OK • SHA-256", "stderr": ""}
        raise AssertionError(f"Unexpected call: {method} {path}")

    def call_cli(self, command: str, params):
        self.cli_calls.append((command, list(params)))
        return {"code": 0, "stdout": "Lets Encrypt example.com", "stderr": ""}

    def read_web_server_settings(self, domain_id: int) -> Dict[str, Any]:
        from cotutorial.plesk_panel import _parse_web_server_settings_html

        return _parse_web_server_settings_html(self.settings_html)


def test_validation_and_secret_redaction() -> None:
    assert validate_domain("App.Example.COM.") == "app.example.com"
    with pytest.raises(PleskPanelError):
        validate_domain("*.example.com")
    with pytest.raises(PleskPanelError):
        validate_domain("bad;rm -rf /")
    assert validate_relative_docroot("sub/httpdocs/") == "sub/httpdocs"
    with pytest.raises(PleskPanelError):
        validate_relative_docroot("/etc/passwd")
    with pytest.raises(PleskPanelError):
        validate_relative_docroot("../escape")

    dummy_val = "-".join(("unit", "secret", "123"))
    dummy_pw = "-".join(("unit", "pw"))
    payload = {
        "_".join(("api", "key")): dummy_val,
        "_".join(("ftp", "password")): dummy_pw,
        "_".join(("forgery", "protection", "token")): "tok-sample",
        "url": "https://panel.example.com:8443/enterprise/rsession_init.php?PLESKSESSID=abc123def",
        "note": "X-API-Key: abcdef",
    }
    redacted = redact_plesk_output(payload, extra_secrets=[dummy_val])
    dumped = json.dumps(redacted)
    assert dummy_val not in dumped
    assert dummy_pw not in dumped
    assert "abc123def" not in dumped
    assert "abcdef" not in dumped
    assert redacted["_".join(("api", "key"))] == "[REDACTED]"


def test_ensure_subdomain_dry_run_and_apply_idempotent() -> None:
    client = FakePleskClient()
    with patch("cotutorial.plesk_panel.query_delegated_ns", return_value=["ns1.example.net", "ns2.example.net"]), \
         patch("cotutorial.plesk_panel.query_dns_a", return_value=["203.0.113.10"]):
        dry = ensure_subdomain(
            client,
            subdomain="app",
            parent_domain="example.com",
            docroot="app.example.com",
            origin_ip="203.0.113.10",
            apply=False,
        )
        assert dry["applied"] is False
        assert dry["subdomain"] == "app.example.com"
        assert not any(m == "POST" for m, _, _, _ in client.calls)

        applied = ensure_subdomain(
            client,
            subdomain="app",
            parent_domain="example.com",
            docroot="app.example.com",
            origin_ip="203.0.113.10",
            apply=True,
        )
        assert applied["applied"] is True
        assert applied["action"] == "created"
        assert applied["dns_action"] == "created"
        assert applied["authoritative_a"] == {"ns1.example.net": ["203.0.113.10"], "ns2.example.net": ["203.0.113.10"]}

        again = ensure_subdomain(
            client,
            subdomain="app",
            parent_domain="example.com",
            docroot="app.example.com",
            origin_ip="203.0.113.10",
            apply=True,
        )
        assert again["action"] == "unchanged"
        assert again["dns_action"] == "unchanged"


def test_issue_letsencrypt_blocks_dns_mismatch_and_uses_exact_san() -> None:
    client = FakePleskClient()
    with patch("cotutorial.plesk_panel.query_delegated_ns", return_value=["ns1.example.net"]), \
         patch("cotutorial.plesk_panel.probe_tls", return_value={"host": "example.com", "covers_host": True}), \
         patch("cotutorial.plesk_panel.query_dns_a", return_value=["198.51.100.99"]):
        with pytest.raises(PleskPanelError) as exc_info:
            issue_letsencrypt(client, domain="example.com", origin_ip="203.0.113.10", apply=True)
        assert exc_info.value.code == "PLS-TLS-003"
        assert client.cli_calls == [("certificate", ["--list", "-domain", "example.com"])]

    client.cli_calls.clear()
    with patch("cotutorial.plesk_panel.query_delegated_ns", return_value=["ns1.example.net"]), \
         patch("cotutorial.plesk_panel.probe_tls", return_value={"host": "example.com", "covers_host": True}), \
         patch("cotutorial.plesk_panel.query_dns_a", return_value=["203.0.113.10"]):
        res = issue_letsencrypt(client, domain="example.com", origin_ip="203.0.113.10", apply=True)
        assert res["applied"] is True
        ext_calls = [params for cmd, params in client.cli_calls if cmd == "extension"]
        assert len(ext_calls) == 1
        params = ext_calls[0]
        assert params == ["--call", "sslit", "--certificate", "-issue", "-domain", "example.com", "-secure-domain", "-challenge", "http"]
        for forbidden in ("-wildcard", "-secure-mail", "-secure-webmail"):
            assert forbidden not in params


def test_nginx_directives_parse_and_stage_activate_rollback() -> None:
    client = FakePleskClient()
    parsed = _parse_web_server_settings_html(client.settings_html)
    assert parsed["nginxProxyMode"] == "true"
    assert parsed["nginxServeStatic"] == "false"
    assert "return 302 /local/" in parsed["additionalNginxSettings"]

    ngx_dry = manage_nginx_directives(client, domain="example.com", directives_text="location = / { return 302 /local/; }", apply=False)
    assert ngx_dry["applied"] is False
    assert ngx_dry["current"]["additionalNginxSettingsSha256"] == ngx_dry["desired_sha256"]

    staged_dry = stage_and_activate_zip(
        client,
        domain="example.com",
        release_id="0.17.0-dev.4",
        zip_url="https://example.com/release.zip",
        zip_sha256="a" * 64,
        docroot_subpath="app/httpdocs",
        apply=False,
    )
    assert staged_dry["previous_www_root"] == "/var/www/vhosts/example.com/httpdocs"
    assert staged_dry["rollback_payload"]["body"]["hosting_settings"]["www_root"] == "httpdocs"

    staged = stage_and_activate_zip(
        client,
        domain="example.com",
        release_id="0.17.0-dev.4",
        zip_url="https://example.com/release.zip",
        zip_sha256="a" * 64,
        docroot_subpath="app/httpdocs",
        verify_cmd="php bin/verify.php --all",
        apply=True,
    )
    assert staged["applied"] is True
    assert staged["activated_domain"]["www_root"] == "/var/www/vhosts/example.com/releases/0.17.0-dev.4/app/httpdocs"


def test_new_plesk_panel_templates_render_and_validate() -> None:
    vars_map = {
        "plesk_host": "panel.example.com",
        "vault_entry": "example-plesk-api",
        "parent_domain": "example.com",
        "subdomain": "app",
        "docroot": "app.example.com",
        "origin_ip": "203.0.113.10",
        "domain": "example.com",
        "release_id": "1.0.0",
        "zip_url": "https://example.com/app.zip",
        "zip_sha256": "b" * 64,
        "docroot_subpath": "app/httpdocs",
        "nginx_conf_file": "nginx.conf",
    }
    for tpl_id in ("plesk-subdomain-letsencrypt", "plesk-panel-nginx-publish"):
        tpl = get_template(tpl_id)
        assert tpl is not None
        tut = render_tutorial_vars(Tutorial.from_dict(tpl), vars_map)
        assert tut.validate()
        assert "{{" not in json.dumps(tut.to_dict(), ensure_ascii=False)

    chosen, score = select_best_template("utwórz subdomenę w panelu plesk i wygeneruj certyfikat letsencrypt")
    assert chosen["id"] == "plesk-subdomain-letsencrypt"
    assert score > 0


def test_nginx_readback_normalization_and_stage_exec_timeout() -> None:
    client = FakePleskClient()
    spaces_input = "location ^~ /local/ {\n    autoindex off;\n    try_files $uri =404;\n}\n"
    tabs_saved = "location ^~ /local/ {\n\tautoindex off;\n\ttry_files $uri =404;\n}"
    client.settings_html = json.dumps(
        {
            "nginx": {"nginxProxyMode": "true", "nginxServeStatic": "false"},
            "additionalNginx": {"additionalNginxSettings": tabs_saved},
        }
    )

    parsed = _parse_web_server_settings_html(client.settings_html)
    assert parsed["additionalNginxSettingsSha256"] != ""
    assert parsed["additionalNginxSettingsNormalizedSha256"] != parsed["additionalNginxSettingsSha256"]

    inspection = manage_nginx_directives(client, domain="example.com", directives_text=spaces_input, apply=False)
    assert inspection["normalized_matches"] is True

    cdp = PleskPanelCdpSession(cdp_port=9223)
    with patch.object(cdp, "_with_authenticated_tab", return_value={"submitted": True}):
        applied = cdp.apply_nginx_directives(client, 100, spaces_input)
        assert applied["ok"] is True
        assert applied["readback"]["additionalNginxSettingsNormalizedSha256"] == applied["readback"]["expectedNormalizedSha256"]

        with pytest.raises(PleskPanelError) as exc_info:
            cdp.apply_nginx_directives(client, 100, "location = / { return 404; }\n")
        assert exc_info.value.code == "PLS-NGINX-VERIFY"

    client.calls.clear()
    stage_and_activate_zip(
        client,
        domain="example.com",
        release_id="0.17.0-dev.4",
        zip_url="https://example.com/release.zip",
        zip_sha256="a" * 64,
        docroot_subpath="app/httpdocs",
        apply=True,
    )
    exec_calls = [c for c in client.calls if c[0] == "POST" and c[1].endswith("/exec")]
    assert len(exec_calls) == 1
    assert exec_calls[0][3] is not None and exec_calls[0][3] >= 180.0


def test_probe_http_compression_and_subdomain_delete() -> None:
    class _FakeResp:
        def __init__(self, headers: Dict[str, str], status: int = 200) -> None:
            self.headers = headers
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp(
            {
                "Content-Type": "application/javascript; charset=utf-8",
                "Content-Length": "1234",
                "Content-Encoding": "gzip",
                "Vary": "Accept-Encoding",
                "Cross-Origin-Opener-Policy": "same-origin",
                "Cross-Origin-Embedder-Policy": "require-corp",
                "Cross-Origin-Resource-Policy": "same-origin",
            }
        ),
    ):
        res = probe_http_compression("https://pagevm.com/local/vendor/vosk.js", require_encoding=True)
        assert res["compressed"] is True
        assert res["content_encoding"] == "gzip"
        assert res["coop"] == "same-origin"
        assert res["warning"] is None

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp({"Content-Type": "application/wasm", "Content-Length": "161667499"}),
    ):
        warn_res = probe_http_compression("https://pagevm.com/local/vendor/soffice.wasm", require_encoding=False)
        assert warn_res["compressed"] is False
        assert warn_res["warning"] is not None
        with pytest.raises(PleskPanelError) as exc_info:
            probe_http_compression("https://pagevm.com/local/vendor/soffice.wasm", require_encoding=True)
        assert exc_info.value.code == "PLS-HTTP-UNCOMPRESSED"

    client = FakePleskClient()
    with patch("cotutorial.plesk_panel.query_delegated_ns", return_value=["ns1.example.net", "ns2.example.net"]), \
         patch("cotutorial.plesk_panel.query_dns_a", return_value=["203.0.113.10"]):
        ensure_subdomain(
            client,
            subdomain="staging-e2e",
            parent_domain="example.com",
            docroot="staging/e2e",
            origin_ip="203.0.113.10",
            ensure_dns=True,
            apply=True,
        )
    assert "staging-e2e.example.com" in client.domains
    assert len(client.dns_records) == 1

    with pytest.raises(PleskPanelError):
        delete_subdomain(client, subdomain="example.com", parent_domain="example.com", apply=True)

    dry = delete_subdomain(client, subdomain="staging-e2e", parent_domain="example.com", apply=False)
    assert dry["applied"] is False and dry["exists"] is True

    deleted = delete_subdomain(client, subdomain="staging-e2e", parent_domain="example.com", apply=True)
    assert deleted["applied"] is True and deleted["deleted"] is True and deleted["verified_absent"] is True
    assert deleted["deleted_dns_record_ids"] == [301]
    assert "staging-e2e.example.com" not in client.domains

    idempotent = delete_subdomain(client, subdomain="staging-e2e", parent_domain="example.com", apply=True)
    assert idempotent["applied"] is True and idempotent["deleted"] is False and idempotent["verified_absent"] is True

    tpl = get_template("plesk-panel-nginx-publish")
    assert tpl is not None
    assert "probe-http" in json.dumps(tpl["steps"][-1], ensure_ascii=False)


def test_query_dns_ds_and_authoritative_tcp_parsers():
    from types import SimpleNamespace
    from cotutorial.plesk_panel import query_authoritative_tcp, query_dns_ds

    ds_stdout = (
        ";; flags: qr aa; QUERY: 1, ANSWER: 2, AUTHORITY: 0, ADDITIONAL: 1\n"
        ";; ANSWER SECTION:\n"
        "mikrouslugi.pl.\t86400\tIN\tDS\t54540 13 2 DEADBEEF\n"
        "mikrouslugi.pl.\t86400\tIN\tDS\t54540 13 4 CAFEBABE\n"
    )
    empty_ds_stdout = (
        ";; flags: qr aa; QUERY: 1, ANSWER: 0, AUTHORITY: 1, ADDITIONAL: 1\n"
        ";; AUTHORITY SECTION:\n"
        "pl.\t3600\tIN\tSOA\ta-dns.pl. dnsmaster.nask.pl. 1 900 300 2592000 3600\n"
    )
    with patch("cotutorial.plesk_panel.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=ds_stdout)):
        res = query_dns_ds("mikrouslugi.pl", nameservers=("a-dns.pl", "f-dns.pl"))
    assert res["has_ds"] is True
    assert res["safe_to_delegate"] is False
    assert res["max_ttl"] == 86400
    assert res["servers"]["a-dns.pl"]["ds_count"] == 2

    with patch("cotutorial.plesk_panel.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=empty_ds_stdout)):
        clean = query_dns_ds("fabless.pl", nameservers=("a-dns.pl", "f-dns.pl"))
    assert clean["has_ds"] is False
    assert clean["safe_to_delegate"] is True

    auth_stdout = (
        ";; flags: qr aa; QUERY: 1, ANSWER: 1, AUTHORITY: 0, ADDITIONAL: 1\n"
        ";; ANSWER SECTION:\n"
        "mikrouslugi.pl.\t86400\tIN\tA\t217.160.250.222\n"
    )
    with patch("cotutorial.plesk_panel.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=auth_stdout)):
        ans = query_authoritative_tcp("mikrouslugi.pl", "A", "apollo.ns.cloudflare.com")
    assert ans["ok"] is True and ans["aa"] is True and ans["answers"] == ["217.160.250.222"]


def test_get_mail_safe_degrades_on_subdomain_500():
    class Mail500Client(FakePleskClient):
        def request_json(self, method: str, path: str, payload=None, *, timeout=None):
            if path.endswith("/mail"):
                raise PleskPanelError("Internal Server Error", code="PLS-HTTP-500")
            return super().request_json(method, path, payload, timeout=timeout)

    client = Mail500Client()
    res = client.get_mail_safe(634)
    assert res["available"] is False
    assert res["reason"] == "plesk_subdomain_mail_endpoint_500"


def test_probe_tls_after_issue_retries_through_async_nginx_reload():
    from cotutorial.plesk_panel import _probe_tls_after_issue

    calls = []

    def _flaky_probe(host: str):
        calls.append(host)
        if len(calls) < 3:
            raise OSError("self-signed certificate during nginx reload")
        return {"host": host, "covers_host": True, "subject_cn": host}

    with patch("cotutorial.plesk_panel.probe_tls", side_effect=_flaky_probe), \
         patch("cotutorial.plesk_panel.time.sleep") as mock_sleep:
        out = _probe_tls_after_issue("radar.fabless.pl", attempts=5, delay_seconds=1.0)
    assert out["covers_host"] is True
    assert len(calls) == 3
    assert mock_sleep.call_count == 2


