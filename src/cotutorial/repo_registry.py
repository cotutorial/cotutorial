"""Dynamic workspace repository registry and local ApiFit catalog.

The registry scans configured workspace roots (default ``~/github``) for Git
repositories, records bounded metadata and ApiFit signals, and publishes a
local read-only URTLog/ApiFit catalog with built-in FixOS and Hostguard
operations.  The generated catalog can be used by CoTutorial's NL preview path
without querying a remote registry service.
"""

from __future__ import annotations

import copy
import ast
import hashlib
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError

SCHEMA = "cotutorial.repo-registry/v1"
PARTITION_SCHEMA = "cotutorial.repo-registry-partition/v1"
CATALOG_SCHEMA = "urtlog.apifit-catalog/v1"
PREVIEW_SCHEMA = "urtlog.apifit-operation-preview/v1"
DEFAULT_TTL_SECONDS = 300
MAX_OPERATIONS = 64
MAX_SCAN_FILES = 800
MAX_SCAN_BYTES = 512 * 1024

_PRUNED_DIRS = frozenset(
    {
        ".git",
        ".worktrees",
        ".venv",
        "venv",
        "node_modules",
        "build",
        "dist",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "tests",
        "test",
        "examples",
        "scripts",
        "docs",
        "target",
        "vendor",
        "htmlcov",
    }
)

_FIXOS_OPERATIONS = (
    ("fixos.diagnostics_quick", "proc://fixos/diagnostics/quick", "fixos:read", "FixOS: szybka diagnostyka / quick snapshot"),
    ("fixos.diagnostics_disk", "proc://fixos/diagnostics/disk", "fixos:read", "FixOS: pokaż miejsce na dysku / show disk usage"),
    ("fixos.diagnostics_storage", "proc://fixos/diagnostics/storage", "fixos:read", "FixOS: pokaż duże pliki / show large files"),
    ("fixos.diagnostics_anomalies", "proc://fixos/diagnostics/anomalies", "fixos:read", "FixOS: pokaż anomalie hosta / show host anomalies"),
)

_HOSTGUARD_OPERATIONS = (
    ("hostguard.probe_status", "proc://hostguard/probe/status/v1", "hostguard:read", "Hostguard: status zasobów hosta / hostguard resource status"),
    ("hostguard.doctor", "proc://hostguard/doctor/inspect/v1", "hostguard:read", "Hostguard: sprawdź stan hosta / hostguard doctor"),
    ("hostguard.storage_check", "proc://hostguard/storage/check/v1", "hostguard:read", "Hostguard: pokaż presję dyskową / hostguard storage status"),
)

_BUILTINS = (
    ("semcod/fixos", _FIXOS_OPERATIONS),
    ("twinerd/hostguard", _HOSTGUARD_OPERATIONS),
)


_SAFETY_FIELDS = frozenset({"effect", "effects", "destructive_hint", "available"})
_DOCKURI_READ_EFFECTS = frozenset({"pure", "read", "fs:read", "net:read"})
_DOCKURI_V1_READ_EFFECTS = frozenset({"pure", "read"})
_DOCKURI_V1_MANIFEST_PATHS = (
    ("operations", "dockuri.json"),
    ("profiles", "dockuri.json"),
    ("standard", "dockuri.json"),
    ("src", "dockuri.json"),
)
_DOCKURI_V1_AUTO_MAX_REPOS = 32
_OBJECT_SHAPE_KEYS = frozenset(
    {
        "properties",
        "required",
        "additionalProperties",
        "patternProperties",
        "anyOf",
        "oneOf",
        "allOf",
        "const",
        "enum",
    }
)


def _classify_output_schema(schema: Any, *, _depth: int = 0) -> str:
    """Classify an operation outputSchema into closed, open_object, open_array, bare_object, or missing."""
    if _depth > 8:
        return "open_object"
    if not isinstance(schema, Mapping) or not schema:
        return "missing"
    for kw in ("anyOf", "oneOf"):
        branches = schema.get(kw)
        if isinstance(branches, list) and branches:
            sub = [_classify_output_schema(branch, _depth=_depth + 1) for branch in branches]
            if all(item == "closed" for item in sub):
                return "closed"
            if all(item in ("closed", "open_array") for item in sub):
                return "open_array"
            return "open_object"
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        type_list = schema_type
    elif schema_type is not None:
        type_list = [schema_type]
    else:
        type_list = []
    if "object" in type_list:
        if not any(key in schema for key in _OBJECT_SHAPE_KEYS):
            return "bare_object"
        additional = schema.get("additionalProperties")
        if not (additional is False or (isinstance(additional, Mapping) and bool(additional))):
            return "open_object"
    if "array" in type_list:
        items = schema.get("items")
        if not isinstance(items, Mapping) or _classify_output_schema(items, _depth=_depth + 1) != "closed":
            return "open_array"
    if type_list or "const" in schema or "enum" in schema:
        return "closed"
    return "open_object"


