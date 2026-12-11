"""The env file importer plans without writing, never overwrites and never exposes a value (ticket-092).

Every credential in this file is a placeholder that says so; none of them would unlock anything.
"""

from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

import pytest

from cotutorial import cli
from cotutorial.env_to_lockerless import (
    default_entry_name,
    import_env_to_lockerless,
    parse_env_text,
    parse_name_map,
)

KEY_PLACEHOLDER = "test-openai-key-0123456789abcdef"
OTHER_PLACEHOLDER = "test-github-token-abcdefghijklmnopqrstuvwxyz"
LOGIN_PLACEHOLDER = "test-password-abcdefgh"
HOST = "https://svc.example"

ENV_TEXT = f"""# a comment, then a blank line

export OPENAI_API_KEY="{KEY_PLACEHOLDER}"
GITHUB_TOKEN={OTHER_PLACEHOLDER}
EMPTY_TOKEN=
PRIVATE_KEY_FILE=/home/me/keys/app.pem
TOKEN_URL=https://auth.example/token
DATABASE_URL=postgres://user:{KEY_PLACEHOLDER}@db.example.com/app
AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
APP_NAME=svc-abcdefghijklmnopqrstuvwxyz
SIGNING_KEY=${{SIGNING_KEY_FROM_CI}}
CLIENT_SECRET=live-${{OTHER_TOKEN}}
SSH_KEY="line one of a block line two"
API_TOKEN=short
DB_PASSWORD={LOGIN_PLACEHOLDER}
1BAD_KEY=value
DUPLICATE_TOKEN=abcdefghijklmnopqrstuvwxyz012345
DUPLICATE_TOKEN=ABCDEFGHIJKLMNOPQRSTUVWXYZ012345
"""

EXPECTED_REASONS = [
    ("EMPTY_TOKEN", "placeholder or empty value"),
    ("SIGNING_KEY", "placeholder or empty value"),
    ("CLIENT_SECRET", "references another variable"),
    ("SSH_KEY", "contains whitespace (a comment, prose or a multiline block)"),
    ("API_TOKEN", "shorter than 8 characters"),
    ("DB_PASSWORD", "a password entry needs --username"),
    ("1BAD_KEY", "line is not KEY=VALUE"),
    ("DUPLICATE_TOKEN", "key appears more than once in the file"),
    # A word that names configuration ends the key: the value is an id, a path or a URL, not the secret.
    ("PRIVATE_KEY_FILE", "key does not name a secret"),
    ("TOKEN_URL", "key does not name a secret"),
    ("DATABASE_URL", "key does not name a secret"),
    ("AWS_ACCESS_KEY_ID", "key does not name a secret"),
    ("APP_NAME", "key does not name a secret"),
]


class _FakeVault:
    """Stands in for `lockerless list` and `lockerless put`, and keeps what reached stdin."""

    def __init__(self, existing=(), refuse=()) -> None:
        self.existing = set(existing)
        self.refuse = set(refuse)
        self.puts: list[tuple[list[str], str]] = []
        self.lists = 0

    def __call__(self, cmd, **kwargs):
        if cmd[1] == "list":
            self.lists += 1
            names = [{"name": name} for name in sorted(self.existing)]
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"ok": True, "secrets": names}), stderr="")
        assert cmd[1] == "put", cmd
        name = cmd[cmd.index("--name") + 1]
        value = kwargs.get("input", "")
        self.puts.append((list(cmd), value))
        if name in self.refuse:
            # The worst case: the vault's own error echoes what it was given.
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=f"vault refused {name}: {value}")
        self.existing.add(name)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}', stderr="")


def _env_file(tmp_path, text: str = ENV_TEXT):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def _reasons(result) -> dict:
    return {entry["key"]: entry["reason"] for entry in result["entries"]}


