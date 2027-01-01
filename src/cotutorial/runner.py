"""Hybrid human+AI tutorial runner, read-only probe engine, and stdio MCP server."""

from __future__ import annotations

import difflib
import json
import hashlib
import logging
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import urllib.request
from pathlib import Path
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial import redact_secrets
from cotutorial._compiled import reduce_run_state, render_terminal_view
from cotutorial.auth import (
    DEFAULT_CLIENT_ID,
    DEFAULT_ISSUER,
    build_tellmesh_permission_url,
    list_lockerless_metadata,
    load_credentials,
    lockerless_credential_types,
    verify_grant_receipt,
    verify_userinfo,
)
from cotutorial.models import Tutorial, TutorialRun, TutorialStep
from cotutorial.action_routing import display_commands
from cotutorial.markdown_scenario import is_supported_markdown_scenario, parse_markdown_scenario
from cotutorial.oqllm_bridge import (
    analyze_blocker,
    generate_tutorial,
    load_builtin_templates,
    resolve_oqllm_base,
    resolve_oqllm_token,
    select_best_template,
)


def _find_repo_root(start: Optional[Path] = None) -> Optional[Path]:
    cur = (start or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _global_runs_directory() -> Path:
    return Path.home() / ".config" / "cotutorial" / "runs"


def runs_directory(base: Optional[Path] = None) -> Path:
    custom = os.environ.get("COTUTORIAL_RUNS_DIR")
    if custom:
        return Path(custom).expanduser()
    repo_root = _find_repo_root(base)
    if repo_root is not None:
        return repo_root / ".subactor" / "recovery" / "cotutorial" / "runs"
    return _global_runs_directory()


def _run_search_directories(base: Optional[Path] = None) -> List[Path]:
    primary = runs_directory(base)
    dirs: List[Path] = [primary]
    if not os.environ.get("COTUTORIAL_RUNS_DIR"):
        global_dir = _global_runs_directory()
        if primary.resolve() != global_dir.resolve():
            dirs.append(global_dir)
    return dirs


def save_run(run: TutorialRun, tutorial: Tutorial, base: Optional[Path] = None, *, markdown_check: bool = False) -> Path:
    rdir = runs_directory(base)
    rdir.mkdir(parents=True, exist_ok=True)
    path = rdir / f"{run.run_id}.json"
    payload = {"schema": "cotutorial.run-state/v1", "saved_at": int(time.time()), "tutorial": tutorial.to_dict(), "run": run.to_dict()}
    if markdown_check:
        payload["markdown_check"] = True
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
    if not os.environ.get("COTUTORIAL_RUNS_DIR"):
        global_path = _global_runs_directory() / f"{run.run_id}.json"
        if global_path.is_file() and global_path.resolve() != path.resolve():
            global_path.write_text(text, encoding="utf-8")
    return path


def _read_run_state(run_id: str, base: Optional[Path] = None) -> tuple[Path, Dict[str, Any]]:
    dirs = _run_search_directories(base)
    path: Optional[Path] = None
    for candidate_dir in dirs:
        candidate = candidate_dir / f"{run_id}.json"
        if candidate.is_file():
            path = candidate
            break
    if path is None:
        searched = ", ".join(str(d) for d in dirs)
        raise FileNotFoundError(f"Run state not found: {run_id} (searched: {searched})")
    return path, json.loads(path.read_text(encoding="utf-8"))


def refuse_markdown_resume(run_id: str) -> None:
    """A check of a Markdown scenario is saved for reading; resuming it would run the document."""
    try:
        state = _read_run_state(run_id)[1]
    except (FileNotFoundError, ValueError):
        return  # load_run reports a missing or damaged state
    if state.get("markdown_check"):
        raise TutorialNotFoundError(
            f"Run '{run_id}' is a check of a Markdown scenario; running it is not supported."
        )


def load_run(run_id: str, base: Optional[Path] = None) -> tuple[Tutorial, TutorialRun]:
    path, data = _read_run_state(run_id, base)
    if path.stem.startswith("google_scan_") or "scan" in data:
        raise ValueError("Read-only scan snapshot. Use google-scan --status RUN_ID.")
    tut = Tutorial.from_dict(data["tutorial"])
    rdata = data["run"]
    return tut, TutorialRun(
        run_id=rdata["run_id"], tutorial_id=rdata["tutorial_id"], plan_hash=rdata["plan_hash"],
        overall_status=rdata["overall_status"], step_results=rdata["step_results"],
        waves=rdata["waves"], oqllm_analysis=rdata.get("oqllm_analysis"),
    )


def _probe_gh_org_installations(probe: Dict[str, Any]) -> Dict[str, Any]:
    org, repo = str(probe.get("org") or "heyasa"), str(probe.get("repo") or "")
    expected_slug = str(probe.get("expected_app_slug") or "willman-integration")
    expected_var = str(probe.get("expected_var") or "WILLMAN_APP_ID")
    if not shutil.which("gh"):
        return {"status": "failed", "needs_human": False, "message": "gh CLI is not installed"}
    installs_res = subprocess.run(["gh", "api", f"/orgs/{org}/installations", "--jq", ".installations[] | {app_id,app_slug}"],
                                  capture_output=True, text=True, timeout=15, check=False)
    installed_slugs: List[str] = []
    if installs_res.returncode == 0:
        for line in installs_res.stdout.splitlines():
            if line.strip():
                try:
                    installed_slugs.append(str(json.loads(line).get("app_slug", "")))
                except Exception:
                    pass
    vars_out = subprocess.run(["gh", "variable", "list", "--repo", repo], capture_output=True, text=True, timeout=15, check=False).stdout.strip() if repo else ""
    vault = list_lockerless_metadata()
    matched_vault = [e["name"] for e in vault.get("entries", []) if expected_slug in e["name"].lower() or "willman" in e["name"].lower()]
    has_app, has_var = expected_slug in installed_slugs, expected_var in vars_out
    if has_app and has_var:
        return {"status": "passed", "message": f"App {expected_slug} installed in {org}; {expected_var} present in {repo}.", "installed_apps": installed_slugs}
    return {
        "status": "passed" if installs_res.returncode == 0 else "failed",
        "needs_human": not has_app,
        "installed_apps": installed_slugs,
        "has_expected_app": has_app,
        "has_expected_var": has_var,
        "lockerless_matches": matched_vault,
        "message": f"Observed org '{org}' installations={installed_slugs or 'none'}; missing '{expected_slug}' (PAT cannot create/install GitHub Apps or PEM). Repo var {expected_var} present={has_var}; Lockerless matches={matched_vault or 'none'}.",
    }


def _probe_lockerless_entry(probe: Dict[str, Any]) -> Dict[str, Any]:
    entry_name, req_fields = str(probe.get("entry_name") or ""), set(probe.get("required_fields") or [])
    vault = list_lockerless_metadata()
    if not vault.get("available"):
        return {"status": "failed", "needs_human": True, "message": f"Lockerless unavailable: {vault.get('reason')}"}
    for item in vault.get("entries", []):
        if item["name"] == entry_name:
            missing = sorted(req_fields - set(item.get("fields") or []))
            if not missing:
                return {"status": "passed", "message": f"Lockerless entry '{entry_name}' has required fields {sorted(req_fields)}."}
            # A probe can require a field the credential type does not define at all (a generated
            # tutorial asked for `app_id` on an `oauth_client` entry). Naming that difference is
            # the difference between "store the value" and "fix the probe".
            cred_type = str(item.get("credential_type") or "").strip()
            supported: List[str] = []
            unsupported: List[str] = []
            if cred_type:
                schema = lockerless_credential_types().get(cred_type) or {}
                supported = sorted(set(schema.get("required") or []) | set(schema.get("optional") or []))
                if supported:
                    unsupported = [field for field in missing if field not in supported]
            if unsupported:
                return {
                    "status": "failed",
                    "needs_human": True,
                    "message": (
                        f"Lockerless entry '{entry_name}' is credential_type '{cred_type}', which does not "
                        f"support field(s) {unsupported}; supported fields: {supported}. "
                        "The probe and the vault schema disagree: fix required_fields or store a supported field."
                    ),
                }
            detail = f"Lockerless entry '{entry_name}' missing fields: {missing}"
            if supported:
                detail += f" (credential_type '{cred_type}' supports: {supported})"
            return {"status": "failed", "needs_human": True, "message": detail}
    return {"status": "failed", "needs_human": True, "message": f"Lockerless entry '{entry_name}' not found (metadata-only check)."}


def _probe_dns_a(probe: Dict[str, Any]) -> Dict[str, Any]:
    hosts, expected_ip = [str(h) for h in (probe.get("hosts") or [])], str(probe.get("expected_ip") or "")
    results, mismatches = {}, []
    for host in hosts:
        res = subprocess.run(["dig", "+short", host, "A"], capture_output=True, text=True, timeout=10, check=False)
        ips = [line.strip() for line in res.stdout.splitlines() if line.strip() and not line.strip().endswith(".")]
        results[host] = ips
        if expected_ip and expected_ip not in ips:
            mismatches.append(f"{host}={ips or ['NXDOMAIN']}")
    if not mismatches:
        return {"status": "passed", "message": f"All hosts resolve to {expected_ip}.", "records": results}
    return {"status": "failed", "needs_human": True, "records": results, "message": f"DNS A mismatch vs {expected_ip}: {', '.join(mismatches)}"}


def _probe_http_origin(probe: Dict[str, Any]) -> Dict[str, Any]:
    url, origin_ip = str(probe.get("url") or ""), str(probe.get("origin_ip") or "")
    host = urllib.request.urlparse(url).hostname or ""
    if origin_ip and shutil.which("curl"):
        res = subprocess.run(["curl", "-skf", "--max-time", "10", "--resolve", f"{host}:443:{origin_ip}", url],
                             capture_output=True, text=True, timeout=15, check=False)
        if res.returncode == 0:
            return {"status": "passed", "message": f"Origin {origin_ip} {url} responded OK ({len(res.stdout)} B)."}
        return {"status": "failed", "message": f"Origin {origin_ip} {url} failed (rc={res.returncode}): {redact_secrets(res.stderr.strip()[:200])}"}
    return _probe_http_json({"url": url})


def _probe_http_json(probe: Dict[str, Any]) -> Dict[str, Any]:
    url, req_keys = str(probe.get("url") or ""), [str(k) for k in (probe.get("required_keys") or [])]
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        missing = [k for k in req_keys if k not in data]
        return {"status": "failed", "message": f"{url} missing JSON keys: {missing}"} if missing else {"status": "passed", "message": f"GET {url} returned valid JSON."}
    except Exception as exc:
        return {"status": "failed", "message": f"GET {url} failed: {type(exc).__name__}"}


def _probe_personauth_device(probe: Dict[str, Any]) -> Dict[str, Any]:
    creds = load_credentials()
    issuer, client_id = str(probe.get("issuer") or DEFAULT_ISSUER), str(probe.get("client_id") or DEFAULT_CLIENT_ID)
    if creds and creds.get("access_token"):
        try:
            info = verify_userinfo(str(creds["access_token"]), issuer=issuer, expected_client_id=client_id)
            return {"status": "passed", "message": f"PersonAuth signed in as {info.get('email')} ({info.get('principal')})."}
        except Exception as exc:
            return {"status": "failed", "needs_human": True, "message": f"Stored PersonAuth token invalid: {exc}"}
    return {"status": "failed", "needs_human": True, "message": "Not signed in to PersonAuth yet; run `cotutorial login`."}


def _probe_gitev_oqllm(_probe: Dict[str, Any]) -> Dict[str, Any]:
    """Check the assigned GitEv route without changing project settings."""
    from cotutorial.gitev_route import GitEvRoute, RouteError

    try:
        GitEvRoute().check()
    except RouteError as exc:
        return {"status": "failed", "probe": "gitev_oqllm", "message": str(exc)}
    return {"status": "passed", "probe": "gitev_oqllm", "message": "ready"}


def _probe_oqllm_ready(_probe: Dict[str, Any]) -> Dict[str, Any]:
    return {"status": "passed", "message": f"OQLLM base={resolve_oqllm_base()}, token_configured={bool(resolve_oqllm_token())}."}


def _probe_twinerd_vm(_probe: Dict[str, Any]) -> Dict[str, Any]:
    from cotutorial.twinerd_bridge import discover_twinerd_targets
    status = discover_twinerd_targets()
    if status.get("available"):
        first = status["targets"][0]
        return {
            "status": "passed",
            "message": f"Twinerd VM target={first.get('target_id')} novnc={first.get('novnc_url')} kvm_connector={status.get('kvm_connector_available')}.",
            "twinerd": status,
        }
    return {
        "status": "failed",
        "needs_human": True,
        "message": "No active Twinerd VM/noVNC target detected; connect via TellMesh group=twinerd.",
        "twinerd": status,
    }


def _probe_oql_scenario_store(probe: Dict[str, Any]) -> Dict[str, Any]:
    url = str(probe.get("url") or "").strip()
    required_commands = [str(c).strip() for c in (probe.get("required_commands") or []) if str(c).strip()]
    expected_sha = str(probe.get("expected_sha256") or "").strip()
    if not url:
        return {"status": "failed", "message": "oql_scenario_store probe missing url"}
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"status": "failed", "message": f"GET {url} failed: {type(exc).__name__}"}
    dsl = str(data.get("dsl") or "")
    if not dsl.strip():
        return {"status": "failed", "message": f"Scenario at {url} returned empty dsl"}
    missing = [cmd for cmd in required_commands if cmd not in dsl]
    if missing:
        return {
            "status": "failed",
            "scenario_id": data.get("id"),
            "missing_commands": missing,
            "message": f"Scenario {data.get('id') or url} missing required OQL commands: {missing}",
        }
    actual_sha = str(data.get("sha256") or "")
    if expected_sha and actual_sha and actual_sha != expected_sha:
        return {
            "status": "failed",
            "scenario_id": data.get("id"),
            "expected_sha256": expected_sha,
            "actual_sha256": actual_sha,
            "message": f"Scenario {data.get('id') or url} sha256 mismatch ({actual_sha} != {expected_sha})",
        }
    return {
        "status": "passed",
        "scenario_id": data.get("id"),
        "sha256": actual_sha,
        "bytes": data.get("bytes") or len(dsl.encode("utf-8")),
        "message": f"Scenario {data.get('id') or url} ready ({data.get('bytes') or len(dsl)} B, commands={required_commands or ['ok']}).",
    }