def _summarize_output_schemas(operations: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Count closed, openObject, openArray, bareObject, and missing outputSchema entries."""
    counts = {
        "closed": 0,
        "open_object": 0,
        "open_array": 0,
        "bare_object": 0,
        "missing": 0,
    }
    for operation in operations:
        counts[_classify_output_schema(operation.get("outputSchema"))] += 1
    return {
        "total": len(operations),
        "closed": counts["closed"],
        "openObject": counts["open_object"],
        "openArray": counts["open_array"],
        "bareObject": counts["bare_object"],
        "missing": counts["missing"],
    }


def _collect_non_closed_operations(operations: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Return sorted non-closed operation descriptors for operational audits."""
    rows: list[dict[str, str]] = []
    for operation in operations:
        classification = _classify_output_schema(operation.get("outputSchema"))
        if classification != "closed":
            rows.append(
                {
                    "owner": str(operation.get("owner") or ""),
                    "id": str(operation.get("id") or ""),
                    "uri": str(operation.get("uri") or ""),
                    "classification": classification,
                }
            )
    return sorted(rows, key=lambda item: (item["owner"], item["uri"], item["id"]))


def default_registry_path() -> Path:
    explicit = os.environ.get("COTUTORIAL_REPO_REGISTRY", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(cache).expanduser() if cache else Path.home() / ".cache"
    return base / "cotutorial" / "repo-registry.json"


def default_roots() -> list[Path]:
    raw = os.environ.get("COTUTORIAL_REPO_ROOTS", "").strip()
    if raw:
        return [Path(part).expanduser() for part in raw.split(os.pathsep) if part.strip()]
    return [Path.home() / "github"]


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _now(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("now requires a timezone")
        return value.astimezone(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("now requires a timezone")
    return parsed.astimezone(timezone.utc)


def _is_git_repo(path: Path) -> bool:
    return (path / ".git").exists()


def _iter_children(parent: Path) -> list[Path]:
    try:
        entries = list(parent.iterdir())
    except OSError:
        return []
    return sorted(
        (
            entry
            for entry in entries
            if entry.is_dir() and not entry.name.startswith(".") and entry.name not in _PRUNED_DIRS
        ),
        key=lambda item: item.name,
    )


def _discover_repositories(roots: Sequence[str | Path]) -> list[tuple[str, Path]]:
    found: dict[Path, str] = {}
    for raw_root in roots:
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            continue
        if _is_git_repo(root):
            found.setdefault(root.resolve(), root.name)
            continue
        for org in _iter_children(root):
            if _is_git_repo(org):
                name = org.name if root.name == "github" else f"{root.name}/{org.name}"
                found.setdefault(org.resolve(), name)
                continue
            for repo in _iter_children(org):
                if _is_git_repo(repo):
                    found.setdefault(repo.resolve(), f"{org.name}/{repo.name}")
    return sorted(((name, path) for path, name in found.items()), key=lambda item: item[0])


def _git_revision(path: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        result = None
    if result is not None and result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    git_marker = path / ".git"
    gitdir = git_marker
    try:
        if git_marker.is_file():
            text = git_marker.read_text(encoding="utf-8", errors="replace").strip()
            if not text.startswith("gitdir:"):
                return None
            candidate = Path(text.split(":", 1)[1].strip())
            gitdir = candidate if candidate.is_absolute() else (path / candidate)
        head = (gitdir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not head.startswith("ref:"):
        return head or None
    ref = head.split(":", 1)[1].strip()
    try:
        value = (gitdir / ref).read_text(encoding="utf-8", errors="replace").strip()
        if value:
            return value
    except OSError:
        pass
    try:
        for line in (gitdir / "packed-refs").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref:
                return parts[0]
    except OSError:
        pass
    return None


def _detect_python(path: Path) -> bool:
    return (
        (path / "pyproject.toml").is_file()
        or (path / "setup.py").is_file()
        or (path / "src").is_dir()
        or (path / "requirements.txt").is_file()
    )


def _detect_apifit(path: Path) -> str | None:
    pyproject = path / "pyproject.toml"
    try:
        if pyproject.is_file() and pyproject.stat().st_size <= MAX_SCAN_BYTES:
            if "apifit" in pyproject.read_text(encoding="utf-8", errors="replace").casefold():
                return "pyproject.toml"
    except OSError:
        pass
    scanned = 0
    for current, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in _PRUNED_DIRS and not name.startswith("."))
        for filename in sorted(files):
            if not filename.endswith(".py"):
                continue
            file_path = Path(current) / filename
            scanned += 1
            if scanned > MAX_SCAN_FILES:
                return None
            try:
                if file_path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                if b"apifit" in file_path.read_bytes().lower():
                    return file_path.relative_to(path).as_posix()
            except OSError:
                continue
    return None


def _operation(owner: str, uri: str, permission: str) -> dict[str, Any]:
    return {
        "id": f"{owner}:{uri}",
        "uri": uri,
        "owner": owner,
        "version": "1.0",
        "effects": ["read"],
        "requiredPermissions": [permission],
        "executorState": "available",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "outputSchema": {"type": "string"},
    }


def _seal_catalog(catalog: Mapping[str, Any]) -> str:
    body = {key: value for key, value in catalog.items() if key != "catalogDigest"}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _catalog_revision(operations: Sequence[Mapping[str, Any]]) -> str:
    encoded = json.dumps(list(operations), sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _matches_owner(name: str, path: Path, owner: str) -> bool:
    if name == owner or name.endswith("/" + owner):
        return True
    parts = path.parts
    owner_parts = tuple(owner.split("/"))
    return len(parts) >= len(owner_parts) and parts[-len(owner_parts):] == owner_parts


def _service_name(owner: str) -> str:
    return owner.rsplit("/", 1)[-1].strip() or "repo"


def _service_label(owner: str) -> str:
    service = _service_name(owner)
    if service.casefold() == "fixos":
        return "FixOS"
    return service[:1].upper() + service[1:]


def _normalize_process_uri(raw: str) -> str:
    uri = raw.strip()
    if uri.startswith("proc://"):
        return uri
    if "://" in uri:
        scheme, rest = uri.split("://", 1)
        if scheme and rest:
            return f"proc://{scheme}/{rest.lstrip('/')}"
    return uri


def _manifest_label(owner: str, record: Mapping[str, Any], uri: str) -> str:
    pl = str(record.get("pl") or "").strip()
    en = str(record.get("en") or "").strip()
    title = str(record.get("title") or record.get("label") or record.get("desc") or "").strip()
    if pl and en:
        body = f"{pl} / {en}"
    else:
        body = pl or en or title or uri
    prefix = _service_label(owner) + ": "
    if not body.startswith(prefix):
        body = prefix + body
    return body[:256]


def _module_constants(tree: ast.Module) -> dict[str, Any]:
    """Collect module-level literals that a registry record may refer to by name."""
    constants: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            name, value = node.target.id, node.value
        else:
            continue
        # A rebound name is ambiguous without running the module.
        constants.pop(name, None)
        try:
            constants[name] = ast.literal_eval(value)
        except (SyntaxError, TypeError, ValueError):
            continue
    return constants


def _literal_record(node: ast.expr, constants: Mapping[str, Any]) -> dict[str, Any] | None:
    """Read one registry record without importing or running the module.

    Values that are neither literals nor named constants are left out. An
    unreadable effect makes the whole record unreadable, so that it can never
    pass as a read operation.
    """
    if not isinstance(node, ast.Dict):
        return None
    record: dict[str, Any] = {}
    for key_node, value_node in zip(node.keys, node.values):
        if key_node is None:  # ``**NAME`` may carry any key, the effect included.
            unpacked = constants.get(value_node.id) if isinstance(value_node, ast.Name) else None
            if not isinstance(unpacked, Mapping):
                return None
            record.update(unpacked)
            continue
        if not isinstance(key_node, ast.Constant) or not isinstance(key_node.value, str):
            return None
        key = key_node.value
        if isinstance(value_node, ast.Name) and value_node.id in constants:
            record[key] = constants[value_node.id]
            continue
        try:
            record[key] = ast.literal_eval(value_node)
        except (SyntaxError, TypeError, ValueError):
            if key in _SAFETY_FIELDS:
                return None
            record.pop(key, None)
    return record


def _is_read_only(record: Mapping[str, Any]) -> bool:
    if record.get("effect") not in (None, "read", "pure"):
        return False
    effects = record.get("effects")
    if effects is not None and (
        not isinstance(effects, (list, tuple))
        or any(effect not in ("read", "pure") for effect in effects)
    ):
        return False
    return not record.get("destructive_hint")


def _read_poa_manifest(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen_files = 0
    for current, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in _PRUNED_DIRS and not name.startswith("."))
        for filename in sorted(files):
            if not filename.endswith("poa_registry.py") or filename.startswith("test_"):
                continue
            seen_files += 1
            if seen_files > MAX_SCAN_FILES:
                return records
            file_path = Path(current) / filename
            try:
                if file_path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                tree = ast.parse(file_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError, ValueError):
                continue
            constants = _module_constants(tree)
            for node in tree.body:
                target = None
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    target = node.targets[0].id
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    target = node.target.id
                if target == "OPERATIONS" and isinstance(node.value, (ast.Tuple, ast.List)):
                    for element in node.value.elts:
                        record = _literal_record(element, constants)
                        if record is not None:
                            records.append(record)
                elif target == "CANONICAL_OPERATIONS" and node.value is not None:
                    if not isinstance(node.value, (ast.Tuple, ast.List)):
                        continue
                    for element in node.value.elts:
                        if not isinstance(element, ast.Call):
                            continue
                        func = element.func
                        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                        if name != "OperationSpec":
                            continue
                        values: dict[str, Any] = {}
                        for keyword in element.keywords:
                            if keyword.arg is None:
                                continue
                            try:
                                values[keyword.arg] = ast.literal_eval(keyword.value)
                            except (SyntaxError, ValueError):
                                continue
                        if isinstance(values.get("operation_id"), str) and isinstance(values.get("process_uri"), str):
                            records.append(
                                {
                                    "operation_id": values["operation_id"],
                                    "uri": values["process_uri"],
                                    "effect": values.get("effect"),
                                    "destructive_hint": values.get("destructive_hint", False),
                                    "available": values.get("available", True),
                                    "title": values.get("title", ""),
                                }
                            )
    return records


def _read_phrases(path: Path) -> dict[str, tuple[str, str]]:
    phrases: dict[str, tuple[str, str]] = {}
    seen_files = 0
    for current, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in _PRUNED_DIRS and not name.startswith("."))
        for filename in sorted(files):
            if filename != "ask_profile.py":
                continue
            seen_files += 1
            if seen_files > MAX_SCAN_FILES:
                return phrases
            file_path = Path(current) / filename
            try:
                if file_path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                tree = ast.parse(file_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError, ValueError):
                continue
            for node in tree.body:
                target = None
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    target = node.targets[0].id
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    target = node.target.id
                if target != "_PHRASES" or node.value is None:
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (SyntaxError, ValueError):
                    continue
                if not isinstance(value, Mapping):
                    continue
                for key, pair in value.items():
                    if (
                        isinstance(key, str)
                        and isinstance(pair, (list, tuple))
                        and len(pair) >= 2
                        and isinstance(pair[0], str)
                        and isinstance(pair[1], str)
                    ):
                        phrases[key] = (pair[0], pair[1])
    return phrases


def _discover_poa_operations(path: Path, owner: str) -> list[tuple[dict[str, Any], str]]:
    service = _service_name(owner)
    discovered: list[tuple[dict[str, Any], str]] = []
    seen: set[str] = set()
    phrases = _read_phrases(path)
    for record in _read_poa_manifest(path):
        if not _is_read_only(record):
            continue
        if record.get("available") is False:
            continue
        uri = _normalize_process_uri(str(record.get("uri") or ""))
        if not uri.startswith("proc://") or uri in seen:
            continue
        key = str(record.get("operation_id") or record.get("id") or "")
        enriched = dict(record)
        if key in phrases:
            enriched["pl"], enriched["en"] = phrases[key]
        seen.add(uri)
        operation = _operation(owner, uri, f"{service}:read")
        discovered.append((operation, _manifest_label(owner, enriched, uri)))
    return discovered


_JSON_TYPES = ("string", "integer", "number", "boolean", "object", "array", "null")


def _check_inline(value: Any) -> None:
    """Only self-contained metadata is supported by the offline catalog."""
    if isinstance(value, dict):
        if {"$ref", "$recursiveRef", "$dynamicRef"} & value.keys():
            raise ValueError("unsupported schema reference")
        if value.get("writeOnly") is True or value.get("secret") is True:
            raise ValueError("private schema")
        for child in value.values():
            _check_inline(child)
    elif isinstance(value, list):
        for child in value:
            _check_inline(child)


def _declared_schema(endpoint: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    mcp = endpoint.get("mcp", {})
    if not isinstance(mcp, Mapping):
        raise ValueError("invalid MCP metadata")
    choices = [obj[key] for obj in (endpoint, mcp) if key in obj]
    if not choices:
        return None
    if not isinstance(choices[0], dict) or any(v != choices[0] for v in choices):
        raise ValueError("invalid or conflicting " + key)
    value = choices[0]
    _check_inline(value)
    if "type" in value:
        types = value["type"] if isinstance(value["type"], list) else [value["type"]]
        if not types or any(t not in _JSON_TYPES for t in types):
            raise ValueError("unsupported schema type")
    if not isinstance(value.get("properties", {}), dict):
        raise ValueError("invalid properties")
    required = value.get("required", [])
    if not isinstance(required, list) or not all(isinstance(k, str) for k in required):
        raise ValueError("invalid required list")
    if key == "inputSchema" and value.get("type") != "object":
        raise ValueError("object input required")
    return copy.deepcopy(value)


def _parameter_input(parameters: Any) -> dict[str, Any]:
    """Project the flat Wellmanifest parameter vocabulary without executing bindings."""
    if not isinstance(parameters, list):
        raise ValueError("invalid parameters")
    _check_inline(parameters)
    properties: dict[str, Any] = {}
    required = []
    for arg in parameters:
        if not isinstance(arg, dict):
            raise ValueError("invalid parameter")
        name = arg.get("name")
        if not isinstance(name, str) or not name.strip() or name in properties:
            raise ValueError("invalid or duplicate parameter")
        if type(arg.get("required", False)) is not bool:
            raise ValueError("invalid required flag")
        prop = copy.deepcopy(arg.get("schema", {}))
        if not isinstance(prop, dict):
            raise ValueError("invalid parameter schema")
        for key in ("type", "enum", "default", "description", "format", "items",
                    "properties", "additionalProperties", "minimum", "maximum",
                    "minLength", "maxLength", "pattern", "const", "minItems", "maxItems",
                    "uniqueItems", "multipleOf", "exclusiveMinimum", "exclusiveMaximum"):
            if key in arg:
                if key in prop and prop[key] != arg[key]:
                    raise ValueError("conflicting parameter schema")
                prop[key] = copy.deepcopy(arg[key])
        if prop.get("type") not in _JSON_TYPES:
            raise ValueError("unsupported parameter type")
        if "enum" in prop and (not isinstance(prop["enum"], list) or not prop["enum"]):
            raise ValueError("invalid enum")
        if "enum" in prop and "default" in prop and prop["default"] not in prop["enum"]:
            raise ValueError("default outside enum")
        if "location" in arg:
            if not isinstance(arg["location"], str):
                raise ValueError("invalid location")
            prop["x-wellmanifest-location"] = arg["location"]
        properties[name] = prop
        if arg.get("required"):
            required.append(name)
    result = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        result["required"] = required
    return result


def endpoint_schemas(endpoint: Mapping[str, Any]) -> tuple[dict | None, dict | None]:
    """Return declarations, keeping absence distinct from an explicit empty schema."""
    inputs = _declared_schema(endpoint, "inputSchema")
    outputs = _declared_schema(endpoint, "outputSchema")
    if "parameters" in endpoint:
        flat = _parameter_input(endpoint["parameters"])
        if inputs is None:
            inputs = flat
        else:
            # Do not silently drop mandatory fields or relax constraints on overlap.
            for name, fields in flat["properties"].items():
                prop = inputs.get("properties", {}).get(name)
                if not isinstance(prop, dict):
                    raise ValueError("missing parameter in input schema")
                if name in flat.get("required", []) and name not in inputs.get("required", []):
                    raise ValueError("conflicting required parameter")
                for field, value in fields.items():
                    if field in prop and prop[field] != value:
                        raise ValueError("conflicting parameter")
                    prop[field] = value
    # Reject non-JSON values before computing the catalog revision.
    json.dumps([inputs, outputs], allow_nan=False)
    return inputs, outputs


def _discover_json_operations(path: Path, owner: str) -> list[tuple[dict[str, Any], str]]:
    service = _service_name(owner)
    discovered: list[tuple[dict[str, Any], str]] = []
    seen: set[str] = set()
    seen_files = 0
    for current, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in _PRUNED_DIRS and not name.startswith("."))
        for filename in sorted(files):
            if filename != "api-registry.json" and not filename.endswith(".api-registry.json"):
                continue
            seen_files += 1
            if seen_files > MAX_SCAN_FILES:
                return discovered
            file_path = Path(current) / filename
            try:
                if file_path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                data = json.loads(file_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, Mapping) or data.get("schema") != "wellmanifest.api-registry/v1":
                continue
            endpoints = data.get("endpoints")
            if not isinstance(endpoints, list):
                continue
            for endpoint in endpoints:
                if not isinstance(endpoint, Mapping) or endpoint.get("readOnly") is not True:
                    continue
                if endpoint.get("requiresConfirmation") is True:
                    continue
                effects = endpoint.get("effects")
                if effects is not None and (
                    not isinstance(effects, list)
                    or any(not isinstance(effect, str) or effect not in {"read", "pure"} for effect in effects)
                ):
                    continue
                raw_uri = endpoint.get("uri") or endpoint.get("process_uri") or endpoint.get("urn")
                if isinstance(raw_uri, Mapping):  # {"uri": ..., "allowedRoles": [...]}
                    raw_uri = raw_uri.get("uri")
                uri = _normalize_process_uri(raw_uri) if isinstance(raw_uri, str) else ""
                if not (uri.startswith("proc://") or uri.startswith("urn:")) or uri in seen:
                    continue
                pl = ""
                en = ""
                for intent in endpoint.get("nlIntents") or []:
                    if not isinstance(intent, Mapping):
                        continue
                    phrases = intent.get("phrases")
                    if not (isinstance(phrases, list) and phrases and isinstance(phrases[0], str)):
                        continue
                    if intent.get("lang") == "pl" and not pl:
                        pl = phrases[0]
                    elif intent.get("lang") == "en" and not en:
                        en = phrases[0]
                record: dict[str, Any] = {
                    "title": endpoint.get("title") or endpoint.get("id") or uri,
                }
                if pl:
                    record["pl"] = pl
                if en:
                    record["en"] = en
                try:
                    inputs, outputs = endpoint_schemas(endpoint)
                except (ValueError, RecursionError):
                    continue
                seen.add(uri)
                operation = _operation(owner, uri, f"{service}:read")
                # Keep the existing closed, no-arguments fallback for legacy inputs.
                if inputs is not None:
                    operation["inputSchema"] = inputs
                # URI Bus requires a dict. ApiFit treats {} as no output guarantee.
                operation["outputSchema"] = outputs if outputs is not None else {}
                discovered.append((operation, _manifest_label(owner, record, uri)))
    return discovered


def _discover_dockuri_operations(path: Path, owner: str) -> list[tuple[dict[str, Any], str]]:
    """Discover safe read-only query processes declared in a repository's dockuri.json."""
    service = _service_name(owner)
    manifest = path / "dockuri.json"
    if manifest.is_symlink() or not manifest.is_file():
        return []
    try:
        if manifest.stat().st_size > MAX_SCAN_BYTES:
            return []
        data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, Mapping) or data.get("schema") != "wellmanifest.dockuri/v1":
        return []
    processes = data.get("processes")
    if not isinstance(processes, list):
        return []
    discovered: list[tuple[dict[str, Any], str]] = []
    seen: set[str] = set()
    for proc in processes:
        if not isinstance(proc, Mapping) or proc.get("kind") != "query" or proc.get("destructive_hint"):
            continue
        effects = proc.get("effects")
        if (
            not isinstance(effects, list)
            or not effects
            or any(not isinstance(effect, str) or effect not in _DOCKURI_READ_EFFECTS for effect in effects)
        ):
            continue
        raw_uri = proc.get("uri")
        uri = _normalize_process_uri(raw_uri) if isinstance(raw_uri, str) else ""
        if not uri.startswith("proc://") or uri in seen:
            continue
        record: dict[str, Any] = {
            "title": proc.get("title") or proc.get("desc") or proc.get("description") or uri,
        }
        pl = proc.get("pl")
        en = proc.get("en")
        if isinstance(pl, str) and pl.strip():
            record["pl"] = pl.strip()
        if isinstance(en, str) and en.strip():
            record["en"] = en.strip()
        seen.add(uri)
        operation = _operation(owner, uri, f"{service}:read")
        discovered.append((operation, _manifest_label(owner, record, uri)))
    return discovered


def _discover_dockuri_manifest_v1_operations(path: Path, owner: str) -> list[tuple[dict[str, Any], str]]:
    """Discover safe read-only operations from ``wellmanifest.dockuri/manifest/v1`` catalogs."""
    service = _service_name(owner)
    discovered: list[tuple[dict[str, Any], str]] = []
    seen: set[str] = set()
    for subdir, filename in _DOCKURI_V1_MANIFEST_PATHS:
        parent = path / subdir
        candidate = parent / filename
        if parent.is_symlink() or candidate.is_symlink() or not candidate.is_file():
            continue
        try:
            if candidate.stat().st_size > MAX_SCAN_BYTES:
                continue
            data = json.loads(candidate.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if (
            not isinstance(data, Mapping)
            or data.get("schema") != "wellmanifest.dockuri/manifest/v1"
            or data.get("authority") != "catalog_only_no_execution_grant"
            or data.get("grants_execution_authority") is not False
        ):
            continue
        operations = data.get("operations")
        if not isinstance(operations, list):
            continue
        for op in operations:
            if not isinstance(op, Mapping) or op.get("destructive_hint"):
                continue
            effects = op.get("effects")
            if (
                not isinstance(effects, list)
                or not effects
                or any(not isinstance(effect, str) or effect not in _DOCKURI_V1_READ_EFFECTS for effect in effects)
            ):
                continue
            raw_uri = op.get("uri")
            uri = _normalize_process_uri(raw_uri) if isinstance(raw_uri, str) else ""
            if not uri.startswith("proc://") or uri in seen:
                continue
            try:
                inputs, outputs = endpoint_schemas(op)
            except (ValueError, RecursionError):
                continue
            op_id_text = str(op.get("id") or "").replace("_", " ").strip()
            desc_text = str(op.get("desc") or op.get("description") or op.get("title") or op.get("name") or "").strip()
            raw_tags = op.get("tags")
            tags = [t.strip() for t in raw_tags if isinstance(t, str) and t.strip()][:4] if isinstance(raw_tags, list) else []
            parts = [part for part in (op_id_text, desc_text) if part]
            if tags:
                parts.append(" ".join(tags))
            label_body = " — ".join(parts) if parts else uri
            seen.add(uri)
            operation = _operation(owner, uri, f"{service}:read")
            if inputs is not None:
                operation["inputSchema"] = inputs
            operation["outputSchema"] = outputs if outputs is not None else {}
            discovered.append((operation, _manifest_label(owner, {"title": label_body}, uri)))
    return discovered


def _discover_repo_operations(
    path: Path,
    owner: str,
    *,
    include_dockuri_v1: bool = False,
) -> list[tuple[dict[str, Any], str]]:
    discovered: list[tuple[dict[str, Any], str]] = []
    seen: set[str] = set()
    sources = (
        *_discover_poa_operations(path, owner),
        *_discover_json_operations(path, owner),
        *_discover_dockuri_operations(path, owner),
        *(_discover_dockuri_manifest_v1_operations(path, owner) if include_dockuri_v1 else ()),
    )
    for operation, label in sources:
        uri = str(operation.get("uri") or "")
        if uri in seen:
            continue
        seen.add(uri)
        discovered.append((operation, label))
    return discovered


def _collect_discovered_repos(
    selected_roots: Sequence[Path],
    moment: datetime,
    ttl_seconds: int,
    include_dockuri_v1: bool | None,
) -> list[tuple[dict[str, Any], list[tuple[dict[str, Any], str]]]]:
    discovered = _discover_repositories(selected_roots)
    enable_v1 = (
        include_dockuri_v1
        if include_dockuri_v1 is not None
        else (
            (bool(selected_roots) and all(_is_git_repo(root) for root in selected_roots))
            or len(discovered) <= _DOCKURI_V1_AUTO_MAX_REPOS
        )
    )
    collected: list[tuple[dict[str, Any], list[tuple[dict[str, Any], str]]]] = []
    for name, path in discovered:
        apifit = _detect_apifit(path)
        entry = {
            "name": name,
            "path": str(path),
            # Scan evidence lives outside the sealed ApiFit publication.
            "observedAt": _iso(moment),
            "observationTtlSeconds": ttl_seconds,
            "revision": _git_revision(path),
            "python": _detect_python(path),
            "apifit": apifit,
            "operations": [],
        }
        builtin_owner = next(
            (owner for owner, _ in _BUILTINS if _matches_owner(name, path, owner)),
            None,
        )
        if builtin_owner is not None:
            rows = _discover_repo_operations(path, builtin_owner, include_dockuri_v1=enable_v1)
            if not rows:
                builtin_ops = next(ops for owner, ops in _BUILTINS if owner == builtin_owner)
                rows = [
                    (
                        _operation(builtin_owner, uri, permission),
                        label,
                    )
                    for _operation_id, uri, permission, label in builtin_ops
                ]
        else:
            rows = _discover_repo_operations(path, name, include_dockuri_v1=enable_v1)
        collected.append((entry, rows))
    return collected


def _build_registry_snapshot(
    selected_roots: Sequence[Path],
    moment: datetime,
    ttl_seconds: int,
    repositories: list[dict[str, Any]],
    operations: list[dict[str, Any]],
    labels: dict[str, str],
) -> dict[str, Any]:
    catalog: dict[str, Any] = {
        "schema": CATALOG_SCHEMA,
        "revision": _catalog_revision(operations),
        "expiresAt": _iso(moment + timedelta(seconds=ttl_seconds)),
        "ttlSeconds": ttl_seconds,
        "operations": operations,
        "executionAllowed": False,
    }
    catalog["catalogDigest"] = _seal_catalog(catalog)
    return {
        "schema": SCHEMA,
        "generatedAt": _iso(moment),
        "roots": [str(root) for root in selected_roots],
        "repositories": repositories,
        "operationLabels": labels,
        "apiFitCatalog": catalog,
    }


def build_repo_registry(
    roots: Sequence[str | Path] | None = None,
    *,
    now: datetime | str | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    include_dockuri_v1: bool | None = None,
) -> dict[str, Any]:
    """Scan configured roots and build a local repository/ApiFit registry."""
    if type(ttl_seconds) is not int or not 0 <= ttl_seconds <= 300:
        raise ValueError("ttl_seconds must be between 0 and 300")
    moment = _now(now)
    selected_roots = [Path(root).expanduser() for root in (roots or default_roots())]
    repositories: list[dict[str, Any]] = []
    operations: list[dict[str, Any]] = []
    labels: dict[str, str] = {}
    for entry, rows in _collect_discovered_repos(
        selected_roots, moment, ttl_seconds, include_dockuri_v1
    ):
        for operation, label in rows:
            entry["operations"].append(operation["id"])
            operations.append(operation)
            labels[operation["id"]] = label
        repositories.append(entry)
    if len(operations) > MAX_OPERATIONS:
        raise ValueError("too many operations for ApiFit catalog")
    return _build_registry_snapshot(
        selected_roots, moment, ttl_seconds, repositories, operations, labels
    )


def build_partitioned_repo_registries(
    roots: Sequence[str | Path] | None = None,
    *,
    now: datetime | str | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    include_dockuri_v1: bool | None = None,
    max_operations_per_partition: int = MAX_OPERATIONS,
    domain_name: str = "default",
) -> dict[str, Any]:
    """Partition discovered repositories into bounded sealed ApiFit catalogs without bypassing MAX_OPERATIONS."""
    if type(ttl_seconds) is not int or not 0 <= ttl_seconds <= 300:
        raise ValueError("ttl_seconds must be between 0 and 300")
    if (
        type(max_operations_per_partition) is not int
        or not 1 <= max_operations_per_partition <= MAX_OPERATIONS
    ):
        raise ValueError("max_operations_per_partition must be between 1 and MAX_OPERATIONS")
    if not isinstance(domain_name, str) or not domain_name.strip():
        raise ValueError("domain_name must be a non-empty string")
    clean_domain = domain_name.strip()

    moment = _now(now)
    selected_roots = [Path(root).expanduser() for root in (roots or default_roots())]
    collected = _collect_discovered_repos(
        selected_roots, moment, ttl_seconds, include_dockuri_v1
    )

    seen_ids: set[str] = set()
    seen_uris: set[str] = set()
    all_uris: list[str] = []
    all_entries: list[dict[str, Any]] = []

    buckets: list[tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]] = []
    cur_repos: list[dict[str, Any]] = []
    cur_ops: list[dict[str, Any]] = []
    cur_labels: dict[str, str] = {}

    for entry, rows in collected:
        if len(rows) > max_operations_per_partition:
            raise ValueError(
                f"repository exceeds max_operations_per_partition: {entry['name']}"
            )
        for operation, _label in rows:
            op_id = str(operation.get("id") or "")
            uri = str(operation.get("uri") or "")
            if op_id in seen_ids:
                raise ValueError(f"duplicate operation id: {op_id}")
            if uri in seen_uris:
                raise ValueError(f"duplicate operation uri: {uri}")
            seen_ids.add(op_id)
            seen_uris.add(uri)
            all_uris.append(uri)

        if cur_repos and len(cur_ops) + len(rows) > max_operations_per_partition:
            buckets.append((cur_repos, cur_ops, cur_labels))
            cur_repos = []
            cur_ops = []
            cur_labels = {}

        for operation, label in rows:
            entry["operations"].append(operation["id"])
            cur_ops.append(operation)
            cur_labels[operation["id"]] = label
        cur_repos.append(entry)
        all_entries.append(entry)

    if cur_repos or not buckets:
        buckets.append((cur_repos, cur_ops, cur_labels))

    partitions: list[dict[str, Any]] = []
    union_uris: list[str] = []
    all_non_closed: list[dict[str, str]] = []
    total_schema_counts = {
        "total": 0,
        "closed": 0,
        "openObject": 0,
        "openArray": 0,
        "bareObject": 0,
        "missing": 0,
    }
    for idx, (part_repos, part_ops, part_labels) in enumerate(buckets, start=1):
        if len(part_ops) > max_operations_per_partition:
            raise ValueError("partition exceeds max_operations_per_partition")
        part_registry = _build_registry_snapshot(
            selected_roots, moment, ttl_seconds, part_repos, part_ops, part_labels
        )
        catalog = part_registry["apiFitCatalog"]
        part_schema_summary = _summarize_output_schemas(catalog["operations"])
        part_non_closed = _collect_non_closed_operations(catalog["operations"])
        all_non_closed.extend(part_non_closed)
        for key in total_schema_counts:
            total_schema_counts[key] += part_schema_summary[key]
        union_uris.extend(str(op.get("uri") or "") for op in catalog["operations"])
        partitions.append(
            {
                "partitionId": f"{clean_domain}:part-{idx:02d}",
                "partitionIndex": idx,
                "repositoryCount": len(part_repos),
                "operationCount": len(part_ops),
                "repositories": [repo["name"] for repo in part_repos],
                "catalogDigest": catalog["catalogDigest"],
                "revision": catalog["revision"],
                "outputSchemaSummary": part_schema_summary,
                "nonClosedOperations": part_non_closed,
                "registry": part_registry,
            }
        )

    non_closed_operations = sorted(
        all_non_closed, key=lambda item: (item["owner"], item["uri"], item["id"])
    )
    if len(non_closed_operations) != total_schema_counts["total"] - total_schema_counts["closed"]:
        raise ValueError("partitioned registry nonClosedOperations mismatch")

    schema_sum = (
        total_schema_counts["closed"]
        + total_schema_counts["openObject"]
        + total_schema_counts["openArray"]
        + total_schema_counts["bareObject"]
        + total_schema_counts["missing"]
    )
    if schema_sum != total_schema_counts["total"] or total_schema_counts["total"] != len(all_uris):
        raise ValueError("partitioned registry outputSchemaSummary mismatch")

    union_set = set(union_uris)
    expected_set = set(all_uris)
    duplicate_uri_count = len(union_uris) - len(union_set)
    missing_operation_count = len(expected_set - union_set)
    complete_union_verified = (
        duplicate_uri_count == 0
        and missing_operation_count == 0
        and len(union_uris) == len(all_uris)
    )
    if not complete_union_verified:
        raise ValueError("partitioned registry URI union mismatch")

    union_uri_digest = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(sorted(union_uris), separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
    )
    summary = {
        "schema": PARTITION_SCHEMA,
        "domain": clean_domain,
        "generatedAt": _iso(moment),
        "maxOperationsCap": MAX_OPERATIONS,
        "maxOperationsPerPartition": max_operations_per_partition,
        "partitionCount": len(partitions),
        "totalRepositories": len(all_entries),
        "totalOperations": len(all_uris),
        "completeUnionVerified": complete_union_verified,
        "duplicateUriCount": duplicate_uri_count,
        "missingOperationCount": missing_operation_count,
        "unionUriDigest": union_uri_digest,
        "outputSchemaSummary": dict(total_schema_counts),
        "partitionDigests": [p["catalogDigest"] for p in partitions],
    }
    partition_digest = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(summary, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
    )
    return {
        "schema": PARTITION_SCHEMA,
        "domain": clean_domain,
        "generatedAt": _iso(moment),
        "maxOperationsCap": MAX_OPERATIONS,
        "maxOperationsPerPartition": max_operations_per_partition,
        "partitionCount": len(partitions),
        "totalRepositories": len(all_entries),
        "totalOperations": len(all_uris),
        "completeUnionVerified": complete_union_verified,
        "duplicateUriCount": duplicate_uri_count,
        "missingOperationCount": missing_operation_count,
        "unionUriDigest": union_uri_digest,
        "outputSchemaSummary": dict(total_schema_counts),
        "nonClosedOperations": non_closed_operations,
        "partitionDigest": partition_digest,
        "executionAllowed": False,
        "authority": "advisory_only",
        "autoImport": False,
        "acceptanceGranted": False,
        "productionGate": "HOLD",
        "partitions": partitions,
    }


def _timestamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            return _now(value)
        except (ValueError, OverflowError):
            pass
    return None


def registry_freshness(
    registry: Mapping[str, Any], *, now: datetime | str | None = None,
) -> dict[str, Any]:
    """Inspect saved observations and publication independently, without a rescan.

    Times describe the local scan, never the state of a remote service. Legacy
    files have no observation clock. Never infer one from a renewed publication.
    """
    moment = _now(now)
    catalog = registry.get("apiFitCatalog")
    entries = registry.get("repositories")
    if (registry.get("schema") != SCHEMA or not isinstance(catalog, Mapping)
            or catalog.get("schema") != CATALOG_SCHEMA or not isinstance(entries, list)):
        raise ValueError("invalid registry snapshot")
    expiry = _timestamp(catalog.get("expiresAt"))
    ttl = catalog.get("ttlSeconds")
    publication = "UNKNOWN"
    published = None
    if expiry and type(ttl) is int and 0 <= ttl <= 300:
        try:
            issued = expiry - timedelta(seconds=ttl)
        except OverflowError:
            issued = None
        if issued is not None and issued <= moment:
            published = issued
            publication = "VALID" if moment < expiry else "EXPIRED"
    observations = []
    for index, item in enumerate(entries):
        if not isinstance(item, Mapping):
            raise ValueError("invalid observation")
        observed = _timestamp(item.get("observedAt"))
        lifetime = item.get("observationTtlSeconds")
        age = (moment - observed).total_seconds() if observed and observed <= moment else None
        status = "UNKNOWN"
        if age is not None and type(lifetime) is int and 0 <= lifetime <= 300:
            status = "FRESH" if age < lifetime else "STALE"
        observations.append({
            "index": index, "observedAt": _iso(observed) if observed else None,
            "ageSeconds": age, "observationTtlSeconds": lifetime if type(lifetime) is int else None,
            "status": status,
        })
    states = {row["status"] for row in observations}
    return {
        "asOf": _iso(moment), "publication": publication,
        "publishedAt": _iso(published) if published else None,
        "expiresAt": _iso(expiry) if expiry else None,
        "freshness": "STALE" if "STALE" in states else "FRESH" if states == {"FRESH"} else "UNKNOWN",
        "observations": observations,
    }


def refresh_repo_registry(
    registry: Mapping[str, Any],
    *,
    now: datetime | str | None = None,
    ttl_seconds: int | None = None,
) -> dict[str, Any]:
    """Renew publication expiry only. No observation or generatedAt is refreshed."""
    if not isinstance(registry, Mapping) or registry.get("schema") != SCHEMA:
        raise ValueError("invalid repo registry schema")
    catalog = registry.get("apiFitCatalog")
    if not isinstance(catalog, Mapping) or catalog.get("schema") != CATALOG_SCHEMA:
        raise ValueError("invalid ApiFit catalog")
    ttl = catalog.get("ttlSeconds", DEFAULT_TTL_SECONDS) if ttl_seconds is None else ttl_seconds
    if type(ttl) is not int or not 0 <= ttl <= 300:
        raise ValueError("ttl_seconds must be between 0 and 300")
    moment = _now(now)
    updated = copy.deepcopy(dict(registry))
    refreshed = updated["apiFitCatalog"]
    refreshed.pop("catalogDigest", None)
    refreshed["ttlSeconds"] = ttl
    refreshed["expiresAt"] = _iso(moment + timedelta(seconds=ttl))
    refreshed["executionAllowed"] = False
    refreshed["catalogDigest"] = _seal_catalog(refreshed)
    return updated


def write_repo_registry(registry: Mapping[str, Any], output: str | Path) -> Path:
    path = Path(output).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_partitioned_repo_registries(
    bundle: Mapping[str, Any], output: str | Path
) -> dict[str, Any]:
    """Write each bounded partition registry plus a lightweight index manifest."""
    if (
        not isinstance(bundle, Mapping)
        or bundle.get("schema") != PARTITION_SCHEMA
        or not isinstance(bundle.get("partitions"), list)
    ):
        raise ValueError("invalid partitioned repo registry schema")
    index_path = Path(output).expanduser()
    suffix = index_path.suffix or ".json"
    part_paths: list[Path] = []
    partition_refs: list[dict[str, Any]] = []
    for part in bundle["partitions"]:
        if not isinstance(part, Mapping) or not isinstance(part.get("registry"), Mapping):
            raise ValueError("invalid partitioned repo registry entry")
        idx = int(part["partitionIndex"])
        part_path = index_path.with_name(f"{index_path.stem}.part-{idx:02d}{suffix}")
        written_part = write_repo_registry(part["registry"], part_path)
        part_paths.append(written_part)
        part_ref: dict[str, Any] = {
            "partitionId": part["partitionId"],
            "partitionIndex": idx,
            "repositoryCount": part["repositoryCount"],
            "operationCount": part["operationCount"],
            "repositories": list(part["repositories"]),
            "catalogDigest": part["catalogDigest"],
            "revision": part["revision"],
            "path": str(written_part),
        }
        if isinstance(part.get("outputSchemaSummary"), Mapping):
            part_ref["outputSchemaSummary"] = dict(part["outputSchemaSummary"])
        if isinstance(part.get("nonClosedOperations"), list):
            part_ref["nonClosedOperations"] = list(part["nonClosedOperations"])
        partition_refs.append(part_ref)
    index_payload = {k: v for k, v in bundle.items() if k != "partitions"}
    index_payload["partitions"] = partition_refs
    written_index = write_repo_registry(index_payload, index_path)
    return {
        "indexPath": str(written_index),
        "partitionPaths": [str(p) for p in part_paths],
    }


def _md_cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        text = ", ".join(_md_cell(item) for item in value)
        return text if text else "-"
    text = str(value).replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()
    return text if text else "-"


def render_partitioned_repo_registry_markdown(bundle: Mapping[str, Any]) -> str:
    """Render a partitioned repo-registry bundle as deterministic read-only Markdown."""
    if (
        not isinstance(bundle, Mapping)
        or bundle.get("schema") != PARTITION_SCHEMA
        or not isinstance(bundle.get("partitions"), list)
    ):
        raise ValueError("invalid partitioned repo registry schema")

    lines = [
        "# Partitioned ApiFit Repo Registry",
        "",
        f"- `domain`: `{_md_cell(bundle.get('domain'))}` | `generatedAt`: `{_md_cell(bundle.get('generatedAt'))}`",
        (
            f"- `counts`: partitionCount=`{_md_cell(bundle.get('partitionCount'))}`"
            f" | totalRepositories=`{_md_cell(bundle.get('totalRepositories'))}`"
            f" | totalOperations=`{_md_cell(bundle.get('totalOperations'))}`"
            f" | maxOperationsCap=`{_md_cell(bundle.get('maxOperationsCap'))}`"
            f" | maxOperationsPerPartition=`{_md_cell(bundle.get('maxOperationsPerPartition'))}`"
        ),
        (
            f"- `union`: completeUnionVerified=`{_md_cell(bundle.get('completeUnionVerified'))}`"
            f" | duplicateUriCount=`{_md_cell(bundle.get('duplicateUriCount'))}`"
            f" | missingOperationCount=`{_md_cell(bundle.get('missingOperationCount'))}`"
        ),
        *(
            [
                (
                    f"- `outputSchemaSummary`: closed=`{_md_cell(oss.get('closed'))}`"
                    f" | openObject=`{_md_cell(oss.get('openObject'))}`"
                    f" | openArray=`{_md_cell(oss.get('openArray'))}`"
                    f" | bareObject=`{_md_cell(oss.get('bareObject'))}`"
                    f" | missing=`{_md_cell(oss.get('missing'))}`"
                    f" | total=`{_md_cell(oss.get('total'))}`"
                )
            ]
            if isinstance((oss := bundle.get("outputSchemaSummary")), Mapping)
            else []
        ),
        f"- `unionUriDigest`: `{_md_cell(bundle.get('unionUriDigest'))}`",
        f"- `partitionDigest`: `{_md_cell(bundle.get('partitionDigest'))}`",
        (
            f"- `authority`: `{_md_cell(bundle.get('authority'))}`"
            f" | `executionAllowed`: `{_md_cell(bundle.get('executionAllowed'))}`"
            f" | `autoImport`: `{_md_cell(bundle.get('autoImport'))}`"
            f" | `acceptanceGranted`: `{_md_cell(bundle.get('acceptanceGranted'))}`"
            f" | `productionGate`: `{_md_cell(bundle.get('productionGate'))}`"
        ),
        "",
        "## Partitions",
        "",
    ]
    partitions = bundle["partitions"]
    if partitions:
        lines.extend(
            [
                "| Partition ID | Index | Repos | Ops | Catalog Digest | Revision | Repositories |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for part in partitions:
            if not isinstance(part, Mapping):
                continue
            lines.append(
                f"| `{_md_cell(part.get('partitionId'))}` | `{_md_cell(part.get('partitionIndex'))}`"
                f" | `{_md_cell(part.get('repositoryCount'))}` | `{_md_cell(part.get('operationCount'))}`"
                f" | `{_md_cell(part.get('catalogDigest'))}` | `{_md_cell(part.get('revision'))}`"
                f" | {_md_cell(part.get('repositories') or [])} |"
            )
    else:
        lines.append("_none_")

    non_closed = bundle.get("nonClosedOperations")
    if isinstance(non_closed, list) and non_closed:
        lines.extend(
            [
                "",
                "## Non-Closed Output Schemas",
                "",
                "| Owner | Classification | URI |",
                "|---|---|---|",
            ]
        )
        for row in non_closed:
            if not isinstance(row, Mapping):
                continue
            lines.append(
                f"| `{_md_cell(row.get('owner'))}` | `{_md_cell(row.get('classification'))}`"
                f" | `{_md_cell(row.get('uri'))}` |"
            )

    return "\n".join(lines) + "\n"


def load_repo_registry(path: str | Path, *, refresh: bool = True) -> dict[str, Any]:
    raw = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        raise ValueError("invalid repo registry schema")
    return refresh_repo_registry(raw) if refresh else raw


class LocalCatalogReader:
    """Serve an offline registry snapshot with ApiFit preview confirmation."""

    def __init__(self, registry: Mapping[str, Any]):
        if not isinstance(registry, Mapping) or registry.get("schema") != SCHEMA:
            raise ValueError("invalid repo registry schema")
        snapshot = registry.get("apiFitCatalog")
        if not isinstance(snapshot, Mapping) or snapshot.get("schema") != CATALOG_SCHEMA:
            raise ValueError("invalid ApiFit catalog")
        self._snapshot = copy.deepcopy(dict(snapshot))

    def __call__(self, endpoint: str, query: Mapping[str, str]) -> dict[str, Any]:
        if endpoint == "/v1/poa/registry":
            if query.get("view") != "apifit":
                raise ValueError("invalid_view")
            return copy.deepcopy(self._snapshot)
        if endpoint == "/v1/poa/preview":
            if query.get("catalog_digest") != self._snapshot.get("catalogDigest"):
                raise HTTPError(endpoint, 409, "catalog_changed", None, None)
            operation_id = query.get("operation_id")
            uri = query.get("uri")
            operation = next(
                (
                    row
                    for row in self._snapshot.get("operations", [])
                    if row.get("id") == operation_id and row.get("uri") == uri
                ),
                None,
            )
            if operation is None:
                raise HTTPError(endpoint, 409, "catalog_changed", None, None)
            return {
                "schema": PREVIEW_SCHEMA,
                "catalogDigest": self._snapshot["catalogDigest"],
                "revision": self._snapshot["revision"],
                "expiresAt": self._snapshot["expiresAt"],
                "operation": copy.deepcopy(operation),
                "executed": False,
                "executionAllowed": False,
            }
        raise ValueError("unknown_endpoint")


def build_diagnostic_catalog(registry: Mapping[str, Any], arguments: Mapping[str, Any] | None = None):
    """Build a CoTutorial DiagnosticCatalog backed by one local registry."""
    from cotutorial.diagnostic_catalog import DiagnosticCatalog

    reader = LocalCatalogReader(registry)
    snapshot = registry["apiFitCatalog"]
    labels = registry.get("operationLabels")
    labels = labels if isinstance(labels, Mapping) else {}
    grouped: dict[str, list[tuple[str, str]]] = {}
    order: list[str] = []
    for operation in snapshot.get("operations", []):
        operation_id = str(operation.get("id") or "")
        if not operation_id:
            continue
        owner = str(operation.get("owner") or "")
        if owner not in grouped:
            grouped[owner] = []
            order.append(owner)
        label = str(labels.get(operation_id) or operation.get("uri") or "").strip()
        if not label:
            label = operation_id
        grouped[owner].append((operation_id, label[:256]))
    # Host diagnostics come first: they stay the choices for a query that names no service.
    builtin = [owner for owner, _ in _BUILTINS]
    operations: dict[str, str] = {}
    for owners in (
        [owner for owner in order if owner in builtin],
        [owner for owner in order if owner not in builtin],
    ):
        for rows in zip_longest(*(grouped[owner] for owner in owners)):
            operations.update(row for row in rows if row is not None)
    if not operations:
        raise ValueError("empty_catalog")
    return DiagnosticCatalog(
        read=reader,
        operations=operations,
        arguments=dict(arguments or {}),
    )


def diagnostic_catalog_from_env(environ: Mapping[str, str] | None = None):
    """Load the registry selected by COTUTORIAL_REPO_REGISTRY, or None when unset."""
    env = os.environ if environ is None else environ
    raw = str(env.get("COTUTORIAL_REPO_REGISTRY") or "").strip()
    if not raw:
        return None
    return build_diagnostic_catalog(load_repo_registry(raw))
