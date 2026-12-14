"""Read-only discovery and export bridges connecting cotutorial to dockuri, taskand, paxlet, and subactor."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from cotutorial.models import Tutorial


def _is_cotutorial_repo(cand: Path) -> bool:
    return (cand / "dockuri.json").is_file() and str(_load_json_dict(cand / "dockuri.json").get("app") or "").strip() == "cotutorial"


def resolve_cotutorial_root(workspace_root: Optional[Path] = None) -> Path:
    """Resolve the cotutorial repository root from an explicit path, env, cwd, source tree, or ~/github."""
    if isinstance(workspace_root, Path) and (workspace_root / "dockuri.json").is_file():
        return workspace_root.resolve()
    env_root = os.environ.get("COTUTORIAL_REPO_ROOT", "").strip()
    if env_root:
        cand = Path(env_root).expanduser()
        if (cand / "dockuri.json").is_file():
            return cand.resolve()
    cwd = Path.cwd()
    for cand in (cwd, *cwd.parents):
        if _is_cotutorial_repo(cand):
            return cand.resolve()
    pkg_root = Path(__file__).resolve().parents[2]
    if (pkg_root / "dockuri.json").is_file():
        return pkg_root.resolve()
    home_repo = Path.home() / "github" / "cotutorial" / "cotutorial"
    if _is_cotutorial_repo(home_repo):
        return home_repo.resolve()
    return workspace_root.resolve() if isinstance(workspace_root, Path) else pkg_root


def _default_github_root(repo_root: Path) -> Path:
    if repo_root.parent.name == "cotutorial" and repo_root.parent.parent.exists():
        return repo_root.parent.parent
    home_gh = Path.home() / "github"
    return home_gh if home_gh.is_dir() else repo_root.parent


def _load_json_dict(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def list_dockuri_procedures(
    *,
    query: str = "",
    workspace_root: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Index declared `dockuri.json` (`wellmanifest.dockuri/v1`) and `uriprocess.json` routes."""
    root = resolve_cotutorial_root(workspace_root)
    doc = _load_json_dict(root / "dockuri.json")
    procs = list(doc.get("processes") or [])
    needle = query.strip().lower()
    out: List[Dict[str, Any]] = []
    for item in procs:
        if not isinstance(item, dict):
            continue
        uri = str(item.get("uri") or "").strip()
        desc = str(item.get("description") or item.get("desc") or "").strip()
        kind = str(item.get("kind") or "query").strip()
        effects = [str(e) for e in (item.get("effects") or []) if str(e).strip()]
        if needle and needle not in uri.lower() and needle not in desc.lower():
            continue
        out.append({"app": str(doc.get("app") or "cotutorial"), "uri": uri, "kind": kind, "effects": effects, "desc": desc})
    return out


