# SPDX-License-Identifier: Apache-2.0
"""Read-only source vs installed runtime parity preflight for CoTutorial.

Compares package version, Python interpreter version, ``dockuri.json`` manifest
SHA-256, CLI subcommand flags, and optional ``repo-registry`` operation catalog
without ever mutating the active virtual environment or granting authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUNTIME_PARITY_SCHEMA = "cotutorial.runtime-parity-preflight/v1"
_HOST_PATH_RE = re.compile(r"(?:/h" + r"ome/[^\s\"',;:)]+|[A-Za-z]:\\U" + r"sers\\[^\s\"',;:)]+)")
_FLAG_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])--[a-z][a-z0-9-]*")
_SECRET_VALUE_RE = re.compile(
    r"(?:"
    + "gh"
    + r"[pousr]_[A-Za-z0-9_]{16,}|"
    + "github_"
    + r"pat_[A-Za-z0-9_]{16,}|"
    + "sk"
    + r"-[A-Za-z0-9_-]{16,}|"
    + "AK"
    + r"IA[0-9A-Z]{16}|"
    + "-----BEGIN [A-Z0-9 ]*PRI"
    + r"VATE KEY-----)",
    re.IGNORECASE,
)


def _scrub_text(value: str) -> str:
    cleaned = _SECRET_VALUE_RE.sub("[REDACTED_SECRET]", value)
    return _HOST_PATH_RE.sub("[REDACTED_PATH]", cleaned)


def _scrub_obj(value: Any) -> Any:
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, Mapping):
        return {str(k): _scrub_obj(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_obj(item) for item in value]
    return value


def _canonical_sha256(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _nonempty_str(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text if text else None
    return None


def _sorted_unique_strings(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return []
    return sorted({item.strip() for item in value if isinstance(item, str) and item.strip()})


def _parse_help_flags(help_text: str) -> list[str]:
    return sorted(set(_FLAG_TOKEN_RE.findall(help_text)))


def _md_cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        text = ", ".join(_md_cell(item) for item in value) or "-"
    else:
        text = str(value)
    text = _scrub_text(text).replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()
    return text or "-"


def _hash_dockuri_manifest(root: Path) -> tuple[str | None, str | None]:
    for rel in ("dockuri.json", "src/dockuri.json", "operations/dockuri.json"):
        candidate = root / rel
        if candidate.is_file():
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            return rel, digest
    return None, None


def _read_pyproject_version(source_root: Path) -> str | None:
    pyproject = source_root / "pyproject.toml"
    if not pyproject.is_file():
        return None
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = data.get("project")
    if isinstance(project, Mapping):
        return _nonempty_str(project.get("version"))
    return None


def _discovery_snapshot(
    payload: Mapping[str, Any], comparison_time: datetime | None,
) -> dict[str, Any]:
    """Validate a fresh CLI publication before comparing time-bound catalogs."""
    from .repo_registry import refresh_repo_registry, registry_freshness

    result: dict[str, Any] = {"operationIds": [], "catalogDigest": None, "discoveryOk": False}
    if not isinstance(payload, Mapping):
        return result
    labels = payload.get("operationLabels")
    catalog = payload.get("apiFitCatalog")
    if not isinstance(labels, Mapping) or not isinstance(catalog, Mapping):
        return result
    result["operationIds"] = sorted(labels)
    observed = _nonempty_str(catalog.get("catalogDigest"))
    generated = _nonempty_str(payload.get("generatedAt"))
    if not observed or not generated or catalog.get("executionAllowed") is not False:
        return result

    # expiresAt participates in the seal. Reproduce the original seal at its
    # own generation time first. Both operations below work on private copies.
    try:
        freshness = registry_freshness(payload)
        if freshness["publication"] != "VALID":
            return result
        if freshness["observations"] and freshness["freshness"] != "FRESH":
            return result
        if refresh_repo_registry(payload, now=generated)["apiFitCatalog"] != catalog:
            return result
        if comparison_time is not None:
            if datetime.fromisoformat(generated) < comparison_time:
                return result
            catalog = refresh_repo_registry(payload, now=comparison_time)["apiFitCatalog"]
            result.update(observedDigest=observed, comparisonTime=comparison_time.isoformat())
    except (ValueError, TypeError, OverflowError):
        return result
    result.update(catalogDigest=catalog["catalogDigest"], discoveryOk=True)
    return result


def _probe_repo_registry(
    cmd_prefix: Sequence[str],
    probe_roots: Sequence[Path],
    *,
    comparison_time: datetime | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    if not probe_roots:
        return {}
    with tempfile.TemporaryDirectory() as tmp_dir:
        out_path = Path(tmp_dir) / "registry.json"
        cmd = [*cmd_prefix, "repo-registry", "--include-dockuri-v1", "--json", "--output", str(out_path)]
        for root in probe_roots:
            cmd.extend(["--root", str(root)])
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=dict(env) if env is not None else None,
            check=False,
        )
        if proc.returncode != 0 or not out_path.is_file():
            return {"operationIds": [], "catalogDigest": None, "discoveryOk": False}
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        return _discovery_snapshot(payload, comparison_time)


def _collect_cli_flags(
    cmd_prefix: Sequence[str],
    subcommand: str,
    *,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    proc = subprocess.run(
        [*cmd_prefix, subcommand, "--help"],
        capture_output=True,
        text=True,
        env=dict(env) if env is not None else None,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"help_probe_failed:{subcommand}:{proc.returncode}:"
            + _scrub_text((proc.stderr or proc.stdout).strip()[:200])
        )
    return _parse_help_flags(proc.stdout)


def _python_for_bin(binary: Path) -> Path:
    sibling = binary.parent / "python"
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return sibling
    sibling3 = binary.parent / "python3"
    if sibling3.is_file() and os.access(sibling3, os.X_OK):
        return sibling3
    return Path(sys.executable)


def collect_source_snapshot(
    source_root: Path,
    *,
    subcommand: str = "repo-registry",
    probe_roots: Sequence[Path] = (),
    python_executable: str | Path | None = None,
    comparison_time: datetime | None = None,
) -> dict[str, Any]:
    """Collect read-only parity metadata from a CoTutorial source checkout."""
    root = Path(source_root).resolve()
    src_dir = root / "src"
    if not src_dir.is_dir():
        raise FileNotFoundError(f"source_src_missing:{src_dir.name}")
    version = _read_pyproject_version(root)
    manifest_rel, manifest_sha = _hash_dockuri_manifest(root)
    py_exe = str(python_executable or sys.executable)
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else str(src_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    py_ver_proc = subprocess.run(
        [py_exe, "-c", "import platform; print(platform.python_version())"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    py_version = _nonempty_str(py_ver_proc.stdout) if py_ver_proc.returncode == 0 else None
    cmd_prefix = [py_exe, "-c", "import sys; from cotutorial.cli import main; raise SystemExit(main(sys.argv[1:]))"]
    cli_flags = _collect_cli_flags(cmd_prefix, subcommand, env=env)
    discovery = _probe_repo_registry(cmd_prefix, probe_roots, env=env, comparison_time=comparison_time)

    snapshot: dict[str, Any] = {
        "version": version,
        "pythonVersion": py_version,
        "manifestPath": manifest_rel,
        "manifestSha256": manifest_sha,
        "moduleOriginKind": "src-checkout",
        "subcommand": subcommand,
        "cliFlags": cli_flags,
    }
    snapshot.update(discovery)
    return snapshot


# Run in the selected interpreter, including when its CoTutorial predates this
# probe. Only that distribution's file list may identify an installed manifest.
_INSTALLED_METADATA_PROBE = """
import hashlib, json, os, platform, sysconfig
from importlib.metadata import distribution, PackageNotFoundError
from pathlib import Path
import cotutorial

