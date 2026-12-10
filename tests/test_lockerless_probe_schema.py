"""A probe that needs a field the credential type does not define names the mismatch (085)."""

from __future__ import annotations

from cotutorial import runner


def _vault(*, fields: list[str], credential_type: str = "oauth_client") -> dict:
    return {
        "available": True,
        "entries": [
            {
                "name": "willman-integration",
                "fields": list(fields),
                "credential_type": credential_type,
                "origins": ["https://github.com"],
            }
        ],
    }


OAUTH_CLIENT_SCHEMA = {
    "oauth_client": {
        "required": ["client_id", "client_secret"],
        "optional": ["token", "url"],
    }
}


def test_unsupported_field_names_the_schema_mismatch(monkeypatch) -> None:
    monkeypatch.setattr(runner, "list_lockerless_metadata", lambda: _vault(fields=["client_id", "private_key"]))
    monkeypatch.setattr(runner, "lockerless_credential_types", lambda: OAUTH_CLIENT_SCHEMA)

    result = runner.execute_read_probe(
        {
            "type": "lockerless_entry_exists",
            "entry_name": "willman-integration",
            "required_fields": ["app_id", "private_key"],
        }
    )

    assert result["status"] == "failed"
    assert result["needs_human"] is True
    assert "does not support field(s) ['app_id']" in result["message"]
    assert "supported fields: ['client_id', 'client_secret', 'token', 'url']" in result["message"]
    assert "fix required_fields" in result["message"]


def test_supported_fields_pass(monkeypatch) -> None:
    monkeypatch.setattr(runner, "list_lockerless_metadata", lambda: _vault(fields=["client_id", "private_key"]))
    monkeypatch.setattr(runner, "lockerless_credential_types", lambda: OAUTH_CLIENT_SCHEMA)

    result = runner.execute_read_probe(
        {
            "type": "lockerless_entry_exists",
            "entry_name": "willman-integration",
            "required_fields": ["client_id"],
        }
    )

    assert result["status"] == "passed"


def test_missing_but_supported_field_keeps_the_plain_message(monkeypatch) -> None:
    monkeypatch.setattr(runner, "list_lockerless_metadata", lambda: _vault(fields=["client_id"]))
    monkeypatch.setattr(runner, "lockerless_credential_types", lambda: OAUTH_CLIENT_SCHEMA)

    result = runner.execute_read_probe(
        {
            "type": "lockerless_entry_exists",
            "entry_name": "willman-integration",
            "required_fields": ["client_id", "client_secret"],
        }
    )

    assert result["status"] == "failed"
    assert "missing fields: ['client_secret']" in result["message"]
    assert "credential_type 'oauth_client' supports" in result["message"]


def test_unknown_schema_degrades_to_the_plain_message(monkeypatch) -> None:
    monkeypatch.setattr(runner, "list_lockerless_metadata", lambda: _vault(fields=["client_id"]))
    monkeypatch.setattr(runner, "lockerless_credential_types", lambda: {})

    result = runner.execute_read_probe(
        {
            "type": "lockerless_entry_exists",
            "entry_name": "willman-integration",
            "required_fields": ["app_id"],
        }
    )

    assert result["status"] == "failed"
    assert result["message"] == "Lockerless entry 'willman-integration' missing fields: ['app_id']"