def test_the_default_is_a_plan_and_nothing_is_written(tmp_path) -> None:
    env = _env_file(tmp_path)
    vault = _FakeVault()
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        result = import_env_to_lockerless(str(env), host=HOST)

    assert result["schema"] == "cotutorial.env-to-lockerless/v1"
    assert result["status"] == "dry_run" and result["mode"] == "plan"
    assert result["host"] == HOST and result["host_source"] == "argument"
    assert result["would_import"] == 2 and vault.puts == [] and vault.lists == 1
    assert result["source_file_removed_by_importer"] is False
    dumped = json.dumps(result)
    assert KEY_PLACEHOLDER not in dumped and OTHER_PLACEHOLDER not in dumped
    planned = {entry["key"]: entry for entry in result["entries"] if entry["decision"] == "import"}
    assert set(planned) == {"OPENAI_API_KEY", "GITHUB_TOKEN"}
    assert planned["OPENAI_API_KEY"] == {
        "line": 3,
        "key": "OPENAI_API_KEY",
        "decision": "import",
        "reason": "",
        "entry_name": "svc-openai-api-key",
        "credential_type": "api_token",
        "value_length": len(KEY_PLACEHOLDER),
    }


def test_every_line_that_is_not_imported_names_its_reason(tmp_path) -> None:
    env = _env_file(tmp_path)
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", _FakeVault()):
        result = import_env_to_lockerless(str(env), host=HOST)

    # Only the lines that stay behind carry a reason; the two planned ones carry a name instead.
    assert {key: reason for key, reason in _reasons(result).items() if reason} == dict(EXPECTED_REASONS)


def test_an_existing_entry_is_never_overwritten(tmp_path) -> None:
    env = _env_file(tmp_path)
    vault = _FakeVault(existing={"svc-openai-api-key"})
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        result = import_env_to_lockerless(str(env), host=HOST, apply=True)

    decisions = {entry["key"]: entry["decision"] for entry in result["entries"]}
    assert decisions["OPENAI_API_KEY"] == "exists" and decisions["GITHUB_TOKEN"] == "stored"
    assert result["status"] == "applied" and result["imported"] == 1 and result["already_present"] == 1
    assert [cmd[cmd.index("--name") + 1] for cmd, _value in vault.puts] == ["svc-github-token"]


def test_apply_sends_each_value_on_stdin_and_never_as_an_argument(tmp_path) -> None:
    env = _env_file(tmp_path)
    before = env.read_text(encoding="utf-8")
    vault = _FakeVault()
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        result = import_env_to_lockerless(str(env), host=HOST, apply=True)

    assert result["status"] == "applied" and result["imported"] == 2 and result["failed"] == 0
    assert result["would_import"] == 0
    assert sorted(value for _cmd, value in vault.puts) == sorted([KEY_PLACEHOLDER, OTHER_PLACEHOLDER])
    for cmd, value in vault.puts:
        assert value not in " ".join(cmd)
        assert cmd[:2] == ["/usr/bin/lockerless", "put"]
        assert "--password-stdin" in cmd and "--sensitive" in cmd
        assert cmd[cmd.index("--type") + 1] == "api_token"
        assert cmd[cmd.index("--host") + 1] == HOST
    assert KEY_PLACEHOLDER not in json.dumps(result) and OTHER_PLACEHOLDER not in json.dumps(result)
    # The importer leaves the file exactly as it found it.
    assert env.read_text(encoding="utf-8") == before