module = Path(cotutorial.__file__).resolve()
try:
    dist = distribution("cotutorial")
except PackageNotFoundError:
    dist = None

locations = {
    module.parent / "dockuri.json",
    module.parent.parent / "dockuri.json",
    Path(sysconfig.get_path("data")) / "share" / "cotutorial" / "dockuri.json",
}
manifest = None
if dist and Path(dist.locate_file("cotutorial/__init__.py")).resolve() == module:
    candidates = [
        Path(os.path.abspath(entry.locate()))
        for entry in dist.files or () if entry.name == "dockuri.json"
    ]
    matches = [path for path in candidates if path in locations]
    if len(matches) == 1:
        path = matches[0]
        if path.is_file() and path.resolve() == path:
            manifest = hashlib.sha256(path.read_bytes()).hexdigest()

print(json.dumps({
    "version": dist.version if dist else None,
    "pythonVersion": platform.python_version(),
    "moduleOriginKind": "site-packages" if "site-packages" in module.parts else "other",
    "manifestPath": "dockuri.json" if manifest else None,
    "manifestSha256": manifest,
}))
"""


def collect_installed_snapshot(
    installed_bin: str | Path | None = None,
    *,
    subcommand: str = "repo-registry",
    probe_roots: Sequence[Path] = (),
    comparison_time: datetime | None = None,
) -> dict[str, Any]:
    """Collect read-only parity metadata from the installed CoTutorial runtime."""
    resolved_str = str(installed_bin) if installed_bin is not None else shutil.which("cotutorial")
    if not resolved_str:
        raise FileNotFoundError("installed_cotutorial_not_found")
    binary = Path(resolved_str).resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise FileNotFoundError("installed_cotutorial_not_executable")

    py_exe = _python_for_bin(binary)
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    meta_proc = subprocess.run(
        [str(py_exe), "-I", "-B", "-c", _INSTALLED_METADATA_PROBE],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if meta_proc.returncode != 0:
        raise RuntimeError(
            "installed_metadata_probe_failed:" + _scrub_text((meta_proc.stderr or meta_proc.stdout).strip()[:200])
        )
    meta = json.loads(meta_proc.stdout)
    cli_flags = _collect_cli_flags([str(binary)], subcommand, env=env)
    discovery = _probe_repo_registry([str(binary)], probe_roots, env=env, comparison_time=comparison_time)

    snapshot: dict[str, Any] = {
        "version": _nonempty_str(meta.get("version")),
        "pythonVersion": _nonempty_str(meta.get("pythonVersion")),
        "manifestPath": _nonempty_str(meta.get("manifestPath")),
        "manifestSha256": _nonempty_str(meta.get("manifestSha256")),
        "moduleOriginKind": _nonempty_str(meta.get("moduleOriginKind")) or "unknown",
        "subcommand": subcommand,
        "cliFlags": cli_flags,
    }
    snapshot.update(discovery)
    return snapshot


def compare_runtime_snapshots(
    source: Mapping[str, Any],
    installed: Mapping[str, Any],
    *,
    subcommand: str = "repo-registry",
) -> dict[str, Any]:
    """Compare source and installed snapshots fail-closed without mutating either."""
    drifts: list[dict[str, Any]] = []

    for field in ("version", "manifestSha256", "pythonVersion"):
        src_val = _nonempty_str(source.get(field))
        inst_val = _nonempty_str(installed.get(field))
        if src_val is None or inst_val is None:
            drifts.append(
                {
                    "kind": f"unknown_{field}",
                    "field": field,
                    "source": src_val,
                    "installed": inst_val,
                }
            )
        elif src_val != inst_val:
            drifts.append(
                {
                    "kind": f"{field}_mismatch",
                    "field": field,
                    "source": src_val,
                    "installed": inst_val,
                }
            )

    src_flags = _sorted_unique_strings(source.get("cliFlags"))
    inst_flags = _sorted_unique_strings(installed.get("cliFlags"))
    missing_flags = sorted(set(src_flags) - set(inst_flags))
    extra_flags = sorted(set(inst_flags) - set(src_flags))
    if not src_flags or not inst_flags:
        drifts.append(
            {
                "kind": "unknown_cli_flags",
                "field": "cliFlags",
                "source": src_flags,
                "installed": inst_flags,
            }
        )
    elif missing_flags or extra_flags:
        drifts.append(
            {
                "kind": "cli_flags_mismatch",
                "field": "cliFlags",
                "source": missing_flags,
                "installed": extra_flags,
            }
        )

    has_discovery = (
        "operationIds" in source
        or "operationIds" in installed
        or "catalogDigest" in source
        or "catalogDigest" in installed
    )
    discovery_parity: dict[str, Any] = {"compared": False}
    if has_discovery:
        src_ops = _sorted_unique_strings(source.get("operationIds"))
        inst_ops = _sorted_unique_strings(installed.get("operationIds"))
        missing_ops = sorted(set(src_ops) - set(inst_ops))
        extra_ops = sorted(set(inst_ops) - set(src_ops))
        src_digest = _nonempty_str(source.get("catalogDigest"))
        inst_digest = _nonempty_str(installed.get("catalogDigest"))
        digest_match = src_digest is not None and inst_digest is not None and src_digest == inst_digest
        discovery_parity = {
            "compared": True,
            "sourceOperationCount": len(src_ops),
            "installedOperationCount": len(inst_ops),
            "missingOperationIdsInInstalled": missing_ops,
            "extraOperationIdsInInstalled": extra_ops,
            "sourceCatalogDigest": src_digest,
            "installedCatalogDigest": inst_digest,
            "catalogDigestMatch": digest_match,
        }
        if source.get("comparisonTime") or installed.get("comparisonTime"):
            discovery_parity.update(
                comparisonTime=source.get("comparisonTime"),
                sourceObservedDigest=source.get("observedDigest"),
                installedObservedDigest=installed.get("observedDigest"),
            )
            if (
                source.get("comparisonTime") != installed.get("comparisonTime")
                or not _nonempty_str(source.get("observedDigest"))
                or not _nonempty_str(installed.get("observedDigest"))
            ):
                drifts.append({"kind": "incomplete_catalog_comparison", "field": "comparisonTime"})
        if missing_ops or extra_ops:
            drifts.append(
                {
                    "kind": "operation_catalog_mismatch",
                    "field": "operationIds",
                    "source": missing_ops,
                    "installed": extra_ops,
                }
            )
        if not digest_match:
            drifts.append(
                {
                    "kind": "unknown_catalog_digest" if (src_digest is None or inst_digest is None) else "catalog_digest_mismatch",
                    "field": "catalogDigest",
                    "source": src_digest,
                    "installed": inst_digest,
                }
            )

    verdict = "PARITY_OK" if not drifts else "PARITY_BLOCKED"
    body: dict[str, Any] = _scrub_obj(
        {
            "schema": RUNTIME_PARITY_SCHEMA,
            "verdict": verdict,
            "subcommand": subcommand,
            "drifts": drifts,
            "cliParity": {
                "subcommand": subcommand,
                "sourceFlags": src_flags,
                "installedFlags": inst_flags,
                "missingInInstalled": missing_flags,
                "extraInInstalled": extra_flags,
            },
            "discoveryParity": discovery_parity,
            "mutatesActiveVenv": False,
            "grantsAuthority": False,
            "advisoryOnly": True,
        }
    )
    body["reportDigest"] = _canonical_sha256(body)
    return body


def render_runtime_parity_markdown(report: Mapping[str, Any]) -> str:
    """Render a deterministic Markdown summary of a runtime parity preflight report."""
    cli = report.get("cliParity") if isinstance(report.get("cliParity"), Mapping) else {}
    disc = report.get("discoveryParity") if isinstance(report.get("discoveryParity"), Mapping) else {}
    drifts = report.get("drifts") if isinstance(report.get("drifts"), Sequence) else []
    lines = [
        "# CoTutorial Runtime Parity Preflight",
        "",
        f"- `verdict`: `{_md_cell(report.get('verdict'))}`",
        f"- `subcommand`: `{_md_cell(report.get('subcommand'))}`",
        f"- `mutatesActiveVenv`: `{_md_cell(report.get('mutatesActiveVenv'))}` | `grantsAuthority`: `{_md_cell(report.get('grantsAuthority'))}` | `advisoryOnly`: `{_md_cell(report.get('advisoryOnly'))}`",
        f"- `reportDigest`: `{_md_cell(report.get('reportDigest'))}`",
        f"- CLI flags missing in installed: {_md_cell(cli.get('missingInInstalled'))}",
        f"- CLI flags extra in installed: {_md_cell(cli.get('extraInInstalled'))}",
    ]
    if disc.get("compared"):
        lines.append(
            f"- Discovery ops: source={_md_cell(disc.get('sourceOperationCount'))} "
            f"installed={_md_cell(disc.get('installedOperationCount'))} "
            f"catalogDigestMatch={_md_cell(disc.get('catalogDigestMatch'))}"
        )
    lines.extend(["", "## Drifts", ""])
    if drifts:
        lines.extend(["| Kind | Field | Source | Installed |", "| --- | --- | --- | --- |"])
        for row in drifts:
            if not isinstance(row, Mapping):
                continue
            lines.append(
                f"| `{_md_cell(row.get('kind'))}`"
                f" | `{_md_cell(row.get('field'))}`"
                f" | {_md_cell(row.get('source'))}"
                f" | {_md_cell(row.get('installed'))} |"
            )
    else:
        lines.append("_none_")
    return "\n".join(lines) + "\n"


def register_runtime_parity_parser(parser: argparse.ArgumentParser) -> None:
    """Register CLI options for the read-only ``runtime-parity`` subcommand."""
    parser.add_argument("--source-root", default=".", metavar="DIR", help="CoTutorial source checkout root (default: .)")
    parser.add_argument(
        "--installed-bin",
        default=None,
        metavar="PATH",
        help="Path to installed cotutorial executable (default: resolve on PATH)",
    )
    parser.add_argument(
        "--subcommand",
        default="repo-registry",
        help="CLI subcommand whose flags are compared (default: repo-registry)",
    )
    parser.add_argument(
        "--probe-root",
        action="append",
        default=[],
        metavar="DIR",
        help="Optional repository root for read-only repo-registry discovery comparison (repeatable)",
    )
    parser.add_argument("--json", action="store_true", help="Emit deterministic JSON report")
    parser.add_argument("--markdown", action="store_true", help="Emit deterministic Markdown summary")


def handle_runtime_parity(args: argparse.Namespace) -> int:
    """Run read-only runtime parity comparison. Exit 0=PARITY_OK, 1=PARITY_BLOCKED, 2=error."""
    try:
        probe_roots = [Path(p) for p in (args.probe_root or [])]
        comparison_time = datetime.now(timezone.utc).replace(microsecond=0) if probe_roots else None
        source = collect_source_snapshot(
            Path(args.source_root),
            subcommand=args.subcommand,
            probe_roots=probe_roots,
            comparison_time=comparison_time,
        )
        installed = collect_installed_snapshot(
            args.installed_bin,
            subcommand=args.subcommand,
            probe_roots=probe_roots,
            comparison_time=comparison_time,
        )
        report = compare_runtime_snapshots(source, installed, subcommand=args.subcommand)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        err = _scrub_text(str(exc))
        if getattr(args, "json", False):
            print(json.dumps({"schema": RUNTIME_PARITY_SCHEMA, "error": "runtime_parity_error", "detail": err}))
        else:
            print(f"runtime-parity error: {err}", file=sys.stderr)
        return 2

    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    elif getattr(args, "markdown", False):
        print(render_runtime_parity_markdown(report), end="")
    else:
        print(
            f"verdict={report['verdict']} subcommand={report['subcommand']} "
            f"drifts={len(report['drifts'])} mutatesActiveVenv=false digest={report['reportDigest']}"
        )
    return 0 if report["verdict"] == "PARITY_OK" else 1
