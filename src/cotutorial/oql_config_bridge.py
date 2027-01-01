"""Bidirectional NL <-> OQL config/scenario exchange and UriBus enrichment."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cotutorial import redact_secrets
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.oql_bridge import (
    OQL_GRAMMAR_VERSION,
    _extract_runnable_blocks,
    infer_scenario_id,
    oql_to_tutorial,
    parse_oql_blocks,
)
from cotutorial.oqllm_bridge import _chat_completion_json, resolve_oqllm_base, resolve_oqllm_token
from cotutorial.uribus_runtime import emit_tutorial_uribus_jsonl
from cotutorial.urirun_gate import evaluate_urirun_acceptance, mirror_records_to_urtlog

OQL_DIALECT = "oql"
CONFIG_AUTHORITY = "oql-store"

_SET_LINE_RE = re.compile(r"^(\s*)SET\s+(['\"])([^'\"]+)\2\s+(['\"])([^'\"]*)\4(.*)$", re.IGNORECASE)
_ALIAS_LINE_RE = re.compile(r"^\s*ALIAS\s+['\"]([^'\"]+)['\"]\s+USING\s+['\"]([^'\"]+)['\"]\s+TARGET\s+['\"]([^'\"]+)['\"]", re.IGNORECASE)
_ACCESS_LINE_RE = re.compile(r"^\s*(ALLOW|DISALLOW|DENY)\s+(\S+)\s+(\S+)\s+(.+)$", re.IGNORECASE)
_EXPLICIT_SET_RE = re.compile(r"\b(?:set|ustaw)\s+([a-z0-9._-]+)\s+(?:=|na|to)?\s*(['\"]?)([a-z0-9._/-]+)\2", re.IGNORECASE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_CMD_URI_MAP: Dict[str, str] = {
    "CALIBRATE_PRESSURE": "proc://c2004/pressure/calibrate",
    "PRESSURE": "proc://c2004/pressure/regulate",
    "PUMP": "proc://c2004/pump/control",
    "SET": "proc://c2004/device/set",
    "SAMPLE": "proc://c2004/sensor/sample",
}
_SENSOR_CMDS = frozenset({"CALIBRATE_PRESSURE", "PRESSURE", "SAMPLE", "VAL", "GET"})
_TRIGGER_CMDS = frozenset({"IF_DELTA_IN", "IF_DELTA", "RANGE", "MIN", "MAX"})


@dataclass(frozen=True)
class OqlSettingSpec:
    """Typed OQL configuration catalog entry (`wellmanifest/oql` OQL-005)."""

    key: str
    domain: str
    value_type: str
    unit: str
    apply_mode: str
    safety_ceiling: bool
    min_value: float
    max_value: float
    description_pl: str
    description_en: str
    nl_pattern: re.Pattern[str]
    owner_layer: str = "layers/hardware/stacknet-runtime.oql"


SETTING_CATALOG: Tuple[OqlSettingSpec, ...] = (
    OqlSettingSpec(
        "runtime.stacknet.pump.max_power_pct", "pump", "number", "%", "next_operation", True, 0.0, 100.0,
        "Maksymalna dopuszczalna moc pompy DRI0050", "Maximum allowed DRI0050 pump power",
        re.compile(r"(?:max\w*\s*moc\w*\s*pomp\w*|moc\w*\s*pomp\w*|pump\s*max\w*\s*power)[^0-9]{0,24}(\d+(?:[.,]\d+)?)", re.IGNORECASE),
    ),
    OqlSettingSpec(
        "runtime.stacknet.pump.pwm_frequency_hz", "pump", "integer", "Hz", "before_pump_start", False, 100.0, 20000.0,
        "Częstotliwość PWM sterownika pompy DRI0050", "DRI0050 pump PWM frequency",
        re.compile(r"(?:pwm|częstotliwo\w*\s*pwm)[^0-9]{0,20}(\d+)", re.IGNORECASE),
    ),
    OqlSettingSpec(
        "runtime.stacknet.motor.max_speed", "motor", "integer", "steps/s", "next_operation", True, 50.0, 50000.0,
        "Limit prędkości silnika sztucznego płuca Tic T249", "Tic T249 artificial lung motor speed limit",
        re.compile(r"(?:prędko\w*\s*silnik\w*|motor\s*max\w*\s*speed)[^0-9]{0,24}(\d+)", re.IGNORECASE),
    ),
    OqlSettingSpec(
        "runtime.stacknet.motor.max_steps", "motor", "integer", "steps", "next_operation", True, 1.0, 50000.0,
        "Limit liczby kroków silnika Tic T249", "Tic T249 motor step limit",
        re.compile(r"(?:krok\w*\s*silnik\w*|motor\s*max\w*\s*steps)[^0-9]{0,24}(\d+)", re.IGNORECASE),
    ),
    OqlSettingSpec(
        "runtime.stacknet.motor.current_limit_ma", "motor", "integer", "mA", "driver_nvm", True, 100.0, 3000.0,
        "Limit prądu cewki silnika Tic T249", "Tic T249 motor coil current limit",
        re.compile(r"(?:prąd\w*\s*silnik\w*|current\s*limit)[^0-9]{0,24}(\d+)", re.IGNORECASE),
    ),
    OqlSettingSpec(
        "runtime.stacknet.sensor.max_age_ms", "sensor", "integer", "ms", "next_poll", True, 100.0, 10000.0,
        "Maksymalny dopuszczalny wiek próbki sensora ADC", "Maximum allowed ADC sensor sample age",
        re.compile(r"(?:wiek\w*\s*(?:próbk\w*|sensor\w*)|max_age_ms)[^0-9]{0,24}(\d+)", re.IGNORECASE),
    ),
)
_CATALOG_BY_KEY: Dict[str, OqlSettingSpec] = {spec.key: spec for spec in SETTING_CATALOG}


def _slug(text: str, fallback: str = "item") -> str:
    return _SLUG_RE.sub("-", (text or "").lower()).strip("-")[:48].rstrip("-") or fallback


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _enrich_step(step: TutorialStep, block: Optional[Dict[str, Any]], sid: str) -> TutorialStep:
    if step.actions:
        return step
    probe_type = str((step.probe or {}).get("type") or "")
    if probe_type == "oql_scenario_store":
        url = str((step.probe or {}).get("url") or "")
        return TutorialStep(**{**step.to_dict(), "actions": [{"uri": f"sensor://c2004/oql-store/{sid}", "payload": {"url": url}}], "sensors": step.sensors or [{"uri": f"sensor://c2004/oql-store/{sid}", "description": "OQL scenario store readiness"}]})
    if probe_type == "twinerd_vm_probe":
        return TutorialStep(**{**step.to_dict(), "actions": [{"uri": "vm://twinerd/default/probe", "payload": {"vm": "default"}}], "sensors": step.sensors or [{"uri": "sensor://twinerd/default/health", "description": "Twinerd KVM readiness"}]})
    if step.id == "step-final-safety-review":
        return TutorialStep(**{**step.to_dict(), "actions": [{"uri": f"sensor://c2004/scenario/{sid}/safe-end", "payload": {"step_id": step.id}}], "sensors": step.sensors or [{"uri": "sensor://c2004/pump/state", "description": "Post-scenario pump safe state"}]})

    step_slug = _slug(step.id)
    if step.actor == "human":
        return TutorialStep(**{**step.to_dict(), "actions": [{"uri": f"human://c2004/operator/prompt/{step_slug}", "payload": {"step_id": step.id}}]})

    cmds = (block or {}).get("cmds") or []
    cmd_names = [str(c.get("cmd") or "").upper() for c in cmds]
    sensors = list(step.sensors)
    triggers = list(step.triggers)
    for c in cmds:
        op = str(c.get("cmd") or "").upper()
        toks = c.get("tokens") or []
        args = c.get("args") or {}
        if op in _SENSOR_CMDS:
            ch = _slug(str(args.get("sensor") or (toks[0] if toks else "pi1")), "pi1")
            s_uri = f"sensor://c2004/pressure/{ch}"
            if all(s.get("uri") != s_uri for s in sensors):
                sensors.append({"uri": s_uri, "description": f"OQL sensor channel {ch}"})
        if op in _TRIGGER_CMDS:
            triggers.append({"uri": f"trigger://c2004/oql/{sid}/{step_slug}", "on_uri_pattern": f"proc://c2004/*/{sid}/*", "condition": str(c.get("raw") or op)})

    if step.kind == "write":
        action_uri = next((_CMD_URI_MAP[c] for c in cmd_names if c in _CMD_URI_MAP), f"proc://c2004/scenario/{sid}/{step_slug}")
        return TutorialStep(**{**step.to_dict(), "requires_grant": True, "actions": [{"uri": action_uri, "payload": {"step_id": step.id, "commands": cmd_names}}], "sensors": sensors, "triggers": triggers})
    return TutorialStep(**{**step.to_dict(), "actions": [{"uri": f"sensor://c2004/oql/{sid}/{step_slug}", "payload": {"step_id": step.id, "commands": cmd_names}}], "sensors": sensors, "triggers": triggers})


def enrich_oql_tutorial_uribus(tut: Tutorial, source: str, *, scenario_id: Optional[str] = None) -> Tutorial:
    """Attach canonical URI actions, sensors, and triggers so `urirun_gate` accepts and UriBus traces all 5 modes."""
    parsed = parse_oql_blocks(source)
    sid = _slug(scenario_id or infer_scenario_id(None, None, parsed.get("meta")), "oql-scenario")
    runnable = iter(_extract_runnable_blocks(parsed))
    enriched_steps: List[TutorialStep] = []
    for step in tut.steps:
        # A TASK with a PROBE still consumes one source block. Only the
        # bridge-generated preflight and final review have no counterpart.
        block = None
        if step.id not in {"step-0-oql-store-probe", "step-0b-twinerd-vm", "step-final-safety-review"}:
            source_block = next(runnable, None)
            if step.probe is None or step.kind == "write":
                block = source_block
        enriched = _enrich_step(step, block, sid)
        if enriched.kind == "read" and enriched.probe is None:
            enriched = replace(enriched, probe={"type": "needs_probe"})
        enriched_steps.append(enriched)
    out = replace(tut, steps=enriched_steps, tags=list(tut.tags), plan_hash="")
    out.validate()
    return out


def parse_oql_config_layer(source: str, source_path: str = "") -> Dict[str, Any]:
    """Parse an OQL config/layer file extracting `SET`, `ALIAS`, and `ALLOW`/`DENY` rules."""
    parsed = parse_oql_blocks(source, filename=source_path or "<config-layer>")
    settings: List[Dict[str, Any]] = []
    aliases: List[Dict[str, Any]] = []
    access_rules: List[Dict[str, Any]] = []
    for lineno, raw_line in enumerate(source.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if m_set := _SET_LINE_RE.match(raw_line):
            key, val = m_set.group(3), m_set.group(5)
            spec = _CATALOG_BY_KEY.get(key)
            settings.append({
                "line": lineno,
                "key": key,
                "value": val,
                "catalog_status": "supported_writable" if spec else "unverified_key",
                "unit": spec.unit if spec else None,
                "domain": spec.domain if spec else key.split(".")[1] if "." in key else "general",
            })
        elif m_alias := _ALIAS_LINE_RE.match(stripped):
            aliases.append({"line": lineno, "alias": m_alias.group(1), "using": m_alias.group(2), "target": m_alias.group(3)})
        elif m_acc := _ACCESS_LINE_RE.match(stripped):
            access_rules.append({"line": lineno, "effect": m_acc.group(1).upper(), "subject": m_acc.group(2), "action": m_acc.group(3), "target": m_acc.group(4).strip()})
    return {
        "schema": "cotutorial.oql-config-layer/v1",
        "dialect": OQL_DIALECT,
        "grammar_version": parsed["version"],
        "source_path": source_path,
        "source_sha256": _sha256_text(source),
        "meta": parsed["meta"],
        "settings": settings,
        "aliases": aliases,
        "access_rules": access_rules,
    }


def oql_config_to_human(source: str, *, source_path: str = "", lang: str = "pl") -> Dict[str, Any]:
    """Render an OQL config layer in human-readable PL/EN documentation without hiding raw keys."""
    layer = parse_oql_config_layer(source, source_path=source_path)
    is_pl = lang.lower().startswith("pl")
    lines = [f"# {layer['meta'].get('scenario') or Path(source_path).name or 'OQL Config Layer'}", ""]
    for s in layer["settings"]:
        spec = _CATALOG_BY_KEY.get(s["key"])
        desc = (spec.description_pl if is_pl else spec.description_en) if spec else ("Nieznany klucz konfiguracji (wymaga weryfikacji runtime)" if is_pl else "Unverified config key")
        unit_txt = f" {spec.unit}" if spec and spec.unit else ""
        lines.append(f"- `{s['key']}` = `{s['value']}{unit_txt}` ({desc}, status=`{s['catalog_status']}`)")
    if not layer["settings"] and layer["aliases"]:
        for a in layer["aliases"]:
            lines.append(f"- ALIAS `{a['alias']}` USING `{a['using']}` TARGET `{a['target']}`")
    md = "\n".join(lines) + "\n"
    return {**layer, "language": "pl" if is_pl else "en", "summary": md.splitlines()[0], "markdown": redact_secrets(md)}


def _extract_deterministic_changes(nl_request: str) -> List[Dict[str, str]]:
    found: Dict[str, str] = {}
    for spec in SETTING_CATALOG:
        if m := spec.nl_pattern.search(nl_request):
            found[spec.key] = m.group(1).replace(",", ".")
    for m_exp in _EXPLICIT_SET_RE.finditer(nl_request):
        found[m_exp.group(1)] = m_exp.group(3)
    return [{"key": k, "value": v} for k, v in found.items()]


def _oqllm_config_fallback(nl_request: str, layer: Dict[str, Any], *, base_url: Optional[str], api_key: Optional[str]) -> List[Dict[str, str]]:
    if not (api_key or resolve_oqllm_token() or base_url):
        return []
    known = [{"key": s["key"], "value": s["value"]} for s in layer["settings"][:40]]
    sys_prompt = "Translate the user request into OQL CONFIG SET changes. Return strict JSON: {\"changes\": [{\"key\": \"...\", \"value\": \"...\"}]}."
    user_prompt = f"Existing keys: {json.dumps(known, ensure_ascii=False)}\nRequest: {redact_secrets(nl_request[:2000])}"
    try:
        res = _chat_completion_json(sys_prompt, user_prompt, base_url=base_url, api_key=api_key, timeout=20.0)
        return [{"key": str(c["key"]).strip(), "value": str(c["value"]).strip()} for c in (res.get("changes") or []) if isinstance(c, dict) and c.get("key")]
    except Exception:
        return []


def _apply_set_changes(base_source: str, changes: List[Dict[str, str]]) -> Tuple[str, List[Dict[str, Any]], bool, List[str]]:
    lines = base_source.splitlines()
    applied: List[Dict[str, Any]] = []
    requires_elevation = False
    warnings: List[str] = []
    for ch in changes:
        key, new_val = ch["key"], ch["value"]
        spec = _CATALOG_BY_KEY.get(key)
        old_val: Optional[str] = None
        for idx, line in enumerate(lines):
            if (m := _SET_LINE_RE.match(line)) and m.group(3) == key:
                old_val = m.group(5)
                lines[idx] = f"{m.group(1)}SET {m.group(2)}{key}{m.group(2)} {m.group(4)}{new_val}{m.group(4)}{m.group(6)}"
                break
        if old_val is None:
            if not any(l.strip().upper().startswith("CONFIG:") for l in lines):
                lines.append("CONFIG:")
            lines.append(f"  SET '{key}' '{new_val}'")
        if spec is None:
            warnings.append(f"OQL-005: '{key}' is not in verified catalog (SET alone proves no runtime support).")
        elif spec.safety_ceiling:
            try:
                num_new = float(new_val)
                num_old = float(old_val) if old_val is not None else spec.max_value
                if num_new > num_old or num_new > spec.max_value:
                    requires_elevation = True
                    warnings.append(f"OQL-OVR-007: raising '{key}' from {num_old} to {num_new} requires system role.")
                if num_new < spec.min_value:
                    warnings.append(f"Value {num_new} for '{key}' is below minimum {spec.min_value} {spec.unit}.")
            except ValueError:
                warnings.append(f"Non-numeric value '{new_val}' for numeric setting '{key}'.")
        applied.append({
            "key": key,
            "old_value": old_val,
            "new_value": new_val,
            "catalog_status": "supported_writable" if spec else "unverified_key",
            "unit": spec.unit if spec else None,
        })
    trailing = "\n" if base_source.endswith("\n") or not lines else "\n"
    return "\n".join(lines) + trailing, applied, requires_elevation, warnings


def _build_config_approval_tutorial(layer_path: str, sid: str, base_sha: str, proposed_sha: str, req_elev: bool, lang: str) -> Tutorial:
    is_pl = lang.lower().startswith("pl")
    steps = [
        TutorialStep(id="step-1-inspect-layer", title="Odczytaj bazową warstwę OQL" if is_pl else "Inspect base OQL layer", actor="machine", kind="read", description=f"{layer_path} (sha256={base_sha[:12]})", actions=[{"uri": f"sensor://c2004/oql-store/{sid}", "payload": {"base_sha256": base_sha}}]),
        TutorialStep(id="step-2-validate-oql", title="Zwaliduj proponowany patch OQL v6" if is_pl else "Validate proposed OQL v6 patch", actor="machine", kind="read", depends_on=["step-1-inspect-layer"], description=f"proposed_sha256={proposed_sha[:12]}", actions=[{"uri": f"sensor://c2004/oql-validate/{sid}", "payload": {"proposed_sha256": proposed_sha}}]),
        TutorialStep(id="step-3-human-approve-diff", title="Zatwierdź diff konfiguracji (operator/system)" if is_pl else "Approve configuration diff", actor="human", kind="manual", depends_on=["step-2-validate-oql"], boundary_code="config_patch_approval", description="Wymagana akceptacja człowieka przed zapisem w oql-store." if is_pl else "Human approval required before writing to oql-store.", actions=[{"uri": f"human://c2004/config/approve/{sid}", "payload": {"requires_system_elevation": req_elev}}]),
        TutorialStep(id="step-4-apply-oql-store", title="Zapisz zatwierdzoną warstwę w oql-store" if is_pl else "Persist approved layer in oql-store", actor="machine", kind="write", requires_grant=True, depends_on=["step-3-human-approve-diff"], description=f"Docelowe API: {CONFIG_AUTHORITY}", actions=[{"uri": f"proc://c2004/oql-store/put/{sid}", "payload": {"expected_sha256": base_sha, "target_sha256": proposed_sha}}]),
    ]
    tut = Tutorial(id=f"oql-config-patch-{sid}", title=f"OQL Config Patch: {layer_path}", summary=f"Human-gated patch for {layer_path}", steps=steps, generator="oql_config_bridge", tags=["oql", "config-nl", "uribus"])
    tut.validate()
    return tut


def nl_config_to_oql_patch(
    nl_request: str,
    base_source: str,
    *,
    layer_path: str = "layers/hardware/stacknet-runtime.oql",
    lang: str = "pl",
    use_oqllm: bool = False,
    oqllm_base: Optional[str] = None,
    oqllm_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Compile a natural-language config request into a validated, human-gated OQL patch (`state=proposed_validated`)."""
    clean_req = redact_secrets(nl_request.strip())
    layer = parse_oql_config_layer(base_source, source_path=layer_path)
    compiler = "deterministic"
    changes = _extract_deterministic_changes(clean_req)
    if not changes and use_oqllm:
        changes = _oqllm_config_fallback(clean_req, layer, base_url=oqllm_base, api_key=oqllm_api_key)
        if changes:
            compiler = "oqllm"
    if not changes:
        raise ValueError("Nie rozpoznano żadnych zmian parametrów SET w żądaniu NL.")

    proposed_oql, applied, req_elev, warnings = _apply_set_changes(base_source, changes)
    parsed_proposed = parse_oql_blocks(proposed_oql, filename=layer_path)
    base_sha = layer["source_sha256"]
    proposed_sha = _sha256_text(proposed_oql)
    diff = "".join(difflib.unified_diff(base_source.splitlines(keepends=True), proposed_oql.splitlines(keepends=True), fromfile=f"a/{layer_path}", tofile=f"b/{layer_path}"))
    sid = _slug(Path(layer_path).stem, "config-layer")
    tut = _build_config_approval_tutorial(layer_path, sid, base_sha, proposed_sha, req_elev, lang)
    gate = evaluate_urirun_acceptance(tut)
    return {
        "schema": "cotutorial.oql-config-patch/v1",
        "dialect": OQL_DIALECT,
        "grammar_version": int(parsed_proposed["version"]),
        "compiler": compiler,
        "authority": CONFIG_AUTHORITY,
        "state": "proposed_validated",
        "layer_path": layer_path,
        "base_sha256": base_sha,
        "proposed_sha256": proposed_sha,
        "changes": applied,
        "requires_system_elevation": req_elev,
        "safety_warnings": warnings,
        "diff": redact_secrets(diff),
        "proposed_oql": redact_secrets(proposed_oql),
        "tutorial": tut.to_dict(),
        "urirun_gate": gate,
    }