def test_no_host_blocks_even_a_plan_and_the_environment_can_supply_it(tmp_path) -> None:
    env = _env_file(tmp_path)
    vault = _FakeVault()
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        blocked = import_env_to_lockerless(str(env), environ={})
        blocked_apply = import_env_to_lockerless(str(env), apply=True, environ={})
        # Without a host the names would differ from the ones a later apply writes, so there is
        # no plan at all and the vault is not even asked.
        assert blocked["status"] == "blocked" and blocked["blocked_reason"] == "no_host"
        assert "LOCKERLESS_HOST" in blocked["hint"] and blocked["entries"] == []
        assert blocked_apply["status"] == "blocked"
        assert vault.lists == 0 and vault.puts == []

        from_environment = import_env_to_lockerless(str(env), environ={"LOCKERLESS_HOST": HOST})
        argument_wins = import_env_to_lockerless(
            str(env), host=HOST, environ={"LOCKERLESS_HOST": "https://other.example"}
        )

    assert vault.lists == 2 and vault.puts == []
    assert from_environment["host"] == HOST and from_environment["host_source"] == "environment"
    assert from_environment["would_import"] == 2
    assert argument_wins["host"] == HOST and argument_wins["host_source"] == "argument"


def test_a_refused_entry_fails_the_run_without_echoing_the_value(tmp_path) -> None:
    env = _env_file(tmp_path)
    vault = _FakeVault(refuse={"svc-github-token"})
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        result = import_env_to_lockerless(str(env), host=HOST, apply=True)

    assert result["status"] == "failed" and result["imported"] == 1 and result["failed"] == 1
    refused = next(entry for entry in result["entries"] if entry["key"] == "GITHUB_TOKEN")
    detail = refused["detail"]
    assert refused["decision"] == "refused" and "vault refused svc-github-token" in detail
    assert OTHER_PLACEHOLDER not in json.dumps(result)
    assert any("refused by Lockerless" in warning for warning in result["warnings"])


def test_a_password_entry_is_stored_with_its_login(tmp_path) -> None:
    env = _env_file(tmp_path, f"DB_PASSWORD={LOGIN_PLACEHOLDER}\n")
    vault = _FakeVault()
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        without = import_env_to_lockerless(str(env), host=HOST)
        with_login = import_env_to_lockerless(str(env), host=HOST, apply=True, username="svc")

    assert without["would_import"] == 0
    assert _reasons(without) == dict([EXPECTED_REASONS[5]])
    assert with_login["imported"] == 1
    cmd, value = vault.puts[0]
    kind = cmd[cmd.index("--type") + 1]
    login = cmd[cmd.index("--username") + 1]
    entry_name = cmd[cmd.index("--name") + 1]
    assert kind == "login_password" and login == "svc"
    assert entry_name == "svc-db-password" and value == LOGIN_PLACEHOLDER


def test_entry_names_follow_the_vault_rule_and_a_map_entry_wins(tmp_path) -> None:
    assert default_entry_name("OPENAI_API_KEY", "https://api.openai.com/v1") == "api-openai-api-key"
    assert default_entry_name("K", "https://127.0.0.1:6643") == "127.0.0.1-k"
    assert default_entry_name("OPENAI_API_KEY") == "env-openai-api-key"
    long_name = default_entry_name("K_" * 100, HOST)
    # Cut to the vault's limit, and never left ending on the dash the cut produced.
    assert len(long_name) < 160 and long_name == long_name.rstrip("-")
    assert parse_name_map(["A_KEY=my.entry:1"]) == {"A_KEY": "my.entry:1"}
    for bad in ("NOEQUALS", "A_KEY=bad name", "A_KEY=slash/name"):
        with pytest.raises(ValueError, match="KEY=ENTRY|Lockerless name"):
            parse_name_map([bad])

    env = _env_file(tmp_path, f"GITHUB_TOKEN={OTHER_PLACEHOLDER}\n")
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", _FakeVault()):
        mapped = import_env_to_lockerless(str(env), host=HOST, name_map={"GITHUB_TOKEN": "my-github"})

    assert [entry["entry_name"] for entry in mapped["entries"]] == ["my-github"]


