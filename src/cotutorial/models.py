"""Data models, Heyasa POA/registry catalog, and version probe helpers for cotutorial."""

from __future__ import annotations

import importlib.metadata
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cotutorial import NativeArtifactError, abi_version, sha256_canonical, validate_dag, verify_native_artifacts

_URI_RE = re.compile(r"^[a-z][a-z0-9+.-]*://\S+$")
_URN_RE = re.compile(r"^urn:[a-z0-9][a-z0-9-]{0,31}:\S+$")
_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_FORBIDDEN_RUNTIME_REF_SECRET_KEYS = frozenset({
    "password",
    "passwd",
    "secret",
    "client_secret",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
    "api_key",
    "credentials",
    "authorization",
    "cookie",
})


def _check_no_secrets_in_runtime_ref(node: Any, step_id: str) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and key.lower() in _FORBIDDEN_RUNTIME_REF_SECRET_KEYS:
                raise ValueError(f"Step {step_id}: forbidden secret field in runtimeRef: {key}")
            _check_no_secrets_in_runtime_ref(value, step_id)
    elif isinstance(node, (list, tuple)):
        for item in node:
            _check_no_secrets_in_runtime_ref(item, step_id)


def _resolve_step_alias(item: Dict[str, Any], canonical: str, alias: str, step_id: str) -> Any:
    has_canon = canonical in item and item[canonical] is not None
    has_alias = alias in item and item[alias] is not None
    if has_canon and has_alias:
        c_val = item[canonical]
        a_val = item[alias]
        c_norm = c_val.strip() if isinstance(c_val, str) else c_val
        a_norm = a_val.strip() if isinstance(a_val, str) else a_val
        if c_norm != a_norm:
            raise ValueError(f"Step {step_id}: conflicting values for '{canonical}' and alias '{alias}'")
        return c_val
    return item[canonical] if has_canon else (item[alias] if has_alias else None)


def _validate_step_uri(value: Any, step_id: str) -> str:
    if not isinstance(value, str) or not _URI_RE.fullmatch(value.strip()):
        raise ValueError(f"Step {step_id}: uri must be a valid URI with scheme")
    return value.strip()


def _validate_step_urn(value: Any, field_name: str, step_id: str) -> str:
    if not isinstance(value, str) or not _URN_RE.fullmatch(value.strip()):
        raise ValueError(f"Step {step_id}: {field_name} must be a valid URN")
    return value.strip()


def _validate_runtime_ref(value: Any, step_id: str) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if not (_URN_RE.fullmatch(stripped) or _SHA256_RE.fullmatch(stripped)):
            raise ValueError(f"Step {step_id}: runtimeRef must be a valid URN or sha256 digest")
        return stripped
    if isinstance(value, dict):
        _check_no_secrets_in_runtime_ref(value, step_id)
        if value.get("execution_allowed") is True:
            raise ValueError(f"Step {step_id}: runtimeRef must not grant execution_allowed=true")
        if value.get("mode") == "exec":
            raise ValueError(f"Step {step_id}: runtimeRef mode 'exec' is forbidden (metadata-only)")
        ref_val = value.get("ref") if "ref" in value else value.get("id")
        ver_val = value.get("version")
        if not isinstance(ref_val, str) or not ref_val.strip():
            raise ValueError(f"Step {step_id}: runtimeRef requires non-empty 'ref' or 'id'")
        if not isinstance(ver_val, str) or not ver_val.strip():
            raise ValueError(f"Step {step_id}: runtimeRef requires non-empty 'version'")
        copied = dict(value)
        json.dumps(copied, allow_nan=False)
        return copied
    raise ValueError(f"Step {step_id}: runtimeRef must be a URN/sha256 string or mapping")


