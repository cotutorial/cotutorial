"""Move the secrets of an env file into Lockerless: plan first, write only on request.

The command exists so that a secret stops being a file on disk and becomes a leased
Lockerless entry. Every rule here fails closed:

* nothing is written without ``--apply``;
* nothing is planned without a host, because the entry names and the origin that may
  later lease them both depend on it;
* a line is imported only when its key names a secret and its value passes every
  placeholder, whitespace, reference, path, numeric and length check;
* an entry that already exists is never overwritten;
* a value reaches ``lockerless put`` on standard input and is never an argument.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from cotutorial import redact_secrets
from cotutorial.secret_relay import _validate_origin

ENV_IMPORT_SCHEMA = "cotutorial.env-to-lockerless/v1"
HOST_ENVIRONMENT_VARIABLE = "LOCKERLESS_HOST"
MAX_ENTRY_NAME_LENGTH = 160
MIN_SECRET_LENGTH = 8

# A key names a secret when one of its words is a secret word and the key does not end
# in a word that names configuration: TOKEN_FILE names a path that holds a token.
_SECRET_WORDS = frozenset(
    {"KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "PASS", "PWD", "CREDENTIAL", "CREDENTIALS", "AUTH", "OAUTH", "APIKEY"}
)
_CONFIGURATION_WORDS = frozenset(
    {"ID", "URL", "URI", "HOST", "NAME", "PATH", "FILE", "DIR", "TYPE", "VERSION", "ALGO", "LENGTH", "ENABLED", "FLAG"}
)
_PASSWORD_WORDS = frozenset({"PASSWORD", "PASSWD", "PASS", "PWD"})
_PLACEHOLDER_VALUE = re.compile(r"^(change[-_]?me|xxx+|your[-_].*|<.*>|\$\{.*\}|\$\w+|true|false|none|null|~)$", re.I)
_PATHLIKE_VALUE = re.compile(r"^(/|~|\./|\.\./)[^\s]+$")
_IP_LITERAL = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
_KEY_SHAPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_ENTRY_NAME_SHAPE = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")

SECURITY_GUARANTEES = [
    "The default is a plan: nothing is written unless --apply is passed.",
    "A value reaches lockerless put on standard input; it is never a command argument, never logged and never returned.",
    "The plan reports key names and value lengths only.",
    "An entry that already exists in Lockerless is never overwritten.",
    "Only a line whose key names a secret and whose value passes every check is imported; every other line is listed with its reason.",
    "The env file is neither changed nor removed by the importer.",
]


def _key_words(key: str) -> List[str]:
    """Split UPPER_SNAKE, kebab and camelCase keys into upper-case words."""
    return [word.upper() for word in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", key or "")]


def _key_names_a_secret(key: str) -> bool:
    words = _key_words(key)
    return bool(words) and words[-1] not in _CONFIGURATION_WORDS and any(word in _SECRET_WORDS for word in words)


def _key_names_a_password(key: str) -> bool:
    return any(word in _PASSWORD_WORDS for word in _key_words(key))


def _value_refusal(value: str) -> str:
    """Return why a value is not imported, or an empty string when it can be."""
    if not value or _PLACEHOLDER_VALUE.match(value):
        return "placeholder or empty value"
    # No comment stripping: a token never contains whitespace, so a value that does may be
    # cut short by one, and a PEM block starts with such a line.
    if re.search(r"\s", value):
        return "contains whitespace (a comment, prose or a multiline block)"
    if "${" in value or "$(" in value:
        return "references another variable"
    if _PATHLIKE_VALUE.match(value):
        return "path or file reference"
    if value.isdigit():
        return "numeric (an id or a flag)"
    if len(value) < MIN_SECRET_LENGTH:
        return f"shorter than {MIN_SECRET_LENGTH} characters"
    return ""


def parse_env_text(text: str) -> List[Dict[str, Any]]:
    """Return one row per ``KEY=value`` line. Values stay inside this module."""
    rows: List[Dict[str, Any]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.lstrip("\ufeff").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export ") or line.startswith("export\t"):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not _KEY_SHAPE.fullmatch(key):
            rows.append({"line": number, "key": key, "value": "", "malformed": True})
            continue
        rows.append({"line": number, "key": key, "value": value, "malformed": False})
    return rows


def default_entry_name(key: str, host: str = "") -> str:
    """Name an entry after the service it belongs to and the key that held it."""
    prefix = "env"
    if host:
        hostname = urllib.parse.urlparse(host).hostname or ""
        # An IP address is one label to a reader; a domain is named by its first label.
        prefix = hostname if _IP_LITERAL.fullmatch(hostname) else hostname.split(".")[0]
    name = re.sub(r"[^a-z0-9._:-]+", "-", f"{prefix}-{key}".lower().replace("_", "-"))
    return (name.strip("-")[:MAX_ENTRY_NAME_LENGTH].rstrip("-")) or "env-entry"


def parse_name_map(items: Sequence[str]) -> Dict[str, str]:
    """Turn ``KEY=ENTRY`` arguments into a mapping and refuse anything the vault would refuse."""
    mapping: Dict[str, str] = {}
    for item in items or []:
        key, sep, entry = str(item).partition("=")
        key, entry = key.strip(), entry.strip()
        if not sep or not _KEY_SHAPE.fullmatch(key):
            raise ValueError(f"--map expects KEY=ENTRY, got {item!r}")
        if not _ENTRY_NAME_SHAPE.fullmatch(entry):
            raise ValueError(
                f"--map entry for {key} is not a valid Lockerless name: letters, digits, . _ : - only, up to 160"
            )
        mapping[key] = entry
    return mapping


def resolve_import_host(host: str = "", environ: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Resolve the origin entries are bound to: the argument, then the environment, else nothing."""
    value = (host or "").strip()
    source = "argument"
    if not value:
        env = os.environ if environ is None else environ
        value = (env.get(HOST_ENVIRONMENT_VARIABLE) or "").strip()
        source = "environment" if value else "missing"
    if value:
        # Same rule as the relay: a non-loopback origin must be https.
        value = _validate_origin(value)
    return {"host": value, "host_source": source}