def test_an_http_origin_is_refused_unless_it_is_loopback(tmp_path) -> None:
    env = _env_file(tmp_path, f"OPENAI_API_KEY={KEY_PLACEHOLDER}\n")
    with pytest.raises(ValueError, match="HTTPS"):
        import_env_to_lockerless(str(env), host="http://svc.example")

    vault = _FakeVault()
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", vault):
        loopback = import_env_to_lockerless(str(env), host="http://127.0.0.1:6641", apply=True)

    cmd, _value = vault.puts[0]
    assert cmd[cmd.index("--host") + 1] == "http://127.0.0.1:6641"
    assert cmd[cmd.index("--name") + 1] == "127.0.0.1-openai-api-key"
    # Observed on the local vault: an http loopback host is recorded as an https origin.
    assert any("https origin" in warning for warning in loopback["warnings"])


def test_a_real_process_receives_the_value_on_stdin_only(tmp_path) -> None:
    fake = tmp_path / "lockerless"
    fake.write_text(
        "\n".join(["#!/bin/sh", "echo \"$*\" >> \"$0.log\"", "cat >> \"$0.log\"", "echo '{\"ok\": true}'", ""]),
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = _env_file(tmp_path, f"OPENAI_API_KEY={KEY_PLACEHOLDER}\n")

    # No mock: this is a real child process, as it will be in use. Like the rest of the suite it
    # runs where the suite runs, on a POSIX host with the kernel built in tree.
    result = import_env_to_lockerless(str(env), host=HOST, apply=True, lockerless_bin=str(fake), existing_names=())

    argv_line, stdin_line = (tmp_path / "lockerless.log").read_text(encoding="utf-8").splitlines()
    assert argv_line == f"put --name svc-openai-api-key --type api_token --password-stdin --sensitive --host {HOST}"
    assert stdin_line == KEY_PLACEHOLDER and KEY_PLACEHOLDER not in argv_line
    assert result["status"] == "applied" and result["imported"] == 1


def test_the_cli_reports_a_plan_without_the_secret_and_fails_closed(tmp_path, capsys, monkeypatch) -> None:
    env = _env_file(tmp_path, f"OPENAI_API_KEY={KEY_PLACEHOLDER}\nAPP_NAME=svc\n")
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", _FakeVault()):
        assert cli.main(["twinerd", "env-to-lockerless", str(env), "--host", HOST, "--json"]) == 0
        out = capsys.readouterr().out
        assert json.loads(out)["would_import"] == 1 and KEY_PLACEHOLDER not in out

        assert cli.main(["twinerd", "env-to-lockerless", str(env), "--host", HOST]) == 0
        text = capsys.readouterr().out
        assert "would   svc-openai-api-key  OPENAI_API_KEY" in text and "Nothing was written" in text
        assert KEY_PLACEHOLDER not in text

        assert cli.main(["twinerd", "env-to-lockerless", str(env), "--host", HOST, "--map", "NOPE", "--json"]) == 2
        assert "KEY=ENTRY" in capsys.readouterr().out

        absent = str(tmp_path / "absent.env")
        assert cli.main(["twinerd", "env-to-lockerless", absent, "--host", HOST, "--json"]) == 2
        assert "env file not found" in capsys.readouterr().out

    refusing = _FakeVault(refuse={"svc-openai-api-key"})
    with patch("shutil.which", return_value="/usr/bin/lockerless"), patch("subprocess.run", refusing):
        assert cli.main(["twinerd", "env-to-lockerless", str(env), "--host", HOST, "--apply", "--json"]) == 1
        failed = capsys.readouterr()
    assert json.loads(failed.out)["status"] == "failed" and KEY_PLACEHOLDER not in failed.out
    # stdout is the document; the reason for the exit code is on stderr, where a failing probe shows it.
    assert "refused by Lockerless" in failed.err

    # No mock at all: without a host nothing reaches the vault, whatever this machine has installed.
    monkeypatch.delenv("LOCKERLESS_HOST", raising=False)
    assert cli.main(["twinerd", "env-to-lockerless", str(env), "--apply", "--json"]) == 2
    blocked = capsys.readouterr()
    assert json.loads(blocked.out)["status"] == "blocked"
    assert KEY_PLACEHOLDER not in blocked.out and "LOCKERLESS_HOST" in blocked.err