def _compile_deterministic_scenario(nl_request: str, scenario_id: str, lang: str) -> Optional[str]:
    low = nl_request.lower()
    sensor = (m.group(1).upper() if (m := re.search(r"\b(pi\d+|ai\d+)\b", nl_request, re.IGNORECASE)) else "PI1")
    target_match = re.search(r"(?:ciśnien\w*|pressure)[^0-9-]{0,20}(-?\d+(?:[.,]\d+)?)\s*(mbar|bar|pa|kpa)?", nl_request, re.IGNORECASE)
    tol_match = re.search(r"(?:tolerancj\w*|tolerance)[^0-9]{0,12}(\d+(?:[.,]\d+)?)\s*(mbar|bar|pa|kpa)?", nl_request, re.IGNORECASE)
    delta_match = re.search(r"(?:spadek|delta|ubyt\w*|drop)[^0-9]{0,24}(\d+(?:[.,]\d+)?)\s*(mbar|bar|pa|kpa)?\s*(?:w|in|przez)\s*(\d+(?:[.,]\d+)?)\s*s", nl_request, re.IGNORECASE)
    has_cal = bool(re.search(r"\bkalibr|calibrat", low))
    has_prompt = bool(re.search(r"\boperator|ocen\w*|prompt|wizualn", low))
    if not (has_cal or target_match or delta_match or has_prompt):
        return None

    title = redact_secrets(nl_request.strip())[:72]
    lines = [f"VERSION: {OQL_GRAMMAR_VERSION}", f"SCENARIO: {title}", ""]
    if has_cal:
        lines += ["TASK:", "  NAME 'Kalibracja charakterystyki ciśnienia'", f"  CALIBRATE_PRESSURE '{sensor}'", ""]
    if target_match:
        tgt = target_match.group(1).replace(",", ".")
        unit = (target_match.group(2) or "mbar").lower()
        tol = tol_match.group(1).replace(",", ".") if tol_match else "0.5"
        lines += ["TASK:", "  NAME 'Regulacja ciśnienia zadanego'", f"  PRESSURE '{sensor}' '{tgt} {unit}' '{tol} {unit}'", "  TIMER '2 s'", ""]
    if delta_match:
        thr = delta_match.group(1).replace(",", ".")
        unit = (delta_match.group(2) or "mbar").lower()
        win = delta_match.group(3).replace(",", ".")
        lines += ["TEST_STEP:", "  NAME 'Kontrola szczelności (IF_DELTA_IN)'", f"  IF_DELTA_IN '{sensor}' '<' '{thr} {unit}' '{win}'", f"  VAL '{sensor}'", "  PASS 'Szczelność w normie'", "  FAIL 'Przekroczony spadek ciśnienia'", ""]
    if has_prompt:
        lines += ["TEST_STEP:", "  NAME 'Ocena operatora'", "  PROMPT 'Potwierdź wynik wizualnej kontroli maski.'", ""]
    lines += ["TASK:", "  NAME 'Bezpieczne wyłączenie pompy'", "  SET 'pump' 'off'", ""]
    return "\n".join(lines)