def _probe_expectation_failures(
    probe: Dict[str, Any], *, exit_code: int, stdout: str, stderr: str
) -> List[str]:
    """Return one message per failed EXPECT clause declared on the probe.

    A probe that declares no `exit` clause still has to exit 0: a verification command that
    failed must never be reported as a passed step just because its author left EXPECT out.
    """
    expect = probe.get("expect") or {}
    if not isinstance(expect, dict):
        return ["expect must be an object of EXPECT keys"]
    failures: List[str] = []
    try:
        wanted = int(expect.get("exit", 0))
    except (TypeError, ValueError):
        failures.append("EXPECT exit is not an integer")
    else:
        if exit_code != wanted:
            failures.append(f"EXPECT exit {wanted}, got {exit_code}")
    for key, haystack in (("stdout_matches", stdout), ("stderr_matches", stderr)):
        if key not in expect:
            continue
        pattern = str(expect.get(key) or "")
        if not pattern:
            failures.append(f"EXPECT {key} is empty")
        elif re.search(pattern, haystack, re.MULTILINE) is None:
            failures.append(f"{key.split('_')[0]} does not match {pattern!r}")
    if "stdout_contains" in expect:
        needle = str(expect.get("stdout_contains") or "")
        if not needle:
            failures.append("EXPECT stdout_contains is empty")
        elif needle not in stdout:
            failures.append(f"stdout does not contain {needle!r}")
    return failures


def _format_command_preview(command: str, limit: int = 200) -> str:
    """Keep both executable prefix and command tail visible within a bounded preview."""
    redacted = redact_secrets(command)
    if len(redacted) <= limit:
        return redacted
    head = max(1, (limit - 3) // 2)
    tail = max(1, limit - 3 - head)
    return f"{redacted[:head]}...{redacted[-tail:]}"


def _timed_out_probe(command: str, timeout: int, exc: subprocess.TimeoutExpired) -> Dict[str, Any]:
    """Report a probe that ran out of time apart from one that never started."""
    # POSIX attaches the partial output as bytes even when text mode was requested.
    raw = exc.stdout or b""
    stdout = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    result: Dict[str, Any] = {
        "status": "failed",
        "probe": "shell",
        "timed_out": True,
        "message": f"shell probe timed out after {timeout}s: {_format_command_preview(command, limit=200)}",
    }
    if stdout:
        result["stdout"] = stdout[:2000]
    return result


def _artifact_path(entry: Any) -> Optional[Path]:
    """Return a declared artifact path when it stays inside the working directory."""
    if not isinstance(entry, str) or not entry.strip():
        return None
    path = Path(entry)
    if path.is_absolute() or ".." in path.parts:
        return None
    # A link anywhere on the way would let the bound name point at some other file.
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        return None
    return path


def _artifact_digests(declared: Any) -> tuple[List[Dict[str, Any]], List[str]]:
    """Hash the files a probe declares as its output; every one that cannot be bound is a failure."""
    if not isinstance(declared, list) or not declared:
        return [], ["probe artifacts must be a non-empty list of relative paths"]
    bound: List[Dict[str, Any]] = []
    failures: List[str] = []
    for entry in declared:
        path = _artifact_path(entry)
        if path is None:
            failures.append(f"artifact {entry!r} must be a relative path without '..' or symlinks")
            continue
        if any(item["path"] == entry for item in bound):
            failures.append(f"artifact {entry!r} is declared twice")
            continue
        if not path.is_file():
            failures.append(f"artifact {entry!r} is missing or not a regular file")
            continue
        try:
            digest, size = hashlib.sha256(), 0
            with path.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
        except OSError as exc:
            failures.append(f"artifact {entry!r} is unreadable: {type(exc).__name__}")
            continue
        bound.append({"path": entry, "bytes": size, "sha256": digest.hexdigest()})
    return bound, failures


def _probe_shell(
    probe: Dict[str, Any],
    *,
    allow_shell: bool = False,
    command_timeout: Optional[int] = None,
) -> Dict[str, Any]:
    """Run one declared verification command and judge it against its EXPECT clauses.

    The command is split with `shlex` and never handed to a shell interpreter, and it runs
    only when the caller passed `--allow-shell-probes`. Without that opt-in the probe fails
    closed: an unverified step must not be reported as passed.
    """
    command = str(probe.get("command") or "").strip()
    if not command:
        return {"status": "failed", "probe": "shell", "message": "shell probe missing command"}
    if not allow_shell:
        return {
            "status": "failed",
            "probe": "shell",
            "message": "--allow-shell-probes is required to run shell probes; refusing to report an unverified step as passed.",
        }
    argv = shlex.split(command)
    if not argv:
        return {"status": "failed", "probe": "shell", "message": "shell probe command is empty after parsing"}
    default_timeout = _parse_command_timeout(command_timeout, default=20)
    timeout = _parse_command_timeout(probe.get("timeout"), default=default_timeout)
    try:
        res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        return _timed_out_probe(command, timeout, exc)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "failed", "probe": "shell", "message": f"shell probe did not run: {type(exc).__name__}"}
    stdout, stderr = res.stdout or "", res.stderr or ""
    result: Dict[str, Any] = {
        "probe": "shell",
        "exit": res.returncode,
        "stdout": stdout[:2000],
        "stdoutSha256": hashlib.sha256(stdout.encode("utf-8")).hexdigest(),
    }
    failures = _probe_expectation_failures(probe, exit_code=res.returncode, stdout=stdout, stderr=stderr)
    if "artifacts" in probe:
        artifacts, artifact_failures = _artifact_digests(probe["artifacts"])
        result["artifacts"] = artifacts
        failures.extend(artifact_failures)
    if failures:
        # The command usually says why it failed on stderr; without it the operator only sees
        # "EXPECT exit 0, got 1". Redacted and truncated so a failure message stays shareable.
        tail = redact_secrets(stderr.strip())[-300:].strip()
        message = "; ".join(failures)
        if tail:
            message += f" | stderr: {tail}"
        result.update({
            "status": "failed",
            "message": message,
            "stderrSha256": hashlib.sha256(stderr.encode("utf-8")).hexdigest(),
        })
        return result
    result.update({
        "status": "passed",
        "message": f"shell probe exited {res.returncode} ({len(stdout)} B stdout).",
    })
    return result