def _extract_step_contract_metadata(
    item: Dict[str, Any],
    step_id: str,
    *,
    required: bool = False,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[Any]]:
    raw_uri = _resolve_step_alias(item, "uri", "process_uri", step_id)
    if raw_uri is not None:
        uri: Optional[str] = _validate_step_uri(raw_uri, step_id)
    elif required:
        raise ValueError(f"Step {step_id}: uri is required when require_urn_metadata=True")
    else:
        uri = None

    raw_in = _resolve_step_alias(item, "inputs_urn", "input_urn", step_id)
    if raw_in is not None:
        inputs_urn: Optional[str] = _validate_step_urn(raw_in, "inputs_urn", step_id)
    elif required:
        raise ValueError(f"Step {step_id}: inputs_urn is required when require_urn_metadata=True")
    else:
        inputs_urn = None

    raw_logic = item.get("logic_urn")
    if raw_logic is not None:
        logic_urn: Optional[str] = _validate_step_urn(raw_logic, "logic_urn", step_id)
    elif required:
        raise ValueError(f"Step {step_id}: logic_urn is required when require_urn_metadata=True")
    else:
        logic_urn = None

    raw_out = _resolve_step_alias(item, "outputs_urn", "output_urn", step_id)
    if raw_out is not None:
        outputs_urn: Optional[str] = _validate_step_urn(raw_out, "outputs_urn", step_id)
    elif required:
        raise ValueError(f"Step {step_id}: outputs_urn is required when require_urn_metadata=True")
    else:
        outputs_urn = None

    raw_rt = _resolve_step_alias(item, "runtimeRef", "runtime_ref", step_id)
    if raw_rt is not None:
        runtime_ref: Optional[Any] = _validate_runtime_ref(raw_rt, step_id)
    elif required:
        raise ValueError(f"Step {step_id}: runtimeRef is required when require_urn_metadata=True")
    else:
        runtime_ref = None

    return uri, inputs_urn, logic_urn, outputs_urn, runtime_ref


@dataclass
class TutorialStep:
    id: str
    title: str
    actor: str  # "machine" | "human"
    kind: str  # "read" | "write" | "manual"
    description: str
    depends_on: List[str] = field(default_factory=list)
    probe: Optional[Dict[str, Any]] = None
    bang_links: List[str] = field(default_factory=list)
    bang_commands: List[str] = field(default_factory=list)
    boundary_code: Optional[str] = None
    requires_grant: bool = False
    status: str = "pending"
    human_input: Dict[str, Any] = field(default_factory=dict)
    actions: List[Dict[str, Any]] = field(default_factory=list)
    triggers: List[Dict[str, Any]] = field(default_factory=list)
    sensors: List[Dict[str, Any]] = field(default_factory=list)
    uri: Optional[str] = None
    inputs_urn: Optional[str] = None
    logic_urn: Optional[str] = None
    outputs_urn: Optional[str] = None
    runtime_ref: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        for field_name in ("uri", "inputs_urn", "logic_urn", "outputs_urn"):
            if payload.get(field_name) is None:
                payload.pop(field_name, None)
        rt = payload.pop("runtime_ref", None)
        if rt is not None:
            payload["runtimeRef"] = rt
        return payload


