"""Deterministic + OQLLM-assisted compiler from OQL v6 hardware scenarios to Co-Tutorial DAGs."""

from __future__ import annotations

import json
import re
import shlex
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cotutorial import redact_secrets
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.oqllm_bridge import _chat_completion_json, resolve_oqllm_base, resolve_oqllm_token

_META_RE = re.compile(r"^\s*(VERSION|SCENARIO|DEVICE_TYPE|DEVICE_MODEL|MANUFACTURER|CATEGORY|DESCRIPTION)\s*:\s*(.*)$", re.IGNORECASE)
_BLOCK_RE = re.compile(r"^(TASK|TEST_STEP|TEST|GOAL|CONFIG|EVENT|MACRO|FUNC)\b(?:\s+(.*))?\s*:\s*$", re.IGNORECASE)
_HARDWARE_CMDS = {"SET", "CALIBRATE_PRESSURE", "PRESSURE", "PUMP", "SAMPLE"}


def _slug(text: str, fallback: str = "step") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (cleaned[:48].rstrip("-")) or fallback


def derive_scenarios_api_url(connect_url: str, scenario_id: str) -> str:
    """Derive `/api/v3/scenarios-store/<scenario_id>` from a connect-scenario UI URL."""
    parsed = urllib.parse.urlsplit(connect_url.strip())
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid connect-scenario URL: {connect_url}")
    sid = urllib.parse.quote(scenario_id.strip(), safe="")
    return f"{parsed.scheme}://{parsed.netloc}/api/v3/scenarios-store/{sid}"


def infer_scenario_id(source_path: Optional[str] = None, connect_url: Optional[str] = None, meta: Optional[Dict[str, str]] = None) -> str:
    """Resolve scenario slug from URL query `scenario=`, file stem, or SCENARIO metadata."""
    if connect_url:
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(connect_url).query)
        cand = (qs.get("scenario") or [""])[0].strip()
        if cand:
            return cand
    if source_path:
        stem = Path(source_path).stem.strip()
        if stem:
            return stem
    title = (meta or {}).get("scenario") or "oql-scenario"
    return _slug(title, fallback="oql-scenario")