def _probe_file_contains(probe: Dict[str, Any]) -> Dict[str, Any]:
    path = str(probe.get("path") or "").strip()
    needle = str(probe.get("text") or "")
    if not path:
        return {"status": "failed", "probe": "file_contains", "message": "file_contains probe missing path"}
    if not needle:
        return {"status": "failed", "probe": "file_contains", "message": "file_contains probe missing text"}
    try:
        data = Path(path).expanduser().read_text(encoding="utf-8", errors="replace")[:1_048_576]
    except OSError as exc:
        return {"status": "failed", "probe": "file_contains", "message": f"{path} unreadable: {type(exc).__name__}"}
    found = re.search(needle, data, re.MULTILINE) is not None if probe.get("regex") else needle in data
    if not found:
        return {"status": "failed", "probe": "file_contains", "path": path, "message": f"{path} does not contain {needle!r}"}
    return {
        "status": "passed",
        "probe": "file_contains",
        "path": path,
        "bytes": len(data.encode("utf-8")),
        "message": f"{path} contains {needle!r}.",
    }


def _probe_git_ref(probe: Dict[str, Any]) -> Dict[str, Any]:
    repo = str(probe.get("repo") or ".").strip()
    ref = str(probe.get("ref") or "HEAD").strip()
    expected = str(probe.get("expected") or "").strip()
    res = subprocess.run(
        ["git", "-C", repo, "rev-parse", "--verify", ref],
        capture_output=True, text=True, timeout=10, check=False,
    )
    if res.returncode != 0:
        return {
            "status": "failed",
            "probe": "git_ref",
            "message": f"git -C {repo} rev-parse {ref} failed: {redact_secrets((res.stderr or '').strip()[:200])}",
        }
    sha = (res.stdout or "").strip()
    if expected and not sha.startswith(expected):
        return {
            "status": "failed",
            "probe": "git_ref",
            "ref": ref,
            "expected": expected,
            "actual": sha,
            "message": f"{ref} is {sha[:12]} but {expected[:12]} was expected",
        }
    return {"status": "passed", "probe": "git_ref", "ref": ref, "sha": sha, "message": f"{ref} resolves to {sha[:12]}."}



def _probe_needs_probe(probe: Dict[str, Any]) -> Dict[str, Any]:
    """Refuse to verify: the shipped template cannot know what to observe here.

    This is the honest placeholder for a verification step that depends on the operator's
    repository, PR number or URL. It fails closed and names the exact way to supply the probe,
    instead of reporting an unverified step that looks done.
    """
    reason = str(probe.get("reason") or "").strip()
    message = "this step needs an operator probe"
    if reason:
        message += f" ({reason})"
    message += ": pass --probe STEP_ID=<json probe spec> or declare a probe in the tutorial"
    return {"status": "failed", "needs_human": True, "probe": "needs_probe", "message": message}


def execute_read_probe(
    probe: Optional[Dict[str, Any]],
    *,
    allow_shell: bool = False,
    command_timeout: Optional[int] = None,
) -> Dict[str, Any]:
    if not probe or not isinstance(probe, dict):
        # A read step that observes nothing must not report success. `unverified` is not one
        # of the statuses that count as completed, so the run stops claiming it is green and
        # any dependent step stays blocked until a probe is declared.
        return {
            "status": "unverified",
            "message": "No probe configured; this step is not verified.",
        }
    if str(probe.get("type") or "") == "shell":
        return _probe_shell(probe, allow_shell=allow_shell, command_timeout=command_timeout)
    handlers = {
        "gh_org_installations": _probe_gh_org_installations,
        "lockerless_entry_exists": _probe_lockerless_entry,
        "dns_a": _probe_dns_a,
        "http_origin": _probe_http_origin,
        "http_json": _probe_http_json,
        "personauth_device_probe": _probe_personauth_device,
        "oqllm_ready": _probe_oqllm_ready,
        "gitev_oqllm": _probe_gitev_oqllm,
        "twinerd_vm_probe": _probe_twinerd_vm,
        "oql_scenario_store": _probe_oql_scenario_store,
        "needs_probe": _probe_needs_probe,
        "file_contains": _probe_file_contains,
        "git_ref": _probe_git_ref,
    }
    fn = handlers.get(str(probe.get("type") or ""))
    return fn(probe) if fn is not None else {"status": "failed", "message": f"Unsupported read probe type: {probe.get('type')}"}


def _lockerless_entry_state(name: str, *, field: str, origin: str) -> tuple[bool, bool, datetime | None]:
    vault = list_lockerless_metadata()
    if not vault.get("available"):
        return False, False, None
    clean_origin = origin.rstrip("/")
    for item in vault.get("entries", []):
        if item.get("name") != name:
            continue
        if field not in (item.get("fields") or []):
            continue
        origins = [str(value).rstrip("/") for value in (item.get("origins") or [])]
        if clean_origin and clean_origin not in origins:
            continue
        raw = item.get("updated_at")
        if not raw:
            return True, True, None
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00").replace("z", "+00:00"))
        except ValueError:
            return True, True, None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return True, True, parsed
    return True, False, None


def wait_for_human_input(step, *, timeout_seconds: Optional[float] = None) -> Dict[str, Any]:
    """Serve a form-only link, wait for Lockerless to receive the value, never echo it."""
    from cotutorial.workspace_server import create_workspace_server

    cfg = step.human_input if isinstance(step.human_input, dict) else {}
    name = str(cfg.get("vault_name") or "").strip()
    origin = str(cfg.get("origin") or "").strip().rstrip("/")
    field = str(cfg.get("field") or "token").strip()
    kind = str(cfg.get("kind") or "otp").strip()
    title = str(cfg.get("title") or step.title)
    if not name or not origin:
        return {"status": "awaiting_human", "message": "human_input needs vault_name and origin.",
                "bang_links": list(step.bang_links), "bang_commands": list(step.bang_commands)}
    try:
        timeout = float(timeout_seconds if timeout_seconds is not None else cfg.get("timeout_seconds", 300))
    except (TypeError, ValueError):
        timeout = 300.0
    timeout = max(1.0, min(timeout, 3600.0))

    _, baseline_exists, baseline_updated = _lockerless_entry_state(name, field=field, origin=origin)
    srv = create_workspace_server(
        port=0, form_only=True, form_title=title, vault_name=name,
        vault_origin=origin, vault_field=field, form_kind=kind,
    )
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    print(f"!{url}", flush=True)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            available, exists, updated = _lockerless_entry_state(name, field=field, origin=origin)
            ready = available and exists and (
                not baseline_exists
                or (baseline_updated is not None and updated is not None and updated > baseline_updated)
            )
            if ready:
                return {
                    "status": "completed",
                    "message": f"Received '{field}' through the cotutorial form into Lockerless '{name}'.",
                    "bang_links": [url],
                    "human_input": {"vault_name": name, "origin": origin, "field": field, "stored": True},
                }
            time.sleep(2)
        return {
            "status": "awaiting_human",
            "message": f"No value for Lockerless '{name}' within {timeout:g}s. Open the link and submit it.",
            "bang_links": [url],
            "human_input": {"vault_name": name, "origin": origin, "field": field, "stored": False},
        }
    finally:
        srv.shutdown()
        srv.server_close()


def _is_builtin_id(target: str) -> bool:
    from cotutorial.oqllm_bridge import get_template
    return get_template(target) is not None


def _resolve_target_from_url(target: str) -> str:
    """Resolve portal/API tutorial URLs (`/v1/plans/<id>`, `/v1/user/tutorials/<id>`, `?template=<id>`, `?run=<id>`)."""
    raw = (target or "").strip()
    if not raw.startswith(("http://", "https://")):
        return raw
    import urllib.parse as _up

    parsed = _up.urlparse(raw)
    qs = _up.parse_qs(parsed.query)
    if qs.get("template"):
        return str(qs["template"][0]).strip()
    for prefix in ("/v1/plans/", "/v1/user/tutorials/"):
        if parsed.path.startswith(prefix):
            seg = parsed.path[len(prefix) :].strip("/")
            if seg:
                return seg
    if qs.get("run"):
        return str(qs["run"][0]).strip()
    return raw


_REGISTRY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,}$")


class TutorialNotFoundError(RuntimeError):
    """A registry-id-shaped target is absent; never replace it with a generated tutorial.

    Generating a tutorial from an unknown id is how `cotutorial run <typo>` silently ran a
    completely different flow. A slug-shaped target is an identifier, so a miss must fail.
    """


def _looks_like_registry_id(text: str) -> bool:
    value = str(text or "").strip()
    if not value or value.startswith(("http://", "https://")):
        return False
    if any(ch.isspace() for ch in value) or "/" in value or "\\" in value:
        return False
    return _REGISTRY_ID_RE.match(value) is not None