def discover_ecosystem_status(workspace_root: Optional[Path] = None) -> Dict[str, Any]:
    """Report live readiness of Lockerless, TellMesh/Twinerd, PersonAuth, OQLLM, dockuri, taskand, paxlet and subactor."""
    repo_root = resolve_cotutorial_root(workspace_root)
    gh_root = _default_github_root(repo_root)
    dockuri_doc = _load_json_dict(repo_root / "dockuri.json")
    uriproc_doc = _load_json_dict(repo_root / "uriprocess.json")

    dockuri_dir = gh_root / "dockuri"
    taskand_dir = gh_root / "paxlet-com" / "taskand"
    paxlet_dir = gh_root / "paxlet-com"
    subactor_dir = gh_root / "subactor"
    subactor_runs_dir = repo_root / ".subactor" / "recovery" / "cotutorial" / "runs"
    subactor_leases_dir = repo_root / ".subactor" / "leases"
    validator_bin = subactor_dir / "validator-agent" / "bin" / "run-local-direct-pr.sh"

    try:
        from cotutorial.auth import load_credentials, list_lockerless_metadata
        creds = load_credentials() or {}
        lockerless = list_lockerless_metadata()
    except Exception as exc:  # noqa: BLE001 - discovery must never break status
        creds = {}
        lockerless = {"available": False, "reason": type(exc).__name__, "entries": []}
    try:
        from cotutorial.oqllm_bridge import resolve_oqllm_base, resolve_oqllm_token
        oqllm_base = resolve_oqllm_base()
        oqllm_token = bool(resolve_oqllm_token())
    except Exception:  # noqa: BLE001
        oqllm_base = "https://api.oqllm.com"
        oqllm_token = False
    try:
        from cotutorial.twinerd_bridge import discover_twinerd_targets

        twinerd = discover_twinerd_targets()
    except Exception:  # noqa: BLE001
        twinerd = {"available": False, "targets": [], "kvm_connector_available": False}

    return {
        "schema": "cotutorial.ecosystem-status/v1",
        "cotutorial_root": str(repo_root),
        "github_root": str(gh_root),
        "personauth": {
            "logged_in": bool(creds.get("access_token")),
            "email": creds.get("email"),
        },
        "lockerless": {
            "available": bool(lockerless.get("available")),
            "entry_count": len(lockerless.get("entries") or []),
            "source": lockerless.get("source"),
        },
        "oqllm": {
            "base": oqllm_base,
            "token_configured": oqllm_token,
        },
        "tellmesh": {
            "twinerd_available": bool(twinerd.get("available")),
            "target_count": len(twinerd.get("targets") or []),
            "kvm_connector": bool(twinerd.get("kvm_connector_available")),
            "connect_url": "https://tellmesh.com/login/connect.html?portal=user-oqllm-com&scope=update&ttl=7d&group=twinerd",
        },
        "dockuri": {
            "manifest_present": (repo_root / "dockuri.json").is_file(),
            "uriprocess_present": (repo_root / "uriprocess.json").is_file(),
            "schema": dockuri_doc.get("schema"),
            "procedure_count": len(dockuri_doc.get("processes") or []),
            "public_uri_count": len(uriproc_doc.get("public_uris") or []),
            "workspace_present": dockuri_dir.is_dir(),
            "urirun_bin": shutil.which("urirun") or "",
        },
        "taskand": {
            "workspace_present": taskand_dir.is_dir(),
            "dag_export_schema": "cotutorial.taskand-dag/v1",
            "taskand_bin": shutil.which("taskand") or "",
        },
        "paxlet": {
            "workspace_present": paxlet_dir.is_dir(),
            "registry_entrypoint": "cotutorial.models:get_registry_spec",
            "heyasa_dir_present": (paxlet_dir / "heyasa").is_dir(),
        },
        "subactor": {
            "workspace_present": subactor_dir.is_dir(),
            "recovery_runs_dir": str(subactor_runs_dir),
            "recovery_run_count": len(list(subactor_runs_dir.glob("*.json"))) if subactor_runs_dir.is_dir() else 0,
            "lease_count": len(list(subactor_leases_dir.glob("*.json"))) if subactor_leases_dir.is_dir() else 0,
            "validator_script": str(validator_bin) if validator_bin.is_file() else "",
        },
    }


def tutorial_to_taskand_dag(
    tutorial: Tutorial,
    *,
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Export a validated Tutorial DAG into a taskand v2.2 Blueprint payload."""
    repo_root = resolve_cotutorial_root(workspace_root)
    waves = tutorial.validate()
    wave_by_id = {str(w.get("id") or ""): int(w.get("wave") or 0) for w in waves}
    nodes: List[Dict[str, Any]] = []
    for idx, step in enumerate(tutorial.steps):
        proc_uri = ""
        if step.actions and isinstance(step.actions[0], dict):
            proc_uri = str(step.actions[0].get("uri") or "")
        if not proc_uri:
            proc_uri = f"proc://cotutorial/step/{tutorial.id}/{step.id}/v1"
        nodes.append({
            "id": step.id,
            "order": idx + 1,
            "wave": wave_by_id.get(step.id, idx),
            "title": step.title,
            "actor": step.actor,
            "kind": step.kind,
            "depends_on": list(step.depends_on),
            "proc_uri": proc_uri,
            "requires_human_gate": step.actor == "human",
            "boundary_code": step.boundary_code,
            "commands": list(step.bang_commands),
            "bang_links": list(step.bang_links),
        })
    return {
        "schema": "cotutorial.taskand-dag/v1",
        "taskand_standard": "v2.2",
        "tutorial_id": tutorial.id,
        "title": tutorial.title,
        "plan_hash": f"sha256:{tutorial.plan_hash}",
        "dockuri_app": "cotutorial",
        "subactor_recovery_dir": str(repo_root / ".subactor" / "recovery" / "cotutorial" / "runs"),
        "node_count": len(nodes),
        "nodes": nodes,
    }
