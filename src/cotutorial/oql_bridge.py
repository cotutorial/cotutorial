"""Deterministic + OQLLM-assisted compiler from OQL v6 hardware scenarios to Co-Tutorial DAGs."""

from __future__ import annotations

import io
import json
import re
import shlex
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cotutorial import redact_secrets
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.oqllm_bridge import _chat_completion_json, resolve_oqllm_base, resolve_oqllm_token

OQL_GRAMMAR_VERSION = 6
_META_RE = re.compile(r"^\s*(VERSION|SCENARIO|DEVICE_TYPE|DEVICE_MODEL|MANUFACTURER|CATEGORY|DESCRIPTION)\s*:\s*(.*)$", re.IGNORECASE)
_BLOCK_RE = re.compile(r"^(TASK|TEST_STEP|TEST|GOAL|CONFIG|EVENT|MACRO|FUNC)\b(?:\s+(.*))?\s*:\s*$", re.IGNORECASE)
_HARDWARE_CMDS = {"SET", "CALIBRATE_PRESSURE", "PRESSURE", "PUMP", "SAMPLE"}
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")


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


class OqlSyntaxError(ValueError):
    """A bridge diagnostic with a one-based line relative to the OQL source."""

    def __init__(self, line: int, message: str) -> None:
        self.line = line
        super().__init__(f"OQL line {line}: {message}")