def _unknown_tutorial_message(target: str) -> str:
    suggestions: List[str] = []
    try:
        from cotutorial.portal_sync import list_user_registry_tutorials

        ids = [str(item.get("id") or "").strip() for item in list_user_registry_tutorials()]
        suggestions = difflib.get_close_matches(target, [i for i in ids if i], n=3, cutoff=0.6)
    except Exception:
        suggestions = []
    hint = f" Closest registry ids: {', '.join(suggestions)}." if suggestions else ""
    return (
        f"No tutorial named '{target}' in the PersonAuth registry.{hint} "
        "Registry ids are matched exactly and a slug-shaped target is never generated "
        "implicitly; pass a file path, an id from `cotutorial registry list`, or ask for a "
        "generated tutorial explicitly with `cotutorial generate`. "
        "Ids containing an 'sk-' fragment may be stored redacted (REG-001)."
    )


def is_local_markdown_scenario(target: str) -> bool:
    """Whether a target names a local Markdown scenario, also when the file is missing."""
    resolved = _resolve_target_from_url(target)
    return bool(resolved) and not resolved.startswith(("http://", "https://")) and is_supported_markdown_scenario(resolved)


def refuse_markdown_run(target: str) -> None:
    """Every command that can execute a plan calls this before it reads the target.

    A plan that was read or rendered with variables no longer shows where it came from.
    """
    if is_local_markdown_scenario(target):
        raise TutorialNotFoundError(
            f"'{target}' is a Markdown scenario. It can only be read and checked, with "
            "`cotutorial plan` or `cotutorial verify`; running it is not supported."
        )