def _split_oql_tokens(line: str) -> List[str]:
    lex = shlex.shlex(line, posix=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    try:
        return list(lex)
    except ValueError:
        return line.split()


def _parse_oql_fallback(source: str) -> Dict[str, Any]:
    meta: Dict[str, str] = {}
    blocks: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for lineno, raw_line in enumerate(source.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw_line[0].isspace():
            m_meta = _META_RE.match(stripped)
            if m_meta:
                meta[m_meta.group(1).lower()] = m_meta.group(2).strip().strip("'\"")
                current = None
                continue
            m_blk = _BLOCK_RE.match(stripped)
            if m_blk:
                blk_type = m_blk.group(1).upper()
                inline_name = (m_blk.group(2) or "").strip().strip("'\"")
                current = {"type": blk_type, "name": inline_name, "line": lineno, "cmds": []}
                blocks.append(current)
                continue
        if current is None:
            continue
        toks = _split_oql_tokens(stripped)
        if not toks:
            continue
        cmd = toks[0].upper()
        args = toks[1:]
        if cmd == "NAME" and args and not current["name"]:
            current["name"] = args[0]
        current["cmds"].append({"cmd": cmd, "raw": stripped, "args": {}, "tokens": args, "line": lineno})

    return {
        "version": int(meta.get("version") or 6) if str(meta.get("version") or "6").isdigit() else 6,
        "meta": meta,
        "blocks": blocks,
    }


def parse_oql_blocks(source: str, filename: str = "<cotutorial>") -> Dict[str, Any]:
    """Parse OQL via fallback AST enriched by `oqlos.core.oql_parser` when installed.

    `oqlos.core.oql_parser.parse_oql` rejects domain-specific OQL commands (e.g.
    `CALIBRATE_PRESSURE`, `PRESSURE`, `IF_DELTA_IN`) and omits them from `blk.cmds`.
    Keeping `_parse_oql_fallback(source)` as the structural baseline preserves all
    domain commands while attaching structured `args` and metadata parsed by core.
    """
    fallback = _parse_oql_fallback(source)
    try:
        from oqlos.core.oql_parser import parse_oql as _core_parse_oql  # type: ignore
    except ImportError:
        return fallback

    try:
        doc = _core_parse_oql(source, filename)
    except Exception:
        return fallback

    core_cmds_by_line: Dict[int, Dict[str, Any]] = {}
    for blk in getattr(doc, "blocks", []) or []:
        for c in getattr(blk, "cmds", None) or []:
            lineno = int(getattr(c, "line", 0) or 0)
            if lineno > 0:
                core_cmds_by_line[lineno] = {
                    "cmd": str(getattr(c, "cmd", "")).upper(),
                    "raw": str(getattr(c, "raw", "")),
                    "args": dict(getattr(c, "args", None) or {}),
                }

    for blk in fallback["blocks"]:
        for cmd in blk["cmds"]:
            core_match = core_cmds_by_line.get(int(cmd.get("line") or 0))
            if core_match and core_match["cmd"] == cmd["cmd"]:
                cmd["args"] = core_match["args"]
            else:
                cmd.setdefault("args", {})

    merged_meta = {str(k).lower(): str(v) for k, v in (getattr(doc, "meta", None) or {}).items()}
    for k, v in fallback["meta"].items():
        merged_meta.setdefault(k, v)
    fallback["meta"] = merged_meta
    raw_ver = getattr(doc, "oql_version", None)
    if isinstance(raw_ver, int) and raw_ver > 0:
        fallback["version"] = raw_ver
    return fallback


_PROBE_PASSTHROUGH_KINDS = {
    "http_json", "http_origin", "dns_a", "oql_scenario_store", "personauth_device_probe",
    "oqllm_ready", "twinerd_vm_probe", "gh_org_installations", "lockerless_entry_exists",
}


def _parse_probe_clause(tokens: List[str]) -> Dict[str, Any]:
    """Translate one `PROBE <kind> <args...>` line into a runner probe declaration."""
    kind = str(tokens[0] if tokens else "").strip().lower()
    rest = [str(t).strip() for t in tokens[1:]]
    if not kind:
        return {}
    if kind == "shell":
        return {"type": "shell", "command": " ".join(t for t in rest if t)}
    if kind == "file_contains":
        probe: Dict[str, Any] = {"type": "file_contains"}
        if rest:
            probe["path"] = rest[0]
        if len(rest) > 1:
            probe["text"] = " ".join(rest[1:])
        return probe
    if kind == "git_ref":
        probe = {"type": "git_ref"}
        if rest:
            probe["repo"] = rest[0]
        if len(rest) > 1:
            probe["ref"] = rest[1]
        if len(rest) > 2:
            probe["expected"] = rest[2]
        return probe
    if kind in _PROBE_PASSTHROUGH_KINDS:
        probe = {"type": kind}
        if rest:
            probe["url"] = rest[0] if kind not in ("dns_a",) else ""
        if kind == "dns_a":
            probe["hosts"] = rest
        return probe
    return {"type": kind}


def _parse_expect_clause(tokens: List[str]) -> Dict[str, Any]:
    """Translate one `EXPECT <key> <value>` line into a single expectation entry."""
    key = str(tokens[0] if tokens else "").strip().lower()
    if not key:
        return {}
    # Values keep their exact spelling: an EXPECT pattern such as '^## ' is anchored on a
    # trailing space and must not be silently trimmed into a different expression.
    value = " ".join(str(t) for t in tokens[1:])
    if key == "exit":
        try:
            return {"exit": int(value)}
        except (TypeError, ValueError):
            return {"exit": value}
    if key in ("stdout_matches", "stdout_contains", "stderr_matches"):
        return {key: value}
    return {key: value}


def _describe_block_human(block: Dict[str, Any], lang: str = "pl") -> Dict[str, Any]:
    """Build deterministic human-readable explanation and actor classification for an OQL block."""
    btype = block["type"]
    name = block.get("name") or btype
    cmds = block.get("cmds") or []
    cmd_names = [c["cmd"] for c in cmds]
    is_pl = lang.lower().startswith("pl")

    notes: List[str] = []
    prompts: List[str] = []
    actuates_hw = False
    probe_decl: Dict[str, Any] = {}
    expect_decl: Dict[str, Any] = {}

    for c in cmds:
        op = c["cmd"]
        toks = c.get("tokens") or []
        args = c.get("args") or {}
        if op == "PROBE" and toks:
            parsed_probe = _parse_probe_clause(toks)
            probe_decl.update(parsed_probe)
            if parsed_probe:
                notes.append(
                    (f"Weryfikacja maszynowa (PROBE {parsed_probe.get('type')}): {c['raw']}")
                    if is_pl else f"Machine verification (PROBE {parsed_probe.get('type')}): {c['raw']}"
                )
            continue
        if op == "EXPECT" and toks:
            parsed_expect = _parse_expect_clause(toks)
            expect_decl.update(parsed_expect)
            if parsed_expect:
                expect_key = next(iter(parsed_expect))
                notes.append(
                    (f"Oczekiwanie {expect_key} = {parsed_expect[expect_key]!r}")
                    if is_pl else f"Expectation {expect_key} = {parsed_expect[expect_key]!r}"
                )
            continue
        if op in _HARDWARE_CMDS:
            actuates_hw = True
        if op == "PROMPT":
            msg = str(args.get("message") or (toks[0] if toks else c["raw"]))
            prompts.append(msg)
            notes.append((f"Ocena operatora (PROMPT): {msg}") if is_pl else f"Operator prompt: {msg}")
        elif op == "CALIBRATE_PRESSURE":
            sensor = str(args.get("sensor") or (toks[0] if toks else "PI1"))
            notes.append(
                f"Kalibracja charakterystyki pneumatycznej toru i założonej maski dla sensora {sensor}."
                if is_pl else f"Calibrate pneumatic response and attached mask characteristics on {sensor}."
            )
        elif op == "PRESSURE":
            sensor = str(args.get("sensor") or (toks[0] if toks else "PI1"))
            target = str(args.get("target") or (toks[1] if len(toks) > 1 else ""))
            tol = args.get("tolerance")
            tol_txt = f" (±{tol})" if tol else ""
            notes.append(
                f"Zamknięta pętla regulacji ciśnienia {sensor} -> {target}{tol_txt}."
                if is_pl else f"Closed-loop pressure regulation on {sensor} -> {target}{tol_txt}."
            )
        elif op == "IF_DELTA_IN":
            sensor = str(args.get("sensor") or (toks[0] if toks else "PI1"))
            operator = str(args.get("operator") or (toks[1] if len(toks) > 1 else "<"))
            thr = str(args.get("threshold") or (toks[2] if len(toks) > 2 else ""))
            win = str(args.get("window_s") or (toks[3] if len(toks) > 3 else ""))
            notes.append(
                f"Kontrola zmiany bezwzględnej |Δ{sensor}| {operator} {thr} w oknie czasu {win} s."
                if is_pl else f"Monitor |Δ{sensor}| {operator} {thr} within {win} s window."
            )
        elif op in ("RANGE", "MIN", "MAX"):
            notes.append((f"Kryterium {op}: {c['raw']}") if is_pl else f"Criterion {op}: {c['raw']}")
        elif op == "SET" and len(toks) >= 2:
            notes.append(f"SET {toks[0]} = {toks[1]}")
        elif op == "TIMER" and toks:
            notes.append((f"Oczekiwanie {toks[0]}") if is_pl else f"Wait {toks[0]}")
        elif op in ("PASS", "FAIL") and toks:
            notes.append(f"{op}: {toks[-1]}")

    if not notes:
        notes.append((f"Wykonaj blok {btype}: {name} ({', '.join(cmd_names[:6])}).") if is_pl else f"Run {btype}: {name}.")

    is_human = bool(prompts)
    if probe_decl and expect_decl:
        probe_decl = dict(probe_decl, expect=dict(expect_decl))
    return {
        "name": name,
        "type": btype,
        "actor": "human" if is_human else "machine",
        "kind": "manual" if is_human else ("write" if actuates_hw else "read"),
        "requires_grant": bool(actuates_hw and not is_human),
        "boundary_code": "operator_oql_prompt" if is_human else None,
        "description": " ".join(notes),
        "commands": cmd_names,
        "probe": probe_decl or None,
    }


def _enrich_with_oqllm(
    source: str,
    step_specs: List[Dict[str, Any]],
    *,
    lang: str,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not (api_key or resolve_oqllm_token() or base_url):
        return None
    sys_prompt = (
        "Explain an OQL v6 hardware test scenario in plain human language for operators. "
        "Return strict JSON with keys: summary (string), step_explanations (object mapping block_name -> explanation string). "
        f"Language: {lang}. Preserve exact pressures, tolerances, windows, and safety warnings."
    )
    names = [s["name"] for s in step_specs]
    user_prompt = (
        f"Blocks in order: {json.dumps(names, ensure_ascii=False)}\n\n"
        f"OQL:\n```oql\n{redact_secrets(source[:12000])}\n```"
    )
    try:
        res = _chat_completion_json(sys_prompt, user_prompt, base_url=base_url, api_key=api_key, timeout=20.0)
        return res if isinstance(res, dict) else None
    except Exception:
        return None


def oql_to_tutorial(
    source: str,
    *,
    scenario_id: Optional[str] = None,
    source_path: Optional[str] = None,
    connect_url: Optional[str] = None,
    scenarios_api_url: Optional[str] = None,
    lang: str = "pl",
    explain_via_oqllm: bool = False,
    include_twinerd_probe: bool = True,
    oqllm_base: Optional[str] = None,
    oqllm_api_key: Optional[str] = None,
) -> Tutorial:
    """Compile an OQL v6 scenario into a validated `cotutorial.tutorial/v1` DAG."""
    parsed = parse_oql_blocks(source, filename=source_path or "<oql>")
    meta = parsed["meta"]
    sid = scenario_id or infer_scenario_id(source_path, connect_url, meta)
    title_base = meta.get("scenario") or sid
    is_pl = lang.lower().startswith("pl")

    api_url = scenarios_api_url or (derive_scenarios_api_url(connect_url, sid) if connect_url else "")
    runnable = [b for b in parsed["blocks"] if b["type"] in ("TASK", "TEST_STEP", "TEST", "GOAL")]
    if not runnable:
        raise ValueError("OQL scenario contains no TASK or TEST_STEP blocks")

    all_cmds = sorted({c["cmd"] for b in runnable for c in (b.get("cmds") or [])})
    req_cmds = [c for c in ("CALIBRATE_PRESSURE", "PRESSURE", "IF_DELTA_IN") if c in all_cmds]

    steps: List[TutorialStep] = []
    prev_deps: List[str] = []

    if api_url:
        sid_probe = "step-0-oql-store-probe"
        steps.append(
            TutorialStep(
                id=sid_probe,
                title=f"Zweryfikuj scenariusz '{sid}' w API oql-store" if is_pl else f"Verify '{sid}' in oql-store API",
                actor="machine",
                kind="read",
                description=(
                    f"Sprawdza endpoint {api_url} pod kątem obecności scenariusza i komend {req_cmds or ['VERSION: 6']}."
                    if is_pl else f"Probes {api_url} for scenario DSL and required commands {req_cmds or ['VERSION: 6']}."
                ),
                probe={"type": "oql_scenario_store", "url": api_url, "required_commands": req_cmds},
                bang_links=[connect_url] if connect_url else [api_url],
                bang_commands=[f"curl -sf {api_url} | head -c 300"],
            )
        )
        prev_deps = [sid_probe]

    if include_twinerd_probe:
        sid_vm = "step-0b-twinerd-vm"
        steps.append(
            TutorialStep(
                id=sid_vm,
                title="Wykryj aktywną VM Twinerd (noVNC / KVM)" if is_pl else "Discover active Twinerd VM (noVNC / KVM)",
                actor="machine",
                kind="read",
                depends_on=list(prev_deps),
                description=(
                    "Sprawdza dostępność pulpitu noVNC i łącznika KVM do pokazu na żywo w VM."
                    if is_pl else "Probes Twinerd noVNC workspace and KVM readiness for live VM execution."
                ),
                probe={"type": "twinerd_vm_probe"},
                bang_commands=["cotutorial twinerd status"],
            )
        )
        prev_deps = [sid_vm]

    block_specs = [_describe_block_human(b, lang=lang) for b in runnable]
    llm_data = _enrich_with_oqllm(
        source, block_specs, lang=lang, base_url=oqllm_base, api_key=oqllm_api_key,
    ) if explain_via_oqllm else None
    llm_steps = (llm_data or {}).get("step_explanations") if isinstance((llm_data or {}).get("step_explanations"), dict) else {}

    used_ids = {s.id for s in steps}
    for idx, spec in enumerate(block_specs, start=1):
        base_id = f"step-{idx}-{_slug(spec['name'], fallback=spec['type'].lower())}"
        step_id = base_id if base_id not in used_ids else f"{base_id}-{idx}"
        used_ids.add(step_id)
        human_desc = str(llm_steps.get(spec["name"]) or "").strip() or spec["description"]
        steps.append(
            TutorialStep(
                id=step_id,
                title=f"[{spec['type']}] {spec['name']}",
                actor=spec["actor"],
                kind=spec["kind"],
                depends_on=list(prev_deps),
                description=human_desc,
                boundary_code=spec["boundary_code"],
                requires_grant=spec["requires_grant"],
                probe=spec.get("probe"),
                bang_links=[connect_url] if connect_url else [],
                bang_commands=(
                    [f"cotutorial twinerd demo oql-{_slug(sid)} --dry-run"]
                    if (include_twinerd_probe and spec["actor"] == "machine")
                    else []
                ),
            )
        )
        prev_deps = [step_id]

    last_cmds = runnable[-1].get("cmds") or []
    safe_end = any(c["cmd"] == "SET" and "pump" in c["raw"].lower() and "off" in c["raw"].lower() for b in runnable[-2:] for c in (b.get("cmds") or []))
    steps.append(
        TutorialStep(
            id="step-final-safety-review",
            title="Potwierdzenie stanu bezpiecznego i raportu" if is_pl else "Confirm safe end-state and protocol report",
            actor="human",
            kind="manual",
            boundary_code="final_safety_review",
            depends_on=list(prev_deps),
            description=(
                f"Zakończono {len(runnable)} bloków OQL v{parsed['version']}. "
                + ("Widoczne wyłączenie pompy na końcu scenariusza." if safe_end else "Uwaga: zweryfikuj ręcznie wyłączenie pompy i zamknięcie zaworów po teście.")
                if is_pl else
                f"Completed {len(runnable)} OQL v{parsed['version']} blocks. "
                + ("Pump switch-off observed at end of scenario." if safe_end else "Warning: verify pump off and valve closure manually.")
            ),
            bang_links=[connect_url] if connect_url else [],
        )
    )

    summary = str((llm_data or {}).get("summary") or "").strip() or (
        f"Interaktywny przewodnik Co-Tutorial wygenerowany z OQL v{parsed['version']} ({sid}, {len(runnable)} bloków)."
        if is_pl else f"Interactive Co-Tutorial compiled from OQL v{parsed['version']} ({sid}, {len(runnable)} blocks)."
    )
    tut = Tutorial(
        id=f"oql-{_slug(sid, fallback='scenario')}",
        title=title_base,
        summary=summary,
        steps=steps,
        generator="oqllm+oql-bridge" if llm_data else "oql-bridge",
        tags=["oql", f"v{parsed['version']}", sid, *(req_cmds[:3])],
    )
    tut.validate()
    return tut