def _oqllm_scenario_fallback(
    nl_request: str, *, base_url: Optional[str], api_key: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Return (oql, None) or (None, failure) so the caller can name the failing stage."""
    if not (api_key or resolve_oqllm_token() or base_url):
        return None, "not_configured"
    sys_prompt = "Generate a valid OQL VERSION: 6 hardware test scenario ending with SET 'pump' 'off'. Return strict JSON: {\"oql\": \"...\"}."
    try:
        res = _chat_completion_json(sys_prompt, f"Request: {redact_secrets(nl_request[:4000])}", base_url=base_url, api_key=api_key, timeout=25.0)
        oql = str(res.get("oql") or "").strip()
        if not oql:
            return None, "empty_response"
        return (oql + "\n"), None
    except Exception as exc:
        detail = redact_secrets(str(exc) or type(exc).__name__).strip()
        return None, (detail[:200] or type(exc).__name__)


def nl_to_oql_scenario(
    nl_request: str,
    *,
    scenario_id: str = "custom-oql-scenario",
    lang: str = "pl",
    use_oqllm: bool = False,
    oqllm_base: Optional[str] = None,
    oqllm_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Compile a natural-language test procedure into OQL v6 + enriched Co-Tutorial + `urirun_gate`."""
    clean_req = redact_secrets(nl_request.strip())
    compiler = "deterministic"
    oql_text = _compile_deterministic_scenario(clean_req, scenario_id, lang)
    oqllm_failure: Optional[str] = None
    if not oql_text and use_oqllm:
        oql_text, oqllm_failure = _oqllm_scenario_fallback(clean_req, base_url=oqllm_base, api_key=oqllm_api_key)
        if oql_text:
            compiler = "oqllm"
    if not oql_text:
        if not use_oqllm:
            raise ValueError(
                "Nie udało się wygenerować bloków OQL v6: reguły deterministyczne nie dopasowały opisu; "
                "fallback OQLLM nie został użyty (włącz go flagą --use-oqllm)."
            )
        if oqllm_failure == "not_configured":
            raise ValueError(
                "Nie udało się wygenerować bloków OQL v6: reguły deterministyczne nie dopasowały opisu; "
                "fallback OQLLM niedostępny: brak skonfigurowanego klucza "
                "(OQLLM_API_KEY lub ~/.config/oqllm/credentials.json)."
            )
        raise ValueError(
            "Nie udało się wygenerować bloków OQL v6: reguły deterministyczne nie dopasowały opisu; "
            f"fallback OQLLM nie powiódł się: {oqllm_failure or 'brak odpowiedzi'}."
        )

    parsed = parse_oql_blocks(oql_text, filename=f"{scenario_id}.oql")
    base_tut = oql_to_tutorial(oql_text, scenario_id=scenario_id, lang=lang, include_twinerd_probe=False)
    tut = enrich_oql_tutorial_uribus(base_tut, oql_text, scenario_id=scenario_id)
    gate = evaluate_urirun_acceptance(tut)
    return {
        "schema": "cotutorial.nl-to-oql/v1",
        "dialect": OQL_DIALECT,
        "grammar_version": int(parsed["version"]),
        "compiler": compiler,
        "state": "proposed_validated",
        "scenario_id": _slug(scenario_id, "custom-oql-scenario"),
        "oql": oql_text,
        "oql_sha256": _sha256_text(oql_text),
        "parsed": parsed,
        "tutorial": tut.to_dict(),
        "urirun_gate": gate,
    }


def handle_from_oql_uribus(tut: Tutorial, source: str, *, scenario_id: Optional[str], uribus_out: str = "", urtlog_state: str = "") -> Tuple[Tutorial, Dict[str, Any]]:
    """Enrich `from-oql` tutorial and optionally emit 5-mode UriBus JSONL + UrtLogStore mirror."""
    enriched = enrich_oql_tutorial_uribus(tut, source, scenario_id=scenario_id)
    gate = evaluate_urirun_acceptance(enriched)
    meta: Dict[str, Any] = {"urirun_gate": gate}
    if uribus_out:
        out_path = Path(uribus_out)
        emit_res = emit_tutorial_uribus_jsonl(enriched, out_path, mode="plan")
        meta["uribus"] = emit_res
        if urtlog_state:
            rows = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            meta["urtlog_mirror"] = mirror_records_to_urtlog(rows, state_dir=Path(urtlog_state))
    return enriched, meta


def handle_to_oql(args: Any) -> int:
    """CLI handler for `cotutorial to-oql`."""
    res = nl_to_oql_scenario(args.nl_request, scenario_id=args.scenario_id, lang=args.lang, use_oqllm=bool(args.use_oqllm))
    if args.output:
        Path(args.output).write_text(res["oql"], encoding="utf-8")
    if args.uribus_out:
        tut = Tutorial.from_dict(res["tutorial"])
        res["uribus"] = emit_tutorial_uribus_jsonl(tut, Path(args.uribus_out), mode="plan")
    text = json.dumps(res, indent=2, ensure_ascii=False) if args.json else res["oql"]
    sys.stdout.write(text.rstrip("\n") + "\n")
    return 0


def handle_config_nl(args: Any) -> int:
    """CLI handler for `cotutorial config-nl`."""
    src_path = Path(args.layer_file)
    if not src_path.is_file():
        raise FileNotFoundError(f"Config layer file not found: {src_path}")
    src_text = src_path.read_text(encoding="utf-8")
    res = nl_config_to_oql_patch(args.request, src_text, layer_path=str(src_path), lang=args.lang, use_oqllm=bool(args.use_oqllm)) if args.request else oql_config_to_human(src_text, source_path=str(src_path), lang=args.lang)
    if args.uribus_out and "tutorial" in res:
        res["uribus"] = emit_tutorial_uribus_jsonl(Tutorial.from_dict(res["tutorial"]), Path(args.uribus_out), mode="plan")
    text = json.dumps(res, indent=2, ensure_ascii=False) if args.json else (res.get("diff") or res.get("markdown") or "")
    sys.stdout.write(text.rstrip("\n") + "\n")
    return 0