def _resolve_tutorial(target: str, *, template_id: Optional[str] = None, use_llm: bool = True) -> Tutorial:
    # A document name never reaches the registry or a model.
    refuse_markdown_run(target)
    resolved = _resolve_target_from_url(target)
    if resolved and not resolved.startswith(("http://", "https://")):
        local_path = Path(resolved).expanduser()
        if local_path.is_file():
            try:
                raw_doc = json.loads(local_path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                detail = getattr(exc, "msg", str(exc))
                raise TutorialNotFoundError(
                    f"Tutorial file '{local_path}' is not a JSON tutorial ({detail}). "
                    "`cotutorial verify` requires the JSON form; generate it with "
                    "`cotutorial generate --format json` (markdown is human-only output)."
                ) from exc
            if isinstance(raw_doc, dict) and isinstance(raw_doc.get("tutorial"), dict):
                raw_doc = raw_doc["tutorial"]
            if isinstance(raw_doc, dict):
                return Tutorial.from_dict(raw_doc)
    if template_id or _is_builtin_id(resolved):
        return generate_tutorial(resolved, template_id=template_id or resolved, use_llm=False)

    from cotutorial.portal_sync import get_user_registry_tutorial, tutorial_from_registry_doc

    reg_doc = get_user_registry_tutorial(target if target.startswith(("http://", "https://")) else resolved)
    if reg_doc is not None:
        return Tutorial.from_dict(tutorial_from_registry_doc(reg_doc))
    if _looks_like_registry_id(resolved):
        raise TutorialNotFoundError(_unknown_tutorial_message(resolved))
    return generate_tutorial(resolved, template_id=template_id, use_llm=use_llm)


def plan_tutorial(target: str, *, template_id: Optional[str] = None) -> tuple[Tutorial, List[Dict[str, Any]]]:
    if is_local_markdown_scenario(target):
        tut = _read_markdown_plan(_resolve_target_from_url(target))
    else:
        tut = _resolve_tutorial(target, template_id=template_id, use_llm=False)
    return tut, tut.validate()


def _read_markdown_plan(target: str) -> Tutorial:
    """The one plan block of a local Markdown scenario. Nothing in the document runs."""
    try:
        found = parse_markdown_scenario(Path(target).expanduser(), require_embedded_json=True)
        return Tutorial.from_dict(found.plan or {})
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise TutorialNotFoundError(f"Markdown scenario '{target}' has no valid plan: {exc}") from exc


def verify_tutorial(
    target: str,
    *,
    template_id: Optional[str] = None,
    use_llm: bool = False,
    allow_shell_probes: bool = False,
    from_markdown: bool = False,
) -> tuple[Tutorial, TutorialRun]:
    """Run only the read probes. `from_markdown` marks a rendered copy of a Markdown scenario."""
    return run_tutorial(
        target, template_id=template_id, dry_run=True, yes=False, use_llm=use_llm, allow_shell_probes=allow_shell_probes,
        markdown_check=from_markdown or is_local_markdown_scenario(target),
    )


def _parse_command_allowlist(entries: tuple[str, ...]) -> tuple[List[str], Dict[str, List[str]]]:
    """Split `--cmd` entries into global allowlist strings and per-step bindings.

    `--cmd "make test"` permits that exact command string for a step that declares it;
    `--cmd step-3="make deploy"` binds one command to one step id. Matching is exact string
    equality — never a prefix or a wildcard — so approval cannot silently widen.
    """
    global_allowed: List[str] = []
    per_step: Dict[str, List[str]] = {}
    for raw in entries or ():
        text = str(raw or "").strip()
        if not text:
            continue
        step_id, sep, command = text.partition("=")
        step_id, command = step_id.strip(), command.strip()
        if sep and step_id and command and not any(ch in step_id for ch in " \t"):
            per_step.setdefault(step_id, []).append(command)
            continue
        global_allowed.append(text)
    return global_allowed, per_step


DEFAULT_SHELL_COMMAND_TIMEOUT = 30


def _unexecuted_step(step: TutorialStep) -> Dict[str, Any]:
    """The standard executor only plans, so an authorized step is still not done."""
    from cotutorial.surface_executor import redact_surface_action

    return {
        "status": "awaiting_human",
        "executed": False,
        "message": (
            "Authorized, but not executed: the standard executor only plans mutating steps. "
            "Use --executor shell and allow each command with --cmd."
        ),
        "bang_links": list(step.bang_links),
        "bang_commands": [redact_surface_action(c) for c in step.bang_commands],
    }


def _parse_command_timeout(value: Any, *, default: int = DEFAULT_SHELL_COMMAND_TIMEOUT) -> int:
    """Return a positive integer command timeout, falling back to ``default``."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _declared_step_commands(step: TutorialStep) -> List[Dict[str, Any]]:
    """Collect a step's executable commands with their expected exit code.

    `actions[*].cmd` is what ticket-051 executes. Registry normalization instead publishes
    `actions[*] = {"uri": "shell://local/exec", "payload": {"command": …}}`, so that shape is
    accepted too — but only behind a `shell://` uri, so a sensor action is never mistaken for
    a command. `actions[*].expect.exit` (from `registry save --expect-exit`) states which exit
    code counts as success, defaulting to 0.
    """
    commands: List[Dict[str, Any]] = []

    def _expected(action: Dict[str, Any], payload: Optional[Dict[str, Any]] = None) -> int:
        for candidate in (action.get("expect"), (payload or {}).get("expect")):
            if isinstance(candidate, dict):
                value = candidate.get("exit")
                if isinstance(value, int):
                    return value
        return 0

    def _declared_timeout(action: Dict[str, Any], payload: Optional[Dict[str, Any]] = None) -> Optional[int]:
        for raw in (action.get("timeout"), (payload or {}).get("timeout")):
            if isinstance(raw, bool) or raw is None:
                continue
            try:
                parsed = int(raw)
            except (TypeError, ValueError):
                continue
            if parsed > 0:
                return parsed
        return None

    for action in step.actions or []:
        if not isinstance(action, dict):
            continue
        direct = str(action.get("cmd") or "").strip()
        if direct:
            commands.append({
                "command": direct,
                "expect_exit": _expected(action),
                "timeout": _declared_timeout(action),
            })
            continue
        payload = action.get("payload")
        uri = str(action.get("uri") or "")
        if isinstance(payload, dict) and uri.startswith("shell://"):
            text = str(payload.get("command") or "").strip()
            if text:
                commands.append({
                    "command": text,
                    "expect_exit": _expected(action, payload),
                    "timeout": _declared_timeout(action, payload),
                })
    return commands


def _execute_step_commands(
    step: TutorialStep,
    *,
    global_allowed: List[str],
    per_step: Dict[str, List[str]],
    command_timeout: int = DEFAULT_SHELL_COMMAND_TIMEOUT,
) -> Dict[str, Any]:
    """Run one approved step command set, or refuse loudly. Never shell-interpreted."""
    default_timeout = _parse_command_timeout(command_timeout)
    declared_entries = _declared_step_commands(step)
    declared_by_cmd = {entry["command"]: entry for entry in declared_entries}
    bound = [
        {
            "command": cmd,
            "expect_exit": declared_by_cmd[cmd]["expect_exit"] if cmd in declared_by_cmd else 0,
            "timeout": declared_by_cmd[cmd].get("timeout") if cmd in declared_by_cmd else None,
        }
        for cmd in (per_step.get(step.id) or [])
    ]
    declared = [entry["command"] for entry in declared_entries]
    if bound:
        approved, refused = bound, []
    else:
        approved = [entry for entry in declared_entries if entry["command"] in global_allowed]
        refused = [entry["command"] for entry in declared_entries if entry["command"] not in global_allowed]
    if refused:
        return {
            "status": "awaiting_human",
            "executor": "shell",
            "message": "Declared step command(s) are not allowlisted; pass --cmd with the exact string: "
            + "; ".join(refused),
            "declared_commands": declared,
        }
    if not approved:
        # `bang_commands` are display hints, not executable declarations: the template shows the
        # operator which command would do the work, but only `--cmd` authorises running it. Naming
        # them here turns a silent skip into the next action.
        hints = [str(hint).strip() for hint in (step.bang_commands or []) if str(hint).strip()]
        message = "Step declares no executable command; nothing was run."
        if hints:
            message = (
                "Step declares no executable command; nothing was run. Suggested: "
                + " | ".join(hints)
                + f'. Authorize one with --cmd {step.id}="<command>"'
            )
        return {
            "status": "skipped",
            "executor": "shell",
            "message": message,
            "declared_commands": declared,
            "suggested_commands": hints,
        }
    executed: List[Dict[str, Any]] = []
    for entry in approved:
        expected_exit = int(entry.get("expect_exit") or 0)
        entry_timeout = _parse_command_timeout(entry.get("timeout"), default=default_timeout)
        outcome = _probe_shell(
            {
                "type": "shell",
                "command": entry["command"],
                "expect": {"exit": expected_exit},
                "timeout": entry_timeout,
            },
            allow_shell=True,
        )
        executed.append({"command": entry["command"], **outcome})
        if outcome.get("status") != "passed":
            return {
                "status": "failed",
                "executor": "shell",
                "message": f"Step command failed: {entry['command']} ({outcome.get('message')})",
                "commands": executed,
            }
    return {
        "status": "passed",
        "executor": "shell",
        "message": f"{len(approved)} step command(s) exited as expected.",
        "commands": executed,
    }


def _parse_probe_overrides(entries: tuple[str, ...]) -> Dict[str, Dict[str, Any]]:
    """Parse `--probe STEP_ID=<json>` entries into per-step probe declarations.

    The operator supplies the probe a shipped tutorial cannot know (repository, PR number, URL).
    Invalid JSON or a non-object body is refused outright rather than silently ignored.
    """
    overrides: Dict[str, Dict[str, Any]] = {}
    for raw in entries or ():
        text = str(raw or "").strip()
        if not text:
            continue
        step_id, sep, body = text.partition("=")
        step_id, body = step_id.strip(), body.strip()
        if not sep or not step_id or not body:
            raise ValueError("--probe expects STEP_ID=<json probe spec>")
        try:
            parsed = json.loads(body)
        except ValueError as exc:
            raise ValueError(f"--probe for {step_id} is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict) or not str(parsed.get("type") or "").strip():
            raise ValueError(f"--probe for {step_id} must be a JSON object with a probe type")
        overrides[step_id] = parsed
    return overrides


_SURFACE_ENV_FROM_ROUTER: Dict[str, str] = {
    "logged-in-cdp-tab": "local",
    "local-wayland-uinput": "local",
    "local-x11-user": "local",
    "headless-ci": "local",
    "docker-novnc": "docker",
    "remote-ssh-sudo": "ssh",
}


def _normalize_surface_env(env: str, *, executor: str) -> str:
    """Translate task-router environment presets to surface_executor environments in auto mode."""
    if executor != "auto":
        return env
    norm = str(env or "local").strip().lower()
    from cotutorial.surface_executor import ENVIRONMENTS as SURFACE_ENVIRONMENTS

    if norm in SURFACE_ENVIRONMENTS:
        return norm
    return _SURFACE_ENV_FROM_ROUTER.get(norm, "local")


def _build_auto_route_map(
    tut: Tutorial,
    *,
    env: str,
    tab_url: Optional[str],
    novnc_url: Optional[str],
    routed_plan: Optional[Dict[str, Any]] = None,
) -> tuple[Optional[str], Dict[str, Dict[str, Any]], bool]:
    """Resolve router env and reuse an already-computed route_tutorial plan when matching."""
    from cotutorial.task_router import matches_routing_plan, resolve_router_env, route_tutorial

    resolved_router_env = resolve_router_env(env, tab_url=tab_url, novnc_url=novnc_url)
    plan = (
        routed_plan
        if isinstance(routed_plan, dict) and matches_routing_plan(routed_plan, tut, resolved_router_env)
        else route_tutorial(tut, env=resolved_router_env)
    )
    step_route_map = {
        str(dec.get("step_id") or ""): dec
        for dec in (plan.get("decisions") or [])
        if isinstance(dec, dict) and dec.get("step_id")
    }
    has_twinerd = any(
        str(d.get("executor") or "") == "twinerd" and not d.get("human_gate_required")
        for d in step_route_map.values()
    )
    return resolved_router_env, step_route_map, has_twinerd


def _resolve_max_workers(max_workers: Optional[int]) -> int:
    """Resolve effective per-wave concurrency from argument or COTUTORIAL_MAX_WORKERS."""
    if max_workers is None:
        raw = os.environ.get("COTUTORIAL_MAX_WORKERS", "").strip()
        if not raw:
            return 1
        try:
            parsed = int(raw)
        except ValueError as exc:
            raise ValueError(f"COTUTORIAL_MAX_WORKERS must be an integer >= 1, got {raw!r}") from exc
        if parsed < 1:
            raise ValueError(f"COTUTORIAL_MAX_WORKERS must be >= 1, got {parsed}")
        return parsed
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
        raise ValueError(f"max_workers must be an integer >= 1, got {max_workers!r}")
    return max_workers


def run_tutorial(
    target: str,
    *,
    template_id: Optional[str] = None,
    dry_run: bool = False,
    yes: bool = False,
    grant_receipt: Optional[str] = None,
    resume_run_id: Optional[str] = None,
    mark_human_done: bool = False,
    human_steps: tuple[str, ...] = (),
    receipt_out: Optional[str] = None,
    allow_shell_probes: bool = False,
    executor: str = "standard",
    allowed_commands: tuple[str, ...] = (),
    probe_overrides: tuple[str, ...] = (),
    use_llm: bool = True,
    command_timeout: int = DEFAULT_SHELL_COMMAND_TIMEOUT,
    tab_url: Optional[str] = None,
    tab_index: Optional[int] = None,
    tab_match: Optional[str] = None,
    browser: str = "auto",
    novnc_url: Optional[str] = None,
    transfer_session: bool = True,
    vm: str = "default",
    connector: str = "twinerd",
    cdp_port: int = 0,
    twinerd_session: Optional[Any] = None,
    cdp_runner: Optional[Any] = None,
    kvm_executor: Optional[Any] = None,
    tab_focus_verifier: Optional[Any] = None,
    lockerless_leaser: Optional[Any] = None,
    on_step_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    share_twinerd: bool = False,
    share_scope: str = "",
    share_users: Sequence[str] = (),
    share_access: str = "view",
    share_ttl: int = 3600,
    surface: str = "auto",
    env: str = "local",
    env_target: Optional[str] = None,
    surface_mcp_client: Optional[Any] = None,
    surface_runner: Optional[Any] = None,
    surface_uribus_log: Optional[Path] = None,
    routed_plan: Optional[Dict[str, Any]] = None,
    max_workers: Optional[int] = None,
    markdown_check: bool = False,
) -> tuple[Tutorial, TutorialRun]:
    effective_workers = _resolve_max_workers(max_workers)
    if markdown_check and (yes or not dry_run or resume_run_id or executor != "standard"):
        raise ValueError("A Markdown scenario can only be checked with read probes")
    if resume_run_id:
        refuse_markdown_resume(resume_run_id)
        tut, existing_run = load_run(resume_run_id)
        step_results = dict(existing_run.step_results)
        run_id = existing_run.run_id
    else:
        if markdown_check and is_local_markdown_scenario(target):
            tut = plan_tutorial(target)[0]
        else:
            tut = _resolve_tutorial(target, template_id=template_id, use_llm=use_llm)
        step_results, run_id = {}, f"run_{tut.id}_{secrets.token_hex(4)}"

    waves = tut.validate()
    step_map = {s.id: s for s in tut.steps}
    global_allowed, per_step_allowed = _parse_command_allowlist(allowed_commands)
    probe_override_map = _parse_probe_overrides(probe_overrides)
    unknown_probe_steps = sorted(set(probe_override_map) - set(step_map))
    if unknown_probe_steps:
        raise ValueError(
            "--probe refers to unknown step(s): " + ", ".join(unknown_probe_steps)
        )
    if mark_human_done or human_steps:
        # A multi-stage procedure needs per-gate acknowledgement: --human-done keeps
        # its previous "all pending" meaning, --human-step <id> acknowledges exactly
        # the named boundaries and fails closed on anything that is not a human step.
        wanted = None if mark_human_done else set(human_steps)
        human_ids = {s.id for s in tut.steps if s.actor == "human"}
        if wanted is not None:
            unknown = sorted(wanted - human_ids)
            if unknown:
                raise ValueError(
                    "--human-step refers to unknown or non-human step(s): " + ", ".join(unknown)
                )
        closed: List[str] = []
        for s in tut.steps:
            if s.actor != "human":
                continue
            if wanted is not None and s.id not in wanted:
                continue
            deps_ok = all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in s.depends_on)
            if deps_ok and (step_results.get(s.id) or {}).get("status") not in ("passed", "completed"):
                step_results[s.id] = {"status": "completed", "message": "Marked completed by operator."}
                closed.append(s.id)
        if closed and mark_human_done:
            # --human-done is a bulk acknowledgement: name the boundaries it closes so the
            # operator sees the scope instead of discovering it in the saved run state.
            print(
                "note: --human-done marked human step(s) completed: "
                + ", ".join(closed)
                + " (use --human-step STEP_ID to acknowledge one boundary)",
                file=sys.stderr,
            )

    twinerd_share: Optional[Dict[str, Any]] = None
    twinerd_share_error: str = ""
    twinerd_bound_emitted: bool = False
    share_requested = bool(share_twinerd or os.environ.get("COTUTORIAL_SHARE_TWINERD") == "1")

    resolved_router_env: Optional[str] = None
    step_route_map: Dict[str, Dict[str, Any]] = {}
    auto_twinerd_steps = False
    if executor == "auto":
        resolved_router_env, step_route_map, auto_twinerd_steps = _build_auto_route_map(
            tut, env=env, tab_url=tab_url, novnc_url=novnc_url, routed_plan=routed_plan,
        )
    has_twinerd_steps = executor == "twinerd" or auto_twinerd_steps

    def _build_gui_context() -> Optional[Dict[str, Any]]:
        if not has_twinerd_steps and twinerd_session is None:
            return None
        ctx: Dict[str, Any] = {"enabled": True, "vm": vm}
        if twinerd_session is not None:
            ctx.update({
                "display": twinerd_session.display,
                "url": twinerd_session.bound_url,
                "novnc_url": twinerd_session.novnc_url,
            })
        if twinerd_share is not None:
            if twinerd_share.get("share_twinerd"):
                ctx["share_url"] = str(twinerd_share["share_twinerd"])
            if twinerd_share.get("url_twinerd"):
                ctx["url_twinerd"] = str(twinerd_share["url_twinerd"])
            if twinerd_share.get("share_id"):
                ctx["share_id"] = str(twinerd_share["share_id"])
        if twinerd_share_error:
            ctx["share_error"] = twinerd_share_error
        return ctx

    def _emit_step_event(event_name: str, **payload: Any) -> None:
        nonlocal surface_uribus_log
        if executor == "surface" and surface_uribus_log is not None:
            from cotutorial.uribus_runtime import append_surface_event

            result = payload.get("result")
            finished_run = payload.get("run")
            status = (
                result["status"] if result is not None else
                finished_run.overall_status if finished_run is not None else
                "started"
            )
            try:
                append_surface_event(
                    surface_uribus_log, event=event_name, run_id=run_id,
                    tutorial_id=tut.id, status=status, step_id=payload.get("step_id"),
                    result=result,
                )
            except OSError as exc:
                # A failed log append must not interrupt saving the result of a launch.
                logging.getLogger(__name__).warning("Surface UriBus log unavailable: %s", exc.strerror)
                surface_uribus_log = None
        if on_step_event is None:
            return
        gui_ctx = _build_gui_context()
        if gui_ctx is not None and "gui_context" not in payload:
            payload["gui_context"] = gui_ctx
        on_step_event(
            {
                "event": event_name,
                "run_id": run_id,
                "tutorial": tut,
                "step_results": dict(step_results),
                **payload,
            }
        )

    def _annotate_route(result: Dict[str, Any], route_decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if route_decision is None:
            return result
        if route_decision.get("selected_adapter"):
            result.setdefault("selected_adapter", str(route_decision["selected_adapter"]))
        if route_decision.get("router_backend"):
            result.setdefault("router_backend", str(route_decision["router_backend"]))
        return result

    def _run_twinerd_step(step: TutorialStep, route_decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        nonlocal twinerd_session, twinerd_share, twinerd_share_error, twinerd_bound_emitted
        from cotutorial.twinerd_executor import (
            bind_scoped_tab_session,
            execute_twinerd_step,
            infer_tutorial_tab_url,
        )

        if twinerd_session is None:
            eff_tab_url = tab_url or (infer_tutorial_tab_url(tut.steps) if (tab_index is None and not tab_match) else None)
            if not eff_tab_url and tab_index is None and not tab_match:
                from cotutorial.twinerd_executor import redact_twinerd_action_command

                return _annotate_route(
                    {
                        "status": "awaiting_human",
                        "executor": "twinerd",
                        "message": "Scoped Twinerd execution requires --tab-url URL, --tab N, or --tab-match TEXT (or a scoped navigate URL in the tutorial).",
                        "bang_commands": [redact_twinerd_action_command(c) for c in step.bang_commands],
                    },
                    route_decision,
                )
            try:
                twinerd_session = bind_scoped_tab_session(
                    tab_url=eff_tab_url,
                    tab_index=tab_index,
                    tab_match=tab_match,
                    browser=browser,
                    vm=vm,
                    novnc_url=novnc_url,
                    cdp_port=cdp_port,
                    transfer_session=transfer_session,
                    connector=connector,
                )
            except Exception as exc:
                return _annotate_route(
                    {
                        "status": "failed",
                        "executor": "twinerd",
                        "error": type(exc).__name__,
                        "message": f"Failed to bind scoped Twinerd browser tab: {redact_secrets(str(exc))}",
                    },
                    route_decision,
                )
        if not twinerd_bound_emitted:
            if share_requested and twinerd_share is None:
                try:
                    from cotutorial.tab_share import share_twinerd_session

                    share_res = share_twinerd_session(
                        twinerd_session,
                        title=tut.title or tut.id,
                        scope=share_scope,
                        allowed_users=share_users,
                        access_level=share_access,
                        ttl_s=share_ttl,
                    )
                    if share_res.get("status") == "shared":
                        twinerd_share = share_res
                    else:
                        twinerd_share_error = redact_secrets(str(share_res.get("error") or "share_create_failed"))
                except Exception as exc:
                    twinerd_share_error = redact_secrets(str(exc))
            _emit_step_event("twinerd_session_bound")
            twinerd_bound_emitted = True
        step_exec = execute_twinerd_step(
            step,
            session=twinerd_session,
            global_allowed=global_allowed,
            per_step=per_step_allowed,
            command_timeout=command_timeout,
            cdp_runner=cdp_runner,
            kvm_executor=kvm_executor,
            tab_focus_verifier=tab_focus_verifier,
            lockerless_leaser=lockerless_leaser,
        )
        if twinerd_session is not None and getattr(twinerd_session, "novnc_url", ""):
            step_exec.setdefault("novnc_url", str(twinerd_session.novnc_url))
        if twinerd_share is not None:
            if twinerd_share.get("share_id"):
                step_exec.setdefault("share_id", str(twinerd_share["share_id"]))
            if twinerd_share.get("share_twinerd"):
                step_exec.setdefault("share_twinerd", str(twinerd_share["share_twinerd"]))
            if twinerd_share.get("url_twinerd"):
                step_exec.setdefault("url_twinerd", str(twinerd_share["url_twinerd"]))
        elif twinerd_share_error:
            step_exec.setdefault("share_error", twinerd_share_error)
        return _annotate_route(step_exec, route_decision)

    def _run_read_step(step: TutorialStep, route: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Run a read step's browser checks and its probe; never drop either without saying so."""
        from cotutorial.twinerd_executor import classify_read_step_actions

        if route and route.get("selected_adapter") == "cotutorial_surface":
            return {"status": "unverified", "message": "A surface command is not a read probe."}
        checks, mutating = classify_read_step_actions(step)
        if mutating:
            return {
                "status": "failed",
                "error": "read_step_mutating_action",
                "message": f"Read step {step.id!r} declares mutating browser action(s): {', '.join(mutating)}. "
                "Mark the step `write`, or remove them.",
            }
        override = probe_override_map.get(step.id)
        probe = override or step.probe
        browser_result: Optional[Dict[str, Any]] = None
        use_browser = executor == "twinerd" or (route and route.get("executor") == "twinerd")
        if checks and use_browser and yes and not dry_run:
            if step.requires_grant:
                if not grant_receipt:
                    return {"status": "awaiting_human", "message": "Missing TellMesh grant for browser checks."}
                verify_grant_receipt(grant_receipt, required_effect="exec")
            browser_result = _run_twinerd_step(replace(step, actions=checks, bang_commands=[]), route)
            if browser_result.get("status") != "passed" or not probe:
                return browser_result
        elif checks and (not probe or route is not None):
            return {
                "status": "unverified",
                "message": f"{len(checks)} browser check(s) did not run. Authorize the scoped browser with --yes.",
            }
        if command_timeout != DEFAULT_SHELL_COMMAND_TIMEOUT:
            result = execute_read_probe(
                probe,
                allow_shell=allow_shell_probes,
                command_timeout=command_timeout,
            )
        else:
            result = execute_read_probe(probe, allow_shell=allow_shell_probes)
        if override is not None:
            result = dict(result, probe_source="override")
        if browser_result is not None:
            result = dict(result, actions=browser_result.get("actions"), browser=browser_result.get("message"))
        elif checks:
            result = dict(result, browser_checks_not_run=len(checks))
        return result

    def _run_one_step(step: TutorialStep) -> Dict[str, Any]:
        sid = step.id
        if step.actor == "human":
            if step.human_input and not dry_run:
                return wait_for_human_input(step)
            return {
                "status": "awaiting_human",
                "message": step.description,
                "boundary_code": step.boundary_code,
                "bang_links": step.bang_links,
                "bang_commands": display_commands(step),
            }
        route_decision: Optional[Dict[str, Any]] = None
        effective_executor = executor
        if executor == "auto":
            from cotutorial.task_router import route_tutorial_step

            route_decision = step_route_map.get(sid) or route_tutorial_step(step, env=resolved_router_env)
            routed_exec = str(route_decision.get("executor") or "shell")
            effective_executor = "shell" if routed_exec == "nlp2cmd" else routed_exec
        if route_decision is not None and (route_decision.get("human_gate_required") or effective_executor == "human_gate"):
            return {
                "status": "awaiting_human",
                "executor": "human_gate",
                "selected_adapter": str(route_decision.get("selected_adapter") or "human_gate"),
                "router_backend": str(route_decision.get("router_backend") or ""),
                "human_gate_required": True,
                "needs_human": True,
                "message": str(route_decision.get("reason") or step.description or "Human gate required by task router."),
                "boundary_code": step.boundary_code or "human_gate",
                "bang_links": list(step.bang_links),
                "bang_commands": display_commands(step),
            }
        if step.kind == "read":
            return _annotate_route(_run_read_step(step, route_decision), route_decision)
        if dry_run or not yes:
            links = list(step.bang_links)
            msg = "Mutating step paused (pass --yes to authorize execution)."
            if step.requires_grant and not grant_receipt:
                links.append(build_tellmesh_permission_url(f"proc://cotutorial/step/{tut.id}/{step.id}/v1", effect="exec", reason=step.title))
                msg = "Mutating step requires --yes and TellMesh grant receipt."
            paused: Dict[str, Any] = {
                "status": "awaiting_human",
                "message": msg,
                "bang_links": links,
                "bang_commands": display_commands(step),
            }
            if route_decision is not None:
                paused["routed_executor"] = effective_executor
                if route_decision.get("human_gate_required") or effective_executor == "human_gate":
                    paused["human_gate_required"] = True
            return _annotate_route(paused, route_decision)
        if step.requires_grant:
            if not grant_receipt:
                uri = f"proc://cotutorial/step/{tut.id}/{step.id}/v1"
                return {
                    "status": "awaiting_human",
                    "message": "Missing TellMesh tmrcpt1. grant receipt for mutating step.",
                    "bang_links": [build_tellmesh_permission_url(uri, effect="exec", reason=step.title)],
                }
            verify_grant_receipt(grant_receipt, required_effect="exec")
        if effective_executor == "shell":
            return _annotate_route(
                _execute_step_commands(
                    step,
                    global_allowed=global_allowed,
                    per_step=per_step_allowed,
                    command_timeout=command_timeout,
                ),
                route_decision,
            )
        if effective_executor == "twinerd":
            return _run_twinerd_step(step, route_decision)
        if effective_executor == "surface":
            from cotutorial.surface_executor import execute_surface_step

            return _annotate_route(
                execute_surface_step(
                    step,
                    surface=surface,
                    env=_normalize_surface_env(env, executor=executor),
                    env_target=env_target,
                    global_allowed=global_allowed,
                    per_step=per_step_allowed,
                    command_timeout=command_timeout,
                    mcp_client=surface_mcp_client,
                    runner_fn=surface_runner,
                ),
                route_decision,
            )
        return _annotate_route(_unexecuted_step(step), route_decision)

    if not resume_run_id:
        _emit_step_event("run_start")
    elif executor == "surface" and surface_uribus_log is not None:
        _emit_step_event("run_resume")

    total_waves = len(waves)
    grouped_waves: List[List[tuple[int, Dict[str, Any]]]] = []
    for index, item in enumerate(waves, start=1):
        wave_num = item.get("wave")
        if not grouped_waves or grouped_waves[-1][0][1].get("wave") != wave_num:
            grouped_waves.append([(index, item)])
        else:
            grouped_waves[-1].append((index, item))

    def _emit_step_finish_for(index: int, sid: str, step: Any, step_res: Dict[str, Any]) -> None:
        gui_preview: Optional[Dict[str, Any]] = None
        if (
            on_step_event is not None
            and (executor == "twinerd" or (executor == "auto" and step_res.get("executor") == "twinerd"))
            and twinerd_session is not None
            and cdp_runner is None
            and str(getattr(twinerd_session, "ws_url", "")).startswith(("ws://", "wss://"))
        ):
            from cotutorial.graph_view import capture_live_cdp_preview

            gui_preview = capture_live_cdp_preview(twinerd_session.ws_url, timeout=1.5) or None
        _emit_step_event(
            "step_finish",
            step_id=sid,
            step=step,
            result=step_res,
            index=index,
            total=total_waves,
            **({"gui_preview": gui_preview} if gui_preview else {}),
        )

    can_parallelize_executor = executor in ("standard", "shell")
    for wave_group in grouped_waves:
        runnable: List[tuple[int, str, Any]] = []
        for index, item in wave_group:
            sid = item["id"]
            step = step_map[sid]
            previous = step_results.get(sid) or {}
            if previous.get("status") in ("passed", "completed", "skipped"):
                continue
            # A failed launch reply (or a later action in the same step) does not
            # prove that the process never started. Older runs lack the attempt flag.
            if previous.get("executor") == "surface" and any(
                action.get("backend") == "twinerd_mcp" and action.get("action") == "app_launch"
                and action.get("launch_attempted", True)
                for action in previous.get("actions", [])
            ):
                previous["message"] = "Launch step held on resume. Check the target before starting a new run."
                continue
            if not all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in step.depends_on):
                continue
            runnable.append((index, sid, step))

        if not runnable:
            continue

        parallel_batch = [
            entry for entry in runnable
            if can_parallelize_executor and entry[2].actor == "machine"
        ]
        if effective_workers > 1 and len(parallel_batch) >= 2:
            parallel_ids = {sid for _, sid, _ in parallel_batch}
            for index, sid, step in parallel_batch:
                _emit_step_event("step_start", step_id=sid, step=step, index=index, total=total_waves)
            pool_size = min(effective_workers, len(parallel_batch))
            with ThreadPoolExecutor(max_workers=pool_size) as pool:
                futures = [
                    (index, sid, step, pool.submit(_run_one_step, step))
                    for index, sid, step in parallel_batch
                ]
                computed = [(index, sid, step, fut.result()) for index, sid, step, fut in futures]
            for index, sid, step, step_res in computed:
                step_results[sid] = step_res
                _emit_step_finish_for(index, sid, step, step_res)
            sequential_tail = [entry for entry in runnable if entry[1] not in parallel_ids]
        else:
            sequential_tail = runnable

        for index, sid, step in sequential_tail:
            _emit_step_event("step_start", step_id=sid, step=step, index=index, total=total_waves)
            step_res = _run_one_step(step)
            step_results[sid] = step_res
            _emit_step_finish_for(index, sid, step, step_res)

    # Automatic continuation after an independent human acknowledgement
    # must never replay a failed action (including a refused control request).
    surface_failed = any(
        item.get("executor") == "surface" and item.get("status") == "failed"
        for item in step_results.values()
    )
    if (mark_human_done or human_steps) and not surface_failed:
        # Acknowledgements are normally applied before execution, but a gate can only be
        # acknowledged once the machine steps that feed it have settled. Re-acknowledge after
        # the wave pass and, when that unblocked anything, continue on the saved run state so a
        # single invocation with --human-done/--human-step can reach completion. Recursion is
        # bounded by the number of human boundaries because every pass acknowledges at least one.
        wanted = None if mark_human_done else set(human_steps)
        acked = False
        acked_ids: List[str] = []
        for s in tut.steps:
            if s.actor != "human":
                continue
            if wanted is not None and s.id not in wanted:
                continue
            deps_ok = all((step_results.get(d) or {}).get("status") in ("passed", "completed", "skipped") for d in s.depends_on)
            if deps_ok and (step_results.get(s.id) or {}).get("status") not in ("passed", "completed"):
                step_results[s.id] = {"status": "completed", "message": "Marked completed by operator."}
                acked = True
                acked_ids.append(s.id)
        if acked_ids and mark_human_done:
            print(
                "note: --human-done marked human step(s) completed: "
                + ", ".join(acked_ids)
                + " (use --human-step STEP_ID to acknowledge one boundary)",
                file=sys.stderr,
            )
        if acked:
            save_run(
                TutorialRun(
                    run_id=run_id, tutorial_id=tut.id, plan_hash=tut.plan_hash,
                    overall_status=reduce_run_state(tut.to_dict(), step_results)["overall_status"],
                    step_results=step_results, waves=waves, oqllm_analysis=None,
                ),
                tut,
            )
            return run_tutorial(
                target,
                template_id=template_id,
                dry_run=dry_run,
                yes=yes,
                grant_receipt=grant_receipt,
                resume_run_id=run_id,
                mark_human_done=mark_human_done,
                human_steps=human_steps,
                receipt_out=receipt_out,
                allow_shell_probes=allow_shell_probes,
                executor=executor,
                allowed_commands=allowed_commands,
                probe_overrides=probe_overrides,
                use_llm=use_llm,
                command_timeout=command_timeout,
                tab_url=tab_url,
                tab_index=tab_index,
                tab_match=tab_match,
                browser=browser,
                novnc_url=novnc_url,
                transfer_session=transfer_session,
                vm=vm,
                connector=connector,
                cdp_port=cdp_port,
                twinerd_session=twinerd_session,
                cdp_runner=cdp_runner,
                kvm_executor=kvm_executor,
                tab_focus_verifier=tab_focus_verifier,
                lockerless_leaser=lockerless_leaser,
                on_step_event=on_step_event,
                share_twinerd=share_twinerd,
                share_scope=share_scope,
                share_users=share_users,
                share_access=share_access,
                share_ttl=share_ttl,
                surface=surface,
                env=env,
                env_target=env_target,
                surface_mcp_client=surface_mcp_client,
                surface_runner=surface_runner,
                surface_uribus_log=surface_uribus_log,
                routed_plan=routed_plan,
                max_workers=effective_workers,
            )

    reduced = reduce_run_state(tut.to_dict(), step_results)
    overall_status = reduced["overall_status"]
    if executor == "auto" and overall_status == "ready" and not reduced["failed_steps"]:
        ready_ids = reduced.get("ready_machine") or []
        if ready_ids and all(
            (step_results.get(sid) or {}).get("status") == "awaiting_human"
            and (step_results.get(sid) or {}).get("human_gate_required")
            for sid in ready_ids
        ):
            overall_status = "awaiting_human"
    if overall_status == "ready" and not reduced["failed_steps"] and any(
        (step_results.get(sid) or {}).get("executed") is False for sid in reduced.get("ready_machine") or []
    ):
        overall_status = "awaiting_human"
    analysis = None
    if reduced["failed_steps"]:
        # A failed machine step is retryable on resume. This run still failed
        # its gate, so a dispatcher must not mistake it for a ready plan.
        overall_status = "blocked"
        first = reduced["failed_steps"][0]
        observation = step_results.get(first) or {}
        if use_llm and observation.get("probe") != "gitev_oqllm":
            analysis = analyze_blocker(tut, first, observation)
    run = TutorialRun(
        run_id=run_id, tutorial_id=tut.id, plan_hash=tut.plan_hash, overall_status=overall_status,
        step_results=step_results, waves=waves, oqllm_analysis=analysis,
    )
    save_run(run, tut, markdown_check=markdown_check)
    if receipt_out:
        from cotutorial.run_receipt import build_run_receipt, write_run_receipt

        receipt = build_run_receipt(tut, run)
        write_run_receipt(receipt_out, receipt)
        if receipt["actor"]["identity"] is None:
            print(
                "warning: receipt written without an actor identity; run 'cotutorial login' "
                "for PersonAuth or set COTUTORIAL_RECEIPT_ACTOR",
                file=sys.stderr,
            )
    _emit_step_event("run_finish", run=run)
    return tut, run