def _registry_command_actions(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Lift a registry `steps[*].command` onto the executable `actions[*].cmd` slot.

    `cotutorial registry save --cmd C` publishes `{"command": C}` per step, while the shell
    executor reads `actions[*].cmd`. Mapping one to the other keeps a saved registry tutorial
    runnable without the registry payload having to change shape.
    """
    raw = item.get("command")
    raw_expect = item.get("expect_exit")
    try:
        expect_exit = int(raw_expect) if raw_expect is not None else None
    except (TypeError, ValueError):
        expect_exit = None
    # `--expect-exit 2` lets a step declare a pause (`run` returns 2 for awaiting_human) instead
    # of being reported as a failure it never was.
    extra = {"expect": {"exit": expect_exit}} if expect_exit is not None else {}
    if isinstance(raw, str):
        text = raw.strip()
        return [{"cmd": text, **extra}] if text else []
    if isinstance(raw, list):
        return [{"cmd": str(entry).strip(), **extra} for entry in raw if str(entry).strip()]
    return []


def _registry_kind(item: Dict[str, Any]) -> str:
    """A step that declares a command or actions must run, not be read as a probe.

    Defaulting such a step to `read` sent it to the probe engine, where a missing probe
    reports "No automated probe configured" and the step looked passed without running.
    Assuming `write` keeps it on the executor path, behind `--yes`.
    """
    if str(item.get("actor") or "machine") == "human":
        return "manual"
    has_actions = isinstance(item.get("actions"), list) and len(item["actions"]) > 0
    return "write" if (has_actions or _registry_command_actions(item)) else "read"


@dataclass
class Tutorial:
    id: str
    title: str
    summary: str
    steps: List[TutorialStep]
    schema: str = "cotutorial.tutorial/v1"
    generator: str = "builtin-template"
    tags: List[str] = field(default_factory=list)
    plan_hash: str = ""
    # Source evidence is descriptive. It must not change the operational plan hash.
    source_provenance: dict[str, Any] | None = None

    def compute_plan_hash(self) -> str:
        payload = {
            "schema": self.schema,
            "id": self.id,
            "title": self.title,
            "steps": [
                {
                    "id": s.id,
                    "actor": s.actor,
                    "kind": s.kind,
                    "depends_on": s.depends_on,
                    "probe": s.probe,
                    "requires_grant": s.requires_grant,
                    **({"human_input": s.human_input} if s.human_input else {}),
                    **({"actions": s.actions} if s.actions else {}),
                    **({"uri": s.uri} if s.uri is not None else {}),
                    **({"inputs_urn": s.inputs_urn} if s.inputs_urn is not None else {}),
                    **({"logic_urn": s.logic_urn} if s.logic_urn is not None else {}),
                    **({"outputs_urn": s.outputs_urn} if s.outputs_urn is not None else {}),
                    **({"runtimeRef": s.runtime_ref} if s.runtime_ref is not None else {}),
                }
                for s in self.steps
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.plan_hash = sha256_canonical(canonical)
        return self.plan_hash

    def validate(self) -> List[Dict[str, Any]]:
        waves = validate_dag([s.to_dict() for s in self.steps])
        if not self.plan_hash:
            self.compute_plan_hash()
        return waves

    def to_dict(self) -> Dict[str, Any]:
        if not self.plan_hash:
            self.compute_plan_hash()
        return {
            "schema": self.schema,
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "generator": self.generator,
            "tags": list(self.tags),
            "plan_hash": self.plan_hash,
            **({"source_provenance": dict(self.source_provenance)} if self.source_provenance else {}),
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], *, require_urn_metadata: bool = False) -> "Tutorial":
        raw_steps = data.get("steps") or []
        steps: List[TutorialStep] = []
        for item in raw_steps:
            step_id = str(item["id"])
            uri, inputs_urn, logic_urn, outputs_urn, runtime_ref = _extract_step_contract_metadata(
                item,
                step_id,
                required=require_urn_metadata,
            )
            steps.append(
                TutorialStep(
                    id=step_id,
                    title=str(item.get("title") or step_id),
                    actor=str(item.get("actor") or "machine"),
                    kind=str(item.get("kind") or _registry_kind(item)),
                    description=str(item.get("description") or ""),
                    depends_on=[str(d) for d in (item.get("depends_on") or [])],
                    probe=item.get("probe"),
                    bang_links=[str(x) for x in (item.get("bang_links") or [])],
                    bang_commands=[str(x) for x in (item.get("bang_commands") or [])],
                    boundary_code=item.get("boundary_code"),
                    requires_grant=bool(item.get("requires_grant", False)),
                    status=str(item.get("status") or "pending"),
                    human_input=dict(item.get("human_input") or {}) if isinstance(item.get("human_input"), dict) else {},
                    actions=[dict(a) for a in (item.get("actions") or []) if isinstance(a, dict)]
                    + _registry_command_actions(item),
                    triggers=[dict(t) for t in (item.get("triggers") or []) if isinstance(t, dict)],
                    sensors=[dict(sr) for sr in (item.get("sensors") or []) if isinstance(sr, dict)],
                    uri=uri,
                    inputs_urn=inputs_urn,
                    logic_urn=logic_urn,
                    outputs_urn=outputs_urn,
                    runtime_ref=runtime_ref,
                )
            )
        tut = cls(
            id=str(data.get("id") or "custom-tutorial"),
            title=str(data.get("title") or "Custom Operational Tutorial"),
            summary=str(data.get("summary") or ""),
            steps=steps,
            schema=str(data.get("schema") or "cotutorial.tutorial/v1"),
            generator=str(data.get("generator") or "oqllm"),
            tags=[str(t) for t in (data.get("tags") or [])],
            plan_hash=str(data.get("plan_hash") or ""),
            source_provenance=dict(data["source_provenance"]) if isinstance(data.get("source_provenance"), dict) else None,
        )
        tut.validate()
        return tut


@dataclass
class TutorialRun:
    run_id: str
    tutorial_id: str
    plan_hash: str
    overall_status: str
    step_results: Dict[str, Dict[str, Any]]
    waves: List[Dict[str, Any]]
    schema: str = "cotutorial.run/v1"
    oqllm_analysis: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TwinerdTarget:
    target_id: str
    source: str  # "twinerd-mcp" | "tellmesh-mesh" | "loopback-novnc" | "targets-registry"
    display: str = ":101"
    novnc_url: str = ""
    novnc_relay_url: str = ""
    resolution: str = "1024x768"
    operation_uri: str = "proc://device/twinerd-vm/twinerd/*"
    kasm_available: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class KvmDemoAction:
    step_id: str
    description: str
    kvm_uri: str
    mcp_tool: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    human_only: bool = False
    rationale: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def get_api_registry() -> Dict[str, Any]:
    from cotutorial.contracts import build_api_registry

    return build_api_registry(federated=False)


def get_poa_operations() -> List[Dict[str, Any]]:
    return [
        {
            "uri": "proc://cotutorial/tutorial/generate/v1",
            "system": "cotutorial",
            "kind": "command",
            "desc": "Generate a hybrid human+AI operational tutorial via oqllm and validate DAG via Rust .so",
            "triggers": ["generuj tutorial", "utworz tutorial", "generate tutorial", "cotutorial", "zainstaluj aplikacje github"],
            "effects": ["llm:read", "fs:write"],
            "urn": "urn:heyasa:cotutorial:tutorial:generate",
            "aliases": ["cotutorial://tutorial/generate"],
            "parameters": {"problem": "string", "template": "string?", "lang": "string?"},
            "canonical": True,
        },
        {
            "uri": "proc://cotutorial/tutorial/plan/v1",
            "system": "cotutorial",
            "kind": "query",
            "desc": "Plan hybrid machine+human execution waves for an operational tutorial",
            "triggers": ["plan tutorial", "zaplanuj kroki", "cotutorial plan"],
            "effects": ["fs:read"],
            "urn": "urn:heyasa:cotutorial:tutorial:plan",
            "aliases": ["cotutorial://tutorial/plan"],
            "parameters": {"target": "string"},
            "canonical": True,
        },
        {
            "uri": "proc://cotutorial/tutorial/verify/v1",
            "system": "cotutorial",
            "kind": "query",
            "desc": "Verify read-only machine steps and report exact ! human boundaries",
            "triggers": ["weryfikuj tutorial", "verify tutorial", "sprawdz kroki", "cotutorial verify"],
            "effects": ["net:read", "fs:read"],
            "urn": "urn:heyasa:cotutorial:tutorial:verify",
            "aliases": ["cotutorial://tutorial/verify"],
            "parameters": {"target": "string"},
            "canonical": True,
        },
        {
            "uri": "proc://cotutorial/tutorial/analyze/v1",
            "system": "cotutorial",
            "kind": "query",
            "desc": "Analyze a failed step or permission blocker through oqllm.com",
            "triggers": ["analizuj blad", "analyze blocker", "dlaczego nie dziala"],
            "effects": ["llm:read"],
            "urn": "urn:heyasa:cotutorial:tutorial:analyze",
            "aliases": ["cotutorial://tutorial/analyze"],
            "parameters": {"target": "string", "step": "string?"},
            "canonical": True,
        },
        {
            "uri": "proc://cotutorial/twinerd/guide/v1",
            "system": "cotutorial",
            "kind": "command",
            "desc": "Display tutorial step guide in Twinerd VM noVNC embedded browser with OSD toasts",
            "triggers": ["twinerd guide", "pokaz w novnc", "przegladarka twinerd", "novnc tutorial"],
            "effects": ["ui:notify", "browser:open"],
            "urn": "urn:heyasa:cotutorial:twinerd:guide",
            "aliases": ["cotutorial://twinerd/guide", "twinerd://cotutorial/guide"],
            "parameters": {"target": "string", "vm": "string?"},
            "canonical": True,
        },
        {
            "uri": "proc://cotutorial/twinerd/demo/v1",
            "system": "cotutorial",
            "kind": "command",
            "desc": "Observe Twinerd VM, plan KVM actions via OQLLM Vision/POA, and run bounded AI KVM demo",
            "triggers": ["twinerd demo", "pokaz przez kvm", "ai kvm demo", "steruj novnc"],
            "effects": ["vision:read", "kvm:control"],
            "urn": "urn:heyasa:cotutorial:twinerd:demo",
            "aliases": ["cotutorial://twinerd/demo", "kvm://cotutorial/demo"],
            "parameters": {"target": "string", "connector": "string?", "yes": "boolean?"},
            "canonical": True,
        },
    ]


def get_gbnf_grammar() -> str:
    from cotutorial.contracts import build_gbnf_grammar

    return build_gbnf_grammar(federated=True)


def get_registry_spec() -> Dict[str, Any]:
    """Entry point for `heyasa.registry_kinds`."""
    return {
        "kind": "cotutorial_operation",
        "schema": "heyasa.registry-seed/v1",
        "system": "cotutorial",
        "api_registry": get_api_registry(),
        "poa_operations": get_poa_operations(),
    }


def probe_version() -> Dict[str, Any]:
    pkg_dir = Path(__file__).resolve().parent
    installed_version = "not-installed"
    install_mode = "unknown"
    try:
        dist = importlib.metadata.distribution("cotutorial")
        installed_version = dist.version
        direct_url = dist.read_text("direct_url.json") or ""
        install_mode = "editable" if '"editable": true' in direct_url else "wheel"
    except importlib.metadata.PackageNotFoundError:
        pass

    source_version = installed_version if installed_version != "not-installed" else "0.9.0"
    git_head = "unknown"
    repo_root = pkg_dir.parent.parent
    if (repo_root / "VERSION").is_file():
        source_version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    if (repo_root / ".git").exists():
        res = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False)
        if res.returncode == 0:
            git_head = res.stdout.strip()

    wheel_parity = "no-local-dist-wheel"
    for whl_dir in (repo_root / ".subactor" / "recovery" / "dist", repo_root / "dist"):
        if whl_dir.is_dir():
            wheels = sorted(whl_dir.glob("cotutorial-*.whl"))
            if wheels:
                wheel_parity = wheels[-1].name
                break

    try:
        native = verify_native_artifacts()
        native["kernel_abi"] = abi_version()
    except NativeArtifactError as exc:
        native = {"mode": "error", "error": str(exc)}

    return {
        "package": "cotutorial",
        "source_version": source_version,
        "git_head": git_head,
        "installed_version": installed_version,
        "install_mode": install_mode,
        "wheel_artifact": wheel_parity,
        "native": native,
    }


def format_version_output() -> str:
    info = probe_version()
    nat = info["native"]
    nat_desc = (
        f"sorust:{nat.get('mode')} abi=v{nat.get('kernel_abi')} rust={str(nat.get('rust_sha256', ''))[:12]}"
        if nat.get("mode") != "error"
        else f"native-error:{nat.get('error')}"
    )
    return (
        f"cotutorial {info['installed_version'] if info['installed_version'] != 'not-installed' else info['source_version']} "
        f"(source={info['source_version']}@{info['git_head']}, "
        f"installed={info['installed_version']}[{info['install_mode']}], "
        f"dist={info['wheel_artifact']}, {nat_desc})"
    )