def _require_lockerless(lockerless_bin: Optional[str] = None) -> str:
    vault = (lockerless_bin or "").strip() or shutil.which("lockerless")
    if not vault:
        raise FileNotFoundError("lockerless is not installed on PATH")
    return vault


def list_lockerless_names(lockerless_bin: Optional[str] = None) -> List[str]:
    """List entry names through the same command that writes them.

    The hosted metadata probe in ``auth`` can describe a different vault than the local
    ``lockerless`` command; deciding "already exists" must use the one that stores.
    """
    vault = _require_lockerless(lockerless_bin)
    try:
        res = subprocess.run([vault, "list"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"lockerless list did not run: {type(exc).__name__}") from exc
    if res.returncode != 0:
        raise RuntimeError("lockerless list failed: " + redact_secrets((res.stderr or res.stdout or "").strip())[-200:])
    try:
        doc = json.loads(res.stdout or "")
        names = [str(item.get("name")) for item in (doc.get("secrets") or []) if isinstance(item, dict)]
    except (ValueError, AttributeError):
        raise RuntimeError("lockerless list returned output that is not the expected document") from None
    return names


def _store_entry(
    vault: str, *, name: str, credential_type: str, host: str, username: str, value: str
) -> tuple[str, str]:
    """Store one value. Returns the entry's decision and, when refused, what Lockerless said."""
    cmd = [vault, "put", "--name", name, "--type", credential_type, "--password-stdin", "--sensitive", "--host", host]
    if credential_type == "login_password":
        cmd += ["--username", username]
    # Arguments are visible to every process on the host. By construction the value is not
    # among them; the check stays so that a later edit cannot make it happen quietly.
    if any(value in part for part in cmd):
        raise RuntimeError("refusing to pass a secret value as a command argument")
    try:
        res = subprocess.run(cmd, input=value, text=True, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return "refused", f"lockerless put did not run: {type(exc).__name__}"
    if res.returncode == 0 and '"ok": true' in (res.stdout or ""):
        return "stored", ""
    detail = redact_secrets((res.stderr or res.stdout or "").strip())[-200:]
    return "refused", detail.replace(value, "<redacted>")


def import_env_to_lockerless(
    env_file: str,
    *,
    host: str = "",
    apply: bool = False,
    name_map: Optional[Mapping[str, str]] = None,
    username: str = "",
    lockerless_bin: Optional[str] = None,
    existing_names: Optional[Sequence[str]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Plan, or with ``apply`` write, the import of an env file's secrets into Lockerless.

    ``existing_names`` replaces the Lockerless listing for callers that already hold it.
    A decision is one of ``import`` (waiting to be written), ``stored``, ``refused``,
    ``exists`` and ``skip``.
    """
    path = Path(env_file).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"env file not found: {path}")

    resolved = resolve_import_host(host, environ)
    clean_host = resolved["host"]
    result: Dict[str, Any] = {
        "schema": ENV_IMPORT_SCHEMA,
        "mode": "apply" if apply else "plan",
        "env_file": str(path),
        "host": clean_host,
        "host_source": resolved["host_source"],
        "entries": [],
        "would_import": 0,
        "imported": 0,
        "failed": 0,
        "already_present": 0,
        "skipped": 0,
        "security_guarantees": list(SECURITY_GUARANTEES),
        "source_file_removed_by_importer": False,
    }

    if not clean_host:
        # The entry names and the origin that may lease them both depend on the host, so a
        # plan made without one would show other names than a later apply would write.
        result.update(
            status="blocked",
            blocked_reason="no_host",
            hint=(
                f"Pass --host https://service.example or set {HOST_ENVIRONMENT_VARIABLE}: "
                "entry names and the origin that may lease them depend on it."
            ),
        )
        return result

    vault = _require_lockerless(lockerless_bin)
    result["lockerless_bin"] = vault
    have = set(existing_names) if existing_names is not None else set(list_lockerless_names(vault))
    mapping = dict(name_map or {})
    rows = parse_env_text(path.read_text(encoding="utf-8", errors="replace"))
    occurrences: Dict[str, int] = {}
    for row in rows:
        occurrences[row["key"]] = occurrences.get(row["key"], 0) + 1

    entries: List[Dict[str, Any]] = []
    for row in rows:
        key, value = row["key"], row["value"]
        entry: Dict[str, Any] = {"line": row["line"], "key": key, "decision": "skip", "reason": ""}
        entries.append(entry)
        if row["malformed"]:
            entry["reason"] = "line is not KEY=VALUE"
            continue
        if occurrences[key] > 1:
            entry["reason"] = "key appears more than once in the file"
            continue
        if not _key_names_a_secret(key):
            entry["reason"] = "key does not name a secret"
            continue
        refusal = _value_refusal(value)
        if refusal:
            entry["reason"] = refusal
            continue
        password = _key_names_a_password(key)
        if password and not (username or "").strip():
            entry["reason"] = "a password entry needs --username"
            continue
        credential_type = "login_password" if password else "api_token"
        name = mapping.get(key) or default_entry_name(key, clean_host)
        entry.update({"entry_name": name, "credential_type": credential_type, "value_length": len(value)})
        if name in have:
            entry.update({"decision": "exists", "reason": "an entry with this name already exists"})
            continue
        entry["decision"] = "import"
        if apply:
            entry["decision"], entry["detail"] = _store_entry(
                vault,
                name=name,
                credential_type=credential_type,
                host=clean_host,
                username=(username or "").strip(),
                value=value,
            )
            have.add(name)

    decisions = [str(entry["decision"]) for entry in entries]
    result.update(
        status=("failed" if "refused" in decisions else "applied") if apply else "dry_run",
        entries=entries,
        would_import=decisions.count("import"),
        imported=decisions.count("stored"),
        failed=decisions.count("refused"),
        already_present=decisions.count("exists"),
        skipped=decisions.count("skip"),
    )
    warnings = [
        "The env file still holds every value that was imported. Removing it, and rotating values that "
        "already reached a shell history, a log or a conversation, is an owner decision the importer does not take."
    ]
    if result["skipped"]:
        warnings.append(f"{result['skipped']} line(s) were not imported and are listed with the reason; none of them was written.")
    if result["failed"]:
        warnings.append(f"{result['failed']} entry(ies) were refused by Lockerless; plan again to see what remains.")
    if clean_host.startswith("http://"):
        warnings.append("Lockerless records an http loopback host as an https origin; a lease will then require that https origin.")
    result["warnings"] = warnings
    result["verify_hint"] = (
        "Prove an entry with a lease, not with `lockerless get`: "
        "`lockerless exec --name <entry> --origin <host> --field password -- <consumer command>`"
    )
    return result


def format_env_import_report(result: Mapping[str, Any]) -> str:
    """Render a plan or an apply result for a person. Carries no value."""
    status = str(result.get("status"))
    lines = [
        f"Env import [{status}] file={result.get('env_file')} host={result.get('host') or '-'} ({result.get('host_source')})"
    ]
    if status == "blocked":
        lines.append(f"  {result.get('hint')}")
    for entry in result.get("entries") or []:
        decision = str(entry.get("decision"))
        name = str(entry.get("entry_name") or "")
        key = str(entry.get("key") or "<malformed>")
        if decision == "import":
            lines.append(f"  would   {name}  {key} (len {entry.get('value_length')}, {entry.get('credential_type')})")
        elif decision == "stored":
            lines.append(f"  stored  {name}  {key}")
        elif decision == "refused":
            lines.append(f"  FAILED  {name}  {key}  {entry.get('detail')}")
        elif decision == "exists":
            lines.append(f"  exists  {name}  {key}")
        else:
            lines.append(f"  skip    {key}  ({entry.get('reason')})")
    lines.append(
        f"summary: would_import={result.get('would_import')} imported={result.get('imported')} "
        f"failed={result.get('failed')} already_present={result.get('already_present')} skipped={result.get('skipped')}"
    )
    for warning in result.get("warnings") or []:
        lines.append(f"  WARN: {warning}")
    if status == "dry_run":
        lines.append("Nothing was written. Re-run with --apply once an owner has reviewed this plan.")
    return "\n".join(lines)