OBSERVED_EXCERPT_CHARS = 1200


def _observed_output_lines(tut: Tutorial, run: TutorialRun) -> List[str]:
    """What each step actually observed, so a plan is read in the report instead of trusted.

    The checklist prints a byte count for a shell probe ("exited 0 (859 B stdout)") and leaves the
    stdout in the saved run state. An operator asked to approve a plan cannot approve what the
    report never shows. Bounded, and redacted only as far as the run's redaction reaches: known
    token prefixes, bearer tokens and PEM blocks. A probe that prints any other secret would be
    shown, so the header says so instead of promising a clean output. The run state keeps at most
    2000 characters of a probe's stdout, and this shows at most OBSERVED_EXCERPT_CHARS of that.
    """
    lines: List[str] = []
    for step in tut.steps:
        result = run.step_results.get(step.id) or {}
        if not isinstance(result, dict):
            continue
        kept: List[tuple[str, str]] = []
        stdout = result.get("stdout")
        if isinstance(stdout, str) and stdout.strip():
            kept.append((step.id, stdout))
        for index, command in enumerate(result.get("commands") or [], start=1):
            out = command.get("stdout") if isinstance(command, dict) else None
            if isinstance(out, str) and out.strip():
                label = f"{step.id}, command {index}: {str(command.get('command') or '')[:80]}"
                kept.append((label, out))
        for label, observed in kept:
            shown = min(len(observed.strip()), OBSERVED_EXCERPT_CHARS)
            note = f"{len(observed.strip())} chars kept by the run, {shown} shown"
            lines.append(f"  {label} ({note}):")
            lines.extend("      " + row for row in redact_secrets(observed.strip())[:OBSERVED_EXCERPT_CHARS].splitlines())
    if lines:
        lines.insert(0, "Observed output (known token patterns redacted; a step must not print other secrets):")
    return lines