def _split_oql_tokens(line: str, *, strict_line: int | None = None) -> List[str]:
    lex = shlex.shlex(line, posix=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    try:
        return list(lex)
    except ValueError as exc:
        if strict_line is not None:
            raise OqlSyntaxError(strict_line, str(exc)) from exc
        return line.split()


def _parse_oql_fallback(source: str, *, strict: bool = False) -> Dict[str, Any]:
    meta: Dict[str, str] = {}
    blocks: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    # Keep diagnostic offsets consistent with Markdown's CR/LF line boundaries.
    # str.splitlines() would turn other invisible separators into new commands.
    lines = io.StringIO(source, newline=None) if strict else source.splitlines()
    for lineno, raw_line in enumerate(lines, start=1):
        if strict and _CONTROL_CHARS.search(raw_line):
            raise OqlSyntaxError(lineno, "unsupported control character or line separator")
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if strict and not meta and not re.fullmatch(rf"VERSION\s*:\s*{OQL_GRAMMAR_VERSION}", raw_line.rstrip(), re.IGNORECASE):
            raise OqlSyntaxError(lineno, f"expected VERSION: {OQL_GRAMMAR_VERSION} as the first declaration")
        if not raw_line[0].isspace():
            m_meta = _META_RE.match(stripped)
            if m_meta:
                key = m_meta.group(1).lower()
                value = m_meta.group(2).strip()
                if strict:
                    if key in meta:
                        raise OqlSyntaxError(lineno, f"duplicate {key.upper()} declaration")
                    if not value.strip("'\"").strip():
                        raise OqlSyntaxError(lineno, f"missing {key.upper()} value")
                    if value.startswith(("'", '"')):
                        _split_oql_tokens(value, strict_line=lineno)
                meta[key] = value.strip("'\"")
                current = None
                continue
            m_blk = _BLOCK_RE.match(stripped)
            if m_blk:
                blk_type = m_blk.group(1).upper()
                if strict:
                    _split_oql_tokens(stripped, strict_line=lineno)
                inline_name = (m_blk.group(2) or "").strip().strip("'\"")
                current = {"type": blk_type, "name": inline_name, "line": lineno, "cmds": []}
                blocks.append(current)
                continue
        if strict and (current is None or not raw_line[0].isspace()):
            raise OqlSyntaxError(lineno, "expected metadata, a block header ending in ':' or an indented command")
        if current is None:
            continue
        toks = _split_oql_tokens(stripped, strict_line=lineno if strict else None)
        if not toks:
            continue
        cmd = toks[0].upper()
        args = toks[1:]
        if strict:
            _validate_bridge_command(cmd, args, lineno)
        if cmd == "NAME" and args and not current["name"]:
            current["name"] = args[0]
        current["cmds"].append({"cmd": cmd, "raw": stripped, "args": {}, "tokens": args, "line": lineno})

    return {
        "version": int(meta["version"]) if meta.get("version", "").isdigit() else OQL_GRAMMAR_VERSION,
        "meta": meta,
        "blocks": blocks,
    }


def _check_core_diagnostics(doc: Any, parsed: dict[str, Any]) -> None:
    """Keep only known CoTutorial extensions when the optional core reports errors.

    OQLOS reports a list of strings, including valid inline task names and
    PROBE/EXPECT declarations. Match the diagnostic to the actual parsed line
    so an unrelated syntax error cannot be hidden by a valid extension.
    """
    if doc is None:
        raise ValueError("OQL parser returned no document")
    for field in ("declared_version", "oql_version"):
        version = getattr(doc, field, None)
        if version is not None and version != OQL_GRAMMAR_VERSION:
            raise ValueError(f"OQL parser reported an incompatible version (expected {OQL_GRAMMAR_VERSION})")
    errors = getattr(doc, "errors", None)
    if not errors:
        return
    extensions = {}
    for block in parsed["blocks"]:
        if block["name"] and block["type"] in {"TASK", "TEST_STEP"}:
            extensions[block["line"]] = f"'{block['type']}:'"
        for cmd in block["cmds"]:
            if cmd["cmd"] in {"PROBE", "EXPECT", "CALIBRATE_PRESSURE", "PRESSURE", "IF_DELTA_IN"}:
                extensions[cmd["line"]] = repr(cmd["cmd"])
    for error in errors:
        match = re.match(r"(?:Linia|Line) ([0-9]+): (.*)", str(error))
        if not match:
            raise ValueError("OQL parser reported invalid syntax")
        line, message = int(match[1]), match[2]
        marker = extensions.get(line)
        if marker and marker in message and (
            "'NAME ...'" in message or message.startswith(("nieznana komenda ", "unknown command "))
        ):
            continue
        raise OqlSyntaxError(line, "OQL parser reported invalid syntax")


def parse_oql_blocks(source: str, filename: str = "<cotutorial>", *, strict: bool = False) -> Dict[str, Any]:
    """Parse OQL via fallback AST enriched by `oqlos.core.oql_parser` when installed.

    `oqlos.core.oql_parser.parse_oql` rejects domain-specific OQL commands (e.g.
    `CALIBRATE_PRESSURE`, `PRESSURE`, `IF_DELTA_IN`) and omits them from `blk.cmds`.
    Keeping `_parse_oql_fallback(source)` as the structural baseline preserves all
    domain commands while attaching structured `args` and metadata parsed by core.
    Strict import checks the bridge dialect and propagates parse failures.
    Legacy scenario and configuration callers retain the permissive fallback.
    """
    fallback = _parse_oql_fallback(source, strict=strict)
    if strict:
        _validate_scenario(fallback)
    try:
        from oqlos.core.oql_parser import parse_oql as _core_parse_oql  # type: ignore
    except ImportError:
        return fallback

    try:
        doc = _core_parse_oql(source, filename)
    except Exception as exc:
        if strict:
            raise ValueError("OQL parser failed to parse the selected block") from exc
        return fallback

    if strict:
        _check_core_diagnostics(doc, fallback)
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


def _validate_probe(args: list[str], line: int) -> None:
    probe = _parse_probe_clause(args)
    kind = probe.get("type")
    if kind not in _PROBE_PASSTHROUGH_KINDS | {"needs_probe", "shell", "git_ref", "file_contains"}:
        raise OqlSyntaxError(line, "unsupported PROBE kind")
    required = {
        "shell": ("command",), "git_ref": ("repo", "ref"), "file_contains": ("path", "text"),
        "http_json": ("url",), "http_origin": ("url",), "oql_scenario_store": ("url",), "dns_a": ("hosts",),
    }
    if kind == "git_ref" and "expected" in probe and not probe["expected"]:
        # An absent expected revision is optional. An explicitly empty one
        # would silently turn a comparison into a ref-existence check.
        raise OqlSyntaxError(line, "incomplete PROBE git_ref")
    if any(not probe.get(field) for field in required.get(kind, ())) or (
        kind == "dns_a" and not all(probe["hosts"])
    ):
        raise OqlSyntaxError(line, f"incomplete PROBE {kind}")
    if (
        (kind == "needs_probe" and len(args) > 1)
        or (kind == "git_ref" and len(args) > 4)
        or (kind in _PROBE_PASSTHROUGH_KINDS - {"dns_a"} and len(args) > 2)
    ):
        raise OqlSyntaxError(line, f"unexpected argument for PROBE {kind}")


def _validate_expectation(args: list[str], line: int) -> None:
    entry = _parse_expect_clause(args)
    key = args[0].lower()
    if key not in {"exit", "stdout_matches", "stdout_contains", "stderr_matches"} or entry[key] == "":
        raise OqlSyntaxError(line, "invalid EXPECT clause")
    if key == "exit" and not isinstance(entry[key], int):
        raise OqlSyntaxError(line, "EXPECT exit requires an integer")
    if key.endswith("_matches"):
        try:
            re.compile(entry[key])
        except (re.error, OverflowError, RecursionError) as exc:
            raise OqlSyntaxError(line, "invalid EXPECT expression") from exc


_BRIDGE_COMMANDS = _HARDWARE_CMDS | {
    "NAME", "PROMPT", "VAL", "GET", "READ", "RANGE", "MIN", "MAX", "CHECK", "IF",
    "IF_DELTA", "IF_DELTA_IN", "IF_PREDELTA_IN", "PASS", "FAIL", "TIMER", "WAIT",
    "WAIT_UNTIL", "SAVE", "LOG", "ERROR", "CALL", "INCLUDE", "REPEAT", "GOTO", "ELSE",
}


def _validate_bridge_command(cmd: str, args: list[str], line: int) -> None:
    """Reject malformed declarations instead of silently dropping them on import."""
    if not args or not args[0].strip():
        raise OqlSyntaxError(line, "missing command argument")
    if cmd == "PROBE":
        _validate_probe(args, line)
    elif cmd == "EXPECT":
        _validate_expectation(args, line)
    elif cmd not in _BRIDGE_COMMANDS:
        raise OqlSyntaxError(line, "unsupported OQL command")
    elif cmd in {"SET", "PRESSURE", "SAMPLE", "MIN", "MAX"} and (len(args) < 2 or not args[1].strip()):
        raise OqlSyntaxError(line, f"incomplete {cmd} command")
    elif cmd == "SAMPLE" and args[1].upper() not in {"START", "STOP"}:
        raise OqlSyntaxError(line, "invalid SAMPLE direction")
    elif cmd in {"IF_DELTA_IN", "IF_PREDELTA_IN"}:
        if len(args) < 4 or any(not token.strip() for token in args[:4]):
            raise OqlSyntaxError(line, f"incomplete {cmd} command")
        if args[1].strip() not in {"<", "<=", ">", ">=", "≤", "≥"}:
            raise OqlSyntaxError(line, f"invalid {cmd} operator")
        if len(args) != 4 and (len(args) != 6 or args[4].upper() != "EVERY" or not args[5].strip()):
            raise OqlSyntaxError(line, f"invalid {cmd} interval")


def _validate_scenario(parsed: dict[str, Any]) -> None:
    if "version" not in parsed["meta"]:
        raise ValueError(f"Missing OQL VERSION: {OQL_GRAMMAR_VERSION}")
    for block in parsed["blocks"]:
        if not block["cmds"]:
            raise OqlSyntaxError(block["line"], "empty OQL block")
        probes = [c for c in block["cmds"] if c["cmd"] == "PROBE"]
        if len(probes) > 1:
            raise OqlSyntaxError(probes[1]["line"], "multiple PROBE declarations in one block")
        seen = set()
        for cmd in block["cmds"]:
            if cmd["cmd"] != "EXPECT":
                continue
            if not probes or probes[0]["tokens"][0].lower() != "shell":
                raise OqlSyntaxError(cmd["line"], "EXPECT requires a shell PROBE")
            key = cmd["tokens"][0].lower()
            if key in seen:
                raise OqlSyntaxError(cmd["line"], "duplicate EXPECT clause")
            seen.add(key)


def _pick_lang(is_pl: bool, pl: str, en: str) -> str:
    return pl if is_pl else en


def _append_if_note(notes: List[str], note: Optional[str]) -> None:
    if note is not None:
        notes.append(note)


def _cmd_arg_or_token(
    args: Dict[str, Any], toks: List[Any], arg_key: str, tok_idx: int, default: str = "",
) -> str:
    val = args.get(arg_key)
    # OQLOS can split a quantity such as '1.0 mbar' into an integer
    # and a separate unit. Preserve the author's exact display value.
    if arg_key in {"target", "threshold"} and len(toks) > tok_idx:
        return str(toks[tok_idx])
    if not val:
        val = toks[tok_idx] if len(toks) > tok_idx else default
    return str(val) if val else default


def _format_probe_cmd(
    c: Dict[str, Any], toks: List[Any], is_pl: bool, probe_decl: Dict[str, Any],
) -> Optional[str]:
    parsed = _parse_probe_clause(toks)
    probe_decl.update(parsed)
    if not parsed:
        return None
    ptype = parsed.get("type")
    return _pick_lang(
        is_pl,
        f"Weryfikacja maszynowa (PROBE {ptype}): {c['raw']}",
        f"Machine verification (PROBE {ptype}): {c['raw']}",
    )


def _format_expect_cmd(
    toks: List[Any], is_pl: bool, expect_decl: Dict[str, Any],
) -> Optional[str]:
    parsed = _parse_expect_clause(toks)
    expect_decl.update(parsed)
    if not parsed:
        return None
    key = next(iter(parsed))
    return _pick_lang(
        is_pl,
        f"Oczekiwanie {key} = {parsed[key]!r}",
        f"Expectation {key} = {parsed[key]!r}",
    )


def _format_pressure_note(args: Dict[str, Any], toks: List[Any], is_pl: bool) -> str:
    sensor = _cmd_arg_or_token(args, toks, "sensor", 0, "PI1")
    target = _cmd_arg_or_token(args, toks, "target", 1, "")
    tol = args.get("tolerance")
    tol_txt = f" (±{tol})" if tol else ""
    return _pick_lang(
        is_pl,
        f"Zamknięta pętla regulacji ciśnienia {sensor} -> {target}{tol_txt}.",
        f"Closed-loop pressure regulation on {sensor} -> {target}{tol_txt}.",
    )


def _format_delta_note(args: Dict[str, Any], toks: List[Any], is_pl: bool) -> str:
    sensor = _cmd_arg_or_token(args, toks, "sensor", 0, "PI1")
    operator = _cmd_arg_or_token(args, toks, "operator", 1, "<")
    thr = _cmd_arg_or_token(args, toks, "threshold", 2, "")
    win = _cmd_arg_or_token(args, toks, "window_s", 3, "").removesuffix(" s")
    return _pick_lang(
        is_pl,
        f"Kontrola zmiany bezwzględnej |Δ{sensor}| {operator} {thr} w oknie czasu {win} s.",
        f"Monitor |Δ{sensor}| {operator} {thr} within {win} s window.",
    )


def _format_simple_cmd_note(
    op: str, c: Dict[str, Any], toks: List[Any], is_pl: bool,
) -> Optional[str]:
    if op in ("RANGE", "MIN", "MAX"):
        return _pick_lang(is_pl, f"Kryterium {op}: {c['raw']}", f"Criterion {op}: {c['raw']}")
    if op == "SET" and len(toks) >= 2:
        return f"SET {toks[0]} = {toks[1]}"
    if op == "TIMER" and toks:
        return _pick_lang(is_pl, f"Oczekiwanie {toks[0]}", f"Wait {toks[0]}")
    if op in ("PASS", "FAIL") and toks:
        return f"{op}: {toks[-1]}"
    return None


def _format_actuation_cmd_note(
    op: str,
    c: Dict[str, Any],
    args: Dict[str, Any],
    toks: List[Any],
    is_pl: bool,
    prompts: List[str],
) -> Optional[str]:
    if op == "PROMPT":
        fallback = toks[0] if toks else c["raw"]
        msg = str(args.get("message") or fallback)
        prompts.append(msg)
        return _pick_lang(is_pl, f"Ocena operatora (PROMPT): {msg}", f"Operator prompt: {msg}")
    if op == "CALIBRATE_PRESSURE":
        sensor = _cmd_arg_or_token(args, toks, "sensor", 0, "PI1")
        return _pick_lang(
            is_pl,
            f"Kalibracja charakterystyki pneumatycznej toru i założonej maski dla sensora {sensor}.",
            f"Calibrate pneumatic response and attached mask characteristics on {sensor}.",
        )
    if op == "PRESSURE":
        return _format_pressure_note(args, toks, is_pl)
    if op == "IF_DELTA_IN":
        return _format_delta_note(args, toks, is_pl)
    return _format_simple_cmd_note(op, c, toks, is_pl)


def _process_block_command(
    c: Dict[str, Any],
    is_pl: bool,
    notes: List[str],
    prompts: List[str],
    probe_decl: Dict[str, Any],
    expect_decl: Dict[str, Any],
) -> bool:
    op = c["cmd"]
    toks = c.get("tokens") or []
    args = c.get("args") or {}
    if op == "PROBE" and toks:
        _append_if_note(notes, _format_probe_cmd(c, toks, is_pl, probe_decl))
        return False
    if op == "EXPECT" and toks:
        _append_if_note(notes, _format_expect_cmd(toks, is_pl, expect_decl))
        return False
    _append_if_note(notes, _format_actuation_cmd_note(op, c, args, toks, is_pl, prompts))
    return op in _HARDWARE_CMDS


def _build_block_summary_dict(
    btype: str,
    name: str,
    cmd_names: List[str],
    notes: List[str],
    is_human: bool,
    actuates_hw: bool,
    probe_decl: Dict[str, Any],
    expect_decl: Dict[str, Any],
    is_pl: bool,
) -> Dict[str, Any]:
    if not notes:
        notes.append(
            _pick_lang(
                is_pl,
                f"Wykonaj blok {btype}: {name} ({', '.join(cmd_names[:6])}).",
                f"Run {btype}: {name}.",
            )
        )
    if probe_decl and expect_decl:
        probe_decl = dict(probe_decl, expect=dict(expect_decl))
    if is_human:
        actor, kind, boundary = "human", "manual", "operator_oql_prompt"
    else:
        actor, boundary = "machine", None
        kind = "write" if actuates_hw else "read"
    return {
        "name": name,
        "type": btype,
        "actor": actor,
        "kind": kind,
        "requires_grant": bool(actuates_hw and not is_human),
        "boundary_code": boundary,
        "description": " ".join(notes),
        "commands": cmd_names,
        "probe": probe_decl or None,
    }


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
        if _process_block_command(c, is_pl, notes, prompts, probe_decl, expect_decl):
            actuates_hw = True

    return _build_block_summary_dict(
        btype, name, cmd_names, notes, bool(prompts), actuates_hw, probe_decl, expect_decl, is_pl,
    )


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


def _collect_required_commands(runnable: List[Dict[str, Any]]) -> List[str]:
    all_cmds: set[str] = set()
    for b in runnable:
        for c in b.get("cmds") or ():
            all_cmds.add(c["cmd"])
    return [c for c in ("CALIBRATE_PRESSURE", "PRESSURE", "IF_DELTA_IN") if c in all_cmds]


def _resolve_api_url(
    scenarios_api_url: Optional[str], connect_url: Optional[str], sid: str,
) -> str:
    if scenarios_api_url:
        return scenarios_api_url
    return derive_scenarios_api_url(connect_url, sid) if connect_url else ""


def _extract_runnable_blocks(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    runnable = [b for b in parsed["blocks"] if b["type"] in ("TASK", "TEST_STEP", "TEST", "GOAL")]
    if not runnable:
        raise ValueError("OQL scenario contains no TASK or TEST_STEP blocks")
    return runnable


def _build_oql_store_probe_step(
    sid: str, api_url: str, connect_url: Optional[str], req_cmds: List[str], is_pl: bool,
) -> TutorialStep:
    shown_cmds = req_cmds or ["VERSION: 6"]
    return TutorialStep(
        id="step-0-oql-store-probe",
        title=_pick_lang(is_pl, f"Zweryfikuj scenariusz '{sid}' w API oql-store", f"Verify '{sid}' in oql-store API"),
        actor="machine",
        kind="read",
        description=_pick_lang(
            is_pl,
            f"Sprawdza endpoint {api_url} pod kątem obecności scenariusza i komend {shown_cmds}.",
            f"Probes {api_url} for scenario DSL and required commands {shown_cmds}.",
        ),
        probe={"type": "oql_scenario_store", "url": api_url, "required_commands": req_cmds},
        bang_links=[connect_url] if connect_url else [api_url],
        bang_commands=[f"curl -sf {api_url} | head -c 300"],
    )


def _build_twinerd_vm_probe_step(prev_deps: List[str], is_pl: bool) -> TutorialStep:
    return TutorialStep(
        id="step-0b-twinerd-vm",
        title=_pick_lang(is_pl, "Wykryj aktywną VM Twinerd (noVNC / KVM)", "Discover active Twinerd VM (noVNC / KVM)"),
        actor="machine",
        kind="read",
        depends_on=list(prev_deps),
        description=_pick_lang(
            is_pl,
            "Sprawdza dostępność pulpitu noVNC i łącznika KVM do pokazu na żywo w VM.",
            "Probes Twinerd noVNC workspace and KVM readiness for live VM execution.",
        ),
        probe={"type": "twinerd_vm_probe"},
        bang_commands=["cotutorial twinerd status"],
    )


def _build_initial_probe_steps(
    sid: str,
    api_url: str,
    connect_url: Optional[str],
    req_cmds: List[str],
    include_twinerd_probe: bool,
    is_pl: bool,
) -> tuple[List[TutorialStep], List[str]]:
    steps: List[TutorialStep] = []
    prev_deps: List[str] = []
    if api_url:
        probe_step = _build_oql_store_probe_step(sid, api_url, connect_url, req_cmds, is_pl)
        steps.append(probe_step)
        prev_deps = [probe_step.id]
    if include_twinerd_probe:
        vm_step = _build_twinerd_vm_probe_step(prev_deps, is_pl)
        steps.append(vm_step)
        prev_deps = [vm_step.id]
    return steps, prev_deps


def _enrich_if_requested(
    source: str,
    block_specs: List[Dict[str, Any]],
    lang: str,
    explain_via_oqllm: bool,
    oqllm_base: Optional[str],
    oqllm_api_key: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not explain_via_oqllm:
        return None
    return _enrich_with_oqllm(source, block_specs, lang=lang, base_url=oqllm_base, api_key=oqllm_api_key)


def _resolve_llm_steps_and_summary(
    llm_data: Optional[Dict[str, Any]],
    version: Any,
    sid: str,
    block_count: int,
    is_pl: bool,
) -> tuple[Dict[str, Any], str]:
    data = llm_data if isinstance(llm_data, dict) else {}
    raw_steps = data.get("step_explanations")
    llm_steps = raw_steps if isinstance(raw_steps, dict) else {}
    raw_summary = str(data.get("summary") or "").strip()
    default_summary = _pick_lang(
        is_pl,
        f"Interaktywny przewodnik Co-Tutorial wygenerowany z OQL v{version} ({sid}, {block_count} bloków).",
        f"Interactive Co-Tutorial compiled from OQL v{version} ({sid}, {block_count} blocks).",
    )
    return llm_steps, raw_summary or default_summary


def _build_single_block_step(
    idx: int,
    spec: Dict[str, Any],
    llm_steps: Dict[str, Any],
    prev_deps: List[str],
    used_ids: set[str],
    sid: str,
    connect_url: Optional[str],
    include_twinerd_probe: bool,
) -> TutorialStep:
    base_id = f"step-{idx}-{_slug(spec['name'], fallback=spec['type'].lower())}"
    step_id = base_id if base_id not in used_ids else f"{base_id}-{idx}"
    used_ids.add(step_id)
    human_desc = str(llm_steps.get(spec["name"]) or "").strip() or spec["description"]
    bang_cmds = (
        [f"cotutorial twinerd demo oql-{_slug(sid)} --dry-run"]
        if (include_twinerd_probe and spec["actor"] == "machine")
        else []
    )
    return TutorialStep(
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
        bang_commands=bang_cmds,
    )


def _build_block_tutorial_steps(
    block_specs: List[Dict[str, Any]],
    llm_steps: Dict[str, Any],
    prev_deps: List[str],
    used_ids: set[str],
    sid: str,
    connect_url: Optional[str],
    include_twinerd_probe: bool,
) -> tuple[List[TutorialStep], List[str]]:
    built: List[TutorialStep] = []
    deps = list(prev_deps)
    for idx, spec in enumerate(block_specs, start=1):
        step = _build_single_block_step(
            idx, spec, llm_steps, deps, used_ids, sid, connect_url, include_twinerd_probe,
        )
        built.append(step)
        deps = [step.id]
    return built, deps


def _has_safe_pump_off(runnable: List[Dict[str, Any]]) -> bool:
    for b in runnable[-2:]:
        for c in b.get("cmds") or ():
            raw = c["raw"].lower()
            if c["cmd"] == "SET" and "pump" in raw and "off" in raw:
                return True
    return False


def _build_final_safety_step(
    runnable: List[Dict[str, Any]],
    version: Any,
    prev_deps: List[str],
    connect_url: Optional[str],
    is_pl: bool,
) -> TutorialStep:
    commands = {c["cmd"] for block in runnable for c in block.get("cmds") or ()}
    if commands <= {"NAME", "PROBE", "EXPECT"}:
        title = _pick_lang(is_pl, "Przegląd wyników sond", "Review probe results")
        desc = _pick_lang(
            is_pl,
            "Sprawdź wyniki sond i odnotuj brakujące dowody przed potwierdzeniem raportu.",
            "Check the probe results and record missing evidence before confirming the report.",
        )
    else:
        title = _pick_lang(is_pl, "Potwierdzenie stanu bezpiecznego i raportu", "Confirm safe end-state and protocol report")
        if _has_safe_pump_off(runnable):
            desc = _pick_lang(
                is_pl,
                f"Plan OQL v{version} zawiera polecenie wyłączenia pompy. Sprawdź jej stan po teście.",
                f"Pump switch-off observed in the OQL v{version} plan. Check the pump state after the test.",
            )
        else:
            desc = _pick_lang(
                is_pl,
                "Uwaga: zweryfikuj ręcznie wyłączenie pompy i zamknięcie zaworów po teście.",
                "Warning: verify pump off and valve closure manually.",
            )
    return TutorialStep(
        id="step-final-safety-review",
        title=title,
        actor="human",
        kind="manual",
        boundary_code="final_safety_review",
        depends_on=list(prev_deps),
        description=desc,
        bang_links=[connect_url] if connect_url else [],
    )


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
    strict: bool = False,
) -> Tutorial:
    """Compile an OQL v6 scenario into a validated `cotutorial.tutorial/v1` DAG."""
    parsed = parse_oql_blocks(source, filename=source_path or "<oql>", strict=strict)
    meta = parsed["meta"]
    sid = scenario_id or infer_scenario_id(source_path, connect_url, meta)
    title_base = meta.get("scenario") or sid
    is_pl = lang.lower().startswith("pl")

    runnable = _extract_runnable_blocks(parsed)
    req_cmds = _collect_required_commands(runnable)
    api_url = _resolve_api_url(scenarios_api_url, connect_url, sid)
    steps, prev_deps = _build_initial_probe_steps(
        sid, api_url, connect_url, req_cmds, include_twinerd_probe, is_pl,
    )

    block_specs = [_describe_block_human(b, lang=lang) for b in runnable]
    llm_data = _enrich_if_requested(
        source, block_specs, lang, explain_via_oqllm, oqllm_base, oqllm_api_key,
    )
    llm_steps, summary = _resolve_llm_steps_and_summary(
        llm_data, parsed["version"], sid, len(runnable), is_pl,
    )
    block_steps, prev_deps = _build_block_tutorial_steps(
        block_specs, llm_steps, prev_deps, {s.id for s in steps}, sid, connect_url, include_twinerd_probe,
    )
    steps.extend(block_steps)
    steps.append(_build_final_safety_step(runnable, parsed["version"], prev_deps, connect_url, is_pl))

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