def format_run_report(tut: Tutorial, run: TutorialRun) -> str:
    from cotutorial.twinerd_executor import sanitize_tutorial_dict_for_display

    text = render_terminal_view(sanitize_tutorial_dict_for_display(tut.to_dict()), run.step_results)
    lines = [text, *_observed_output_lines(tut, run),
             f"Run ID: {run.run_id} | Plan SHA-256: {run.plan_hash}"]
    planned = [sid for sid, result in run.step_results.items() if isinstance(result, dict) and result.get("executed") is False]
    if planned:
        lines.append(
            f"Not executed: {', '.join(planned)}. "
            f"Run them with: cotutorial run --resume {run.run_id} --yes --executor shell --cmd 'STEP_ID=COMMAND'"
        )
    elif run.overall_status == "awaiting_human":
        lines.append(f"Resume after human step: !cotutorial run --resume {run.run_id} --human-done")
    if run.oqllm_analysis:
        lines.append(f"OQLLM Blocker Analysis ({run.oqllm_analysis.get('source')}): {run.oqllm_analysis.get('root_cause')}")
    return "\n".join(lines)


from cotutorial.contracts import CONTRACT_VERSION, COTUTORIAL_OPERATIONS, build_api_registry, build_mcp_tools

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MCP_TOOLS = build_mcp_tools(include_lockerless=False)
_MCP_OP_META = {str(op["mcp"]): op for op in COTUTORIAL_OPERATIONS if op.get("mcp")}


def handle_jsonrpc(req: Dict[str, Any]) -> Dict[str, Any] | None:
    req_id, method, params = req.get("id"), req.get("method"), req.get("params") or {}
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        cver = str(params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSIONS[0])
        proto = cver if cver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": proto, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "cotutorial", "version": CONTRACT_VERSION}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        name, args = str(params.get("name") or ""), params.get("arguments") or {}
        try:
            if name == "cotutorial_templates":
                payload: Any = {"templates": [{"id": t["id"], "title": t["title"]} for t in load_builtin_templates()]}
            elif name == "cotutorial_ask":
                tpl, score = select_best_template(str(args.get("query") or ""))
                payload = {"template_id": tpl["id"], "title": tpl["title"], "score": score}
            elif name == "cotutorial_generate":
                payload = generate_tutorial(str(args.get("problem") or ""), template_id=args.get("template_id"), lang=str(args.get("lang") or "pl")).to_dict()
            elif name in ("cotutorial_plan", "cotutorial_plan_get"):
                tut, waves = plan_tutorial(str(args.get("target") or args.get("id") or ""))
                payload = {"tutorial": tut.to_dict(), "waves": waves}
            elif name == "cotutorial_verify":
                tut, run = verify_tutorial(str(args.get("target") or ""))
                payload = {"tutorial": tut.to_dict(), "run": run.to_dict()}
            elif name == "cotutorial_analyze":
                tut = generate_tutorial(str(args.get("target") or ""), use_llm=False)
                payload = analyze_blocker(tut, str(args.get("step_id") or ""), args.get("observation") or {})
            elif name == "cotutorial_twinerd_status":
                from cotutorial.twinerd_bridge import discover_twinerd_targets
                payload = discover_twinerd_targets()
            elif name == "cotutorial_surfaces":
                from cotutorial.surface_executor import discover_surfaces
                payload = discover_surfaces(
                    env=str(args.get("env") or "all"),
                    target=str(args.get("target") or "default"),
                )
            elif name == "cotutorial_surface_run":
                env_target_raw = str(args.get("env_target") or "").strip()
                receipt_raw = str(args.get("receipt_out") or "").strip()
                tut, run = run_tutorial(
                    str(args.get("target") or ""),
                    executor="surface",
                    surface=str(args.get("surface") or "auto"),
                    env=str(args.get("env") or "local"),
                    env_target=env_target_raw or None,
                    yes=bool(args.get("yes", False)),
                    receipt_out=receipt_raw or None,
                )
                payload = {"tutorial": tut.to_dict(), "run": run.to_dict()}
            elif name == "cotutorial_twinerd_guide":
                from cotutorial.twinerd_bridge import run_twinerd_guide
                tut, _ = plan_tutorial(str(args.get("target") or ""))
                payload = run_twinerd_guide(tut, target_id=str(args.get("vm") or "default"))
            elif name == "cotutorial_twinerd_demo":
                from cotutorial.twinerd_bridge import run_twinerd_demo
                tut, _ = plan_tutorial(str(args.get("target") or ""))
                payload = run_twinerd_demo(tut, target_id=str(args.get("vm") or "default"), connector=str(args.get("connector") or "twinerd"), dry_run=bool(args.get("dry_run", True)))
            elif name == "cotutorial_twinerd_clone_plan":
                from cotutorial.secret_relay import build_browser_clone_plan
                payload = build_browser_clone_plan(browser=str(args.get("browser") or "auto"), vm_name=str(args.get("vm") or "cotutorial-vm"))
            elif name == "cotutorial_twinerd_share_plan":
                from cotutorial.secret_relay import build_service_share_plan
                payload = build_service_share_plan(
                    service=str(args.get("service") or "oqllm"),
                    target_agent=str(args.get("target") or "codex"),
                    secret_name=str(args.get("secret_name") or "openrouter"),
                    origin=str(args.get("origin") or "https://openrouter.ai"),
                )
            elif name == "cotutorial_twinerd_secret_relay_plan":
                from cotutorial.secret_relay import create_ephemeral_secret_relay
                payload = create_ephemeral_secret_relay(
                    "",
                    kind=str(args.get("kind") or "otp"),
                    origin=str(args.get("origin") or "https://github.com"),
                    ttl=int(args.get("ttl") or 20),
                    target_vm=str(args.get("vm") or "default"),
                    dry_run=True,
                )
            elif name == "cotutorial_federated_catalog":
                payload = build_api_registry(federated=True)
            elif name == "cotutorial_lockerless_metadata":
                payload = list_lockerless_metadata()
            elif name == "cotutorial_decide":
                from cotutorial.decision import decide_action_uri
                payload = decide_action_uri(
                    str(args.get("query") or ""),
                    autonomy_mode=str(args.get("autonomy_mode") or "confirm"),
                    use_remote=bool(args.get("use_remote", False)),
                )
            elif name == "cotutorial_record":
                from cotutorial.recorder import record_browser_session
                payload = record_browser_session(
                    vm=str(args.get("vm") or "default"),
                    cdp_port=int(args.get("cdp_port") or 9222),
                    from_trace=args.get("from_trace"),
                    events=args.get("events"),
                    duration_seconds=float(args.get("duration_seconds") or 15.0),
                    tutorial_id=str(args.get("tutorial_id") or ""),
                    title=str(args.get("title") or ""),
                )
            elif name == "cotutorial_watch":
                from cotutorial.watcher import run_watch_tick
                tls_raw = str(args.get("tls_targets") or "").strip()
                http_raw = str(args.get("http_targets") or "").strip()
                payload = run_watch_tick(
                    tls_targets=[x.strip() for x in tls_raw.split(",") if x.strip()] if tls_raw else [],
                    http_targets=[x.strip() for x in http_raw.split(",") if x.strip()] if http_raw else [],
                    check_lockerless=bool(args.get("check_lockerless", False)),
                    check_twinerd=bool(args.get("check_twinerd", False)),
                    warn_days=int(args.get("warn_days") or 30),
                )
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
            op_meta = _MCP_OP_META.get(name) or {}
            res_obj: Dict[str, Any] = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}
            if op_meta:
                res_obj["_meta"] = {"uri": op_meta.get("uri"), "urn": op_meta.get("urn"), "operation_id": op_meta.get("id")}
            return {"jsonrpc": "2.0", "id": req_id, "result": res_obj}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]}}
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio() -> int:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
