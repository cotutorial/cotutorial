"""Unified multi-environment TUI, GUI, and VUI surface executor for Co-Tutorial."""

from __future__ import annotations

import base64
import errno
import json
import os
import pty
import re
import select
import shlex
import shutil
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cotutorial import redact_secrets
from cotutorial.mcp_outcome import mcp_outcome
from cotutorial.models import TutorialStep
from cotutorial.twinerd_bridge import TwinerdMcpClient, _require_target, _target_rows, find_twinerd_mcp_bin

SURFACES = ("auto", "tui", "gui", "vui")
ENVIRONMENTS = ("local", "twinerd", "kasm", "willmux", "docker", "ssh")
TWINERD_COMPAT_ENVS = frozenset({"twinerd", "kasm"})

_ACTION_PREFIXES: Tuple[Tuple[str, str, bool], ...] = (
    ("tui-action ", "tui", False),
    ("tui-action-b64 ", "tui", True),
    ("gui-action ", "gui", False),
    ("gui-action-b64 ", "gui", True),
    ("vui-action ", "vui", False),
    ("vui-action-b64 ", "vui", True),
    ("twinerd-action ", "gui", False),
    ("twinerd-action-b64 ", "gui", True),
)

_SENSITIVE_ACTION_KEYS = frozenset({"text", "secret", "password", "token", "utterance_secret", "env"})
_DOCKER_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SSH_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:-]{0,159}$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_SAFE_TIMEOUT_MIN = 1.0
_SAFE_TIMEOUT_MAX = 600.0

_TWINERD_GUI_TOOLS = frozenset({
    "desktop_observe",
    "desktop_click",
    "desktop_drag",
    "desktop_scroll",
    "text_insert",
    "keyboard_press",
    "desktop_wait",
    "windows_list",
    "window_focus",
    "app_launch",
    "app_close",
    "kasm_workspace_create",
    "kasm_stage_file",
    "desktop_guarded_action",
    "target_metrics",
    "target_status",
    "targets_list",
})


def strip_ansi(text: str) -> str:
    """Strip VT100/ANSI control sequences and normalize CRLF line endings."""
    cleaned = _ANSI_RE.sub("", text or "")
    return cleaned.replace("\r\n", "\n").replace("\r", "\n")


def _bound_timeout(raw: Any, default: float = 30.0) -> float:
    try:
        val = float(raw if raw is not None else default)
    except (TypeError, ValueError):
        return default
    return max(_SAFE_TIMEOUT_MIN, min(_SAFE_TIMEOUT_MAX, val))


def _bound_text(text: str, limit: int = 4000) -> str:
    redacted = redact_secrets(text or "")
    return redacted[-limit:] if len(redacted) > limit else redacted


def _validate_surface(surface: str) -> str:
    norm = str(surface or "auto").strip().lower()
    if norm not in SURFACES:
        raise ValueError(f"Unsupported surface {surface!r}; expected one of {SURFACES}")
    return norm


def _validate_env(env: str) -> str:
    norm = str(env or "local").strip().lower()
    if norm not in ENVIRONMENTS:
        raise ValueError(f"Unsupported env {env!r}; expected one of {ENVIRONMENTS}")
    return norm


def encode_surface_action(surface: str, action_dict: Dict[str, Any]) -> str:
    """Encode a structured TUI/GUI/VUI action into a shlex-safe step command string."""
    surf = _validate_surface(surface)
    if surf == "auto":
        raise ValueError("Explicit surface ('tui', 'gui', or 'vui') is required for encoding")
    if not isinstance(action_dict, dict) or not str(action_dict.get("action") or "").strip():
        raise ValueError("action_dict must be an object with non-empty 'action'")
    payload = json.dumps(action_dict, separators=(",", ":"), ensure_ascii=False)
    return f"{surf}-action {shlex.quote(payload)}"


def decode_surface_action(raw_command: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Decode `tui-action`/`gui-action`/`vui-action` (plus `-b64` and `twinerd-action`) if matched."""
    text = str(raw_command or "").strip()
    for prefix, surface, is_b64 in _ACTION_PREFIXES:
        if not text.startswith(prefix):
            continue
        body = text[len(prefix) :].strip()
        if is_b64:
            padded = body + ("=" * ((4 - len(body) % 4) % 4))
            try:
                parsed = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            except Exception as exc:
                raise ValueError(f"Invalid {prefix.strip()} payload: {exc}") from exc
        else:
            parsed = _parse_inline_action_json(text, body, prefix.strip())
        if not isinstance(parsed, dict) or not str(parsed.get("action") or "").strip():
            raise ValueError(f"{prefix.strip()} must decode to an object containing 'action'")
        return surface, dict(parsed)
    return None


def _parse_inline_action_json(full_text: str, body: str, tag: str) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        try:
            tokens = shlex.split(full_text)
        except ValueError as exc:
            raise ValueError(f"Invalid {tag} shell payload: {exc}") from exc
        if len(tokens) == 2 and tokens[0] == tag:
            try:
                return json.loads(tokens[1])
            except ValueError as exc:
                raise ValueError(f"Invalid {tag} JSON payload: {exc}") from exc
        raise ValueError(f"Invalid {tag} JSON payload")


def _redact_action_dict(payload: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in payload.items():
        if str(k) in _SENSITIVE_ACTION_KEYS:
            out[k] = "[REDACTED]"
        elif isinstance(v, str):
            out[k] = redact_secrets(v)
        else:
            out[k] = v
    return out


def redact_surface_action(raw_command: str) -> str:
    """Redact potentially sensitive fields from display commands before printing/logging."""
    try:
        decoded = decode_surface_action(raw_command)
    except ValueError:
        return redact_secrets(str(raw_command or ""))
    if decoded is None:
        return redact_secrets(str(raw_command or ""))
    surf, payload = decoded
    return encode_surface_action(surf, _redact_action_dict(payload))


def discover_surfaces(env: str = "all", target: str = "default") -> Dict[str, Any]:
    """Read-only probe of available TUI, GUI, and VUI capabilities across host environments."""
    norm_env = str(env or "all").strip().lower()
    if norm_env != "all":
        _validate_env(norm_env)
    tw_mcp = find_twinerd_mcp_bin()
    willmux_bin = shutil.which("willmux")
    shellmux_bin = shutil.which("shellmux")
    tmux_bin = shutil.which("tmux")
    docker_bin = shutil.which("docker")
    ssh_bin = shutil.which("ssh")
    xdotool_bin = shutil.which("xdotool")
    wmctrl_bin = shutil.which("wmctrl")
    tts_bins = [b for b in ("espeak-ng", "spd-say", "piper") if shutil.which(b)]
    stt_bins = [b for b in ("whisper", "vosk-transcriber") if shutil.which(b)]

    return {
        "schema": "cotutorial.surface-capabilities/v1",
        "authority": "observation_only_no_execution_grant",
        "grants_execution_authority": False,
        "env_filter": norm_env,
        "target": target,
        "environments": {
            "local": {"available": True, "display": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))},
            "twinerd": {"available": bool(tw_mcp), "twinerd_mcp": tw_mcp, "cli": shutil.which("twinerd")},
            "kasm": {"available": bool(tw_mcp), "via": "twinerd-mcp:kasm_workspace_create"},
            "willmux": {"available": bool(willmux_bin), "binary": willmux_bin},
            "docker": {"available": bool(docker_bin), "binary": docker_bin},
            "ssh": {"available": bool(ssh_bin), "binary": ssh_bin},
        },
        "surfaces": {
            "tui": {
                "available": True,
                "backends": [
                    name for name, ok in (
                        ("pty", True),
                        ("tmux", bool(tmux_bin)),
                        ("shellmux", bool(shellmux_bin)),
                        ("willmux", bool(willmux_bin)),
                        ("docker_pty", bool(docker_bin)),
                        ("ssh_pty", bool(ssh_bin)),
                    ) if ok
                ],
            },
            "gui": {
                "available": bool(tw_mcp or willmux_bin or xdotool_bin or wmctrl_bin),
                "backends": [
                    name for name, ok in (
                        ("twinerd_mcp", bool(tw_mcp)),
                        ("willmux", bool(willmux_bin)),
                        ("local_x11", bool(xdotool_bin or wmctrl_bin)),
                    ) if ok
                ],
            },
            "vui": {
                "available": bool(tw_mcp or willmux_bin or tts_bins),
                "backends": [
                    name for name, ok in (
                        ("twinerd_voice_mcp", bool(tw_mcp)),
                        ("willmux_dsl", bool(willmux_bin)),
                        ("local_tts", bool(tts_bins)),
                        ("local_stt", bool(stt_bins)),
                    ) if ok
                ],
                "tts_binaries": tts_bins,
                "stt_binaries": stt_bins,
            },
        },
    }


def _wrap_env_argv(argv: Sequence[str], env: str, env_target: Optional[str]) -> List[str]:
    """Bind an argv list to `local`, `docker`, or `ssh` fail-closed without shell=True."""
    cmd = [str(part) for part in argv]
    if not cmd:
        raise ValueError("Command argv cannot be empty")
    norm_env = _validate_env(env)
    if norm_env in ("local", "willmux", "twinerd", "kasm"):
        return cmd
    target = str(env_target or "").strip()
    if norm_env == "docker":
        if not target or not _DOCKER_TARGET_RE.fullmatch(target):
            raise ValueError("env='docker' requires a valid --env-target container name/id")
        return ["docker", "exec", "-i", target, *cmd]
    if norm_env == "ssh":
        if not target or not _SSH_TARGET_RE.fullmatch(target):
            raise ValueError("env='ssh' requires a valid --env-target destination ([user@]host)")
        return ["ssh", "-o", "BatchMode=yes", "--", target, shlex.join(cmd)]
    raise ValueError(f"Unsupported command environment: {env!r}")


def _default_argv_runner(argv: Sequence[str], timeout: float) -> Tuple[int, str, str]:
    proc = subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return int(proc.returncode), proc.stdout or "", proc.stderr or ""


def _read_pty_until_exit(master_fd: int, proc: subprocess.Popen[bytes], timeout: float) -> bytes:
    deadline = time.monotonic() + timeout
    chunks: List[bytes] = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            proc.kill()
            raise TimeoutError(f"PTY command timed out after {timeout:.1f}s")
        ready, _, _ = select.select([master_fd], [], [], min(0.1, remaining))
        if ready:
            try:
                data = os.read(master_fd, 4096)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not data:
                break
            chunks.append(data)
        elif proc.poll() is not None:
            break
    while True:
        try:
            tail = os.read(master_fd, 4096)
            if not tail:
                break
            chunks.append(tail)
        except OSError:
            break
    return b"".join(chunks)


def _run_pty_session(
    argv: Sequence[str],
    inputs: Sequence[str] = (),
    *,
    timeout: float = 30.0,
) -> Tuple[int, str]:
    """Execute `argv` inside an isolated Linux PTY and return `(exit_code, cleaned_text)`."""
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        list(argv),
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)
    try:
        for item in inputs:
            line = str(item)
            if not line.endswith("\n"):
                line += "\n"
            os.write(master_fd, line.encode("utf-8"))
        raw_bytes = _read_pty_until_exit(master_fd, proc, timeout)
        rc = proc.wait(timeout=5)
        return int(rc), strip_ansi(raw_bytes.decode("utf-8", errors="replace"))
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass


def _check_expect(
    *,
    exit_code: int,
    expect_exit: Optional[int],
    output_text: str,
    expect_text: Optional[str],
) -> Optional[str]:
    if expect_exit is not None and exit_code != int(expect_exit):
        return f"Expected exit={expect_exit}, observed exit={exit_code}"
    if expect_text is not None and str(expect_text) not in output_text:
        return f"Expected text {expect_text!r} not found in output"
    return None


def _matches_input_receipt(reply: Any, tool: str, args: Dict[str, Any]) -> bool:
    """Recognize only the complete text receipt produced by TwinerdMcpClient.

    The Twinerd server acknowledges input with a string, without an ok/status
    field. This verifies dispatch of the requested input, never a chat reply.
    All representations must agree. Keep unrelated free text ambiguous.
    """
    if not isinstance(reply, dict) or reply.get("isError") is not False or not args.get("target_id"):
        return False
    if tool == "text_insert" and isinstance(args.get("text"), str) and args["text"]:
        expected = f"Inserted text ({len(args['text'])} chars)"
    elif tool == "keyboard_press" and args.get("key"):
        expected = f"Pressed key '{args['key']}'"
    else:
        return False
    return reply == {
        "tool": tool,
        "data": expected,
        "texts": [expected],
        "images": [],
        "isError": False,
        "structuredContent": {"result": expected},
        "content": [{"type": "text", "text": expected}],
    }


def _mcp_action(
    surface: str, action: str, env: str, tool: str, args: Dict[str, Any],
    mcp_client: Optional[Any], timeout: float, expect_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Only the outcome crosses the boundary into saved runs and receipts."""
    launch_attempted = False

    def invoke(client: Any) -> str:
        nonlocal launch_attempted
        outgoing = args
        if tool == "keyboard_press":
            key = args.get("key", args.get("combo"))
            if not isinstance(key, str) or not key.strip() or args.get("combo", key) != key:
                return "error"
            outgoing = {k: v for k, v in args.items() if k != "combo"}
            outgoing["key"] = key
        # Keep the identity check and the effect on the same connection. Read-only
        # inventory and status requests do not open a desktop or send input.
        if "target_id" in args and tool != "target_status":
            inventory = client.call_tool("targets_list", {})
            verdict = mcp_outcome(inventory, "targets_list")
            if verdict != "success":
                return verdict
            try:
                _require_target(_target_rows(inventory), args["target_id"], args.get("display"))
            except ValueError:
                return "ambiguous"
        if tool == "text_insert" and (not isinstance(args.get("text"), str) or not args["text"]):
            return "error"
        launch_attempted = tool == "app_launch"
        reply = client.call_tool(tool, outgoing)
        verdict = mcp_outcome(reply, tool)
        if verdict == "ambiguous" and _matches_input_receipt(reply, tool, outgoing):
            verdict = "success"
        if verdict == "success" and expect_text and str(expect_text) not in json.dumps(reply, ensure_ascii=False):
            return "expectation_failed"
        return verdict

    try:
        if mcp_client is None:
            with TwinerdMcpClient(timeout=timeout) as client:
                outcome = invoke(client)
        else:
            outcome = invoke(mcp_client)
    except (TimeoutError, subprocess.TimeoutExpired):
        outcome = "timeout"
    except Exception:
        # A transport exception can contain tool arguments, user data or server output.
        outcome = "error"
    record = {
        "surface": surface, "env": env, "action": action,
        "backend": "twinerd_voice_mcp" if surface == "vui" else "twinerd_mcp",
        "status": "passed" if outcome == "success" else "failed",
        "outcome": outcome,
    }
    if tool == "app_launch":
        record["launch_attempted"] = launch_attempted
    if outcome != "success":
        record["message"] = f"Twinerd MCP {tool} returned {outcome}"
    return record


def _execute_tui_pty_or_mux(
    action_name: str,
    action_dict: Dict[str, Any],
    *,
    env: str,
    env_target: Optional[str],
    timeout: float,
    mcp_client: Optional[Any],
    runner_fn: Callable[[Sequence[str], float], Tuple[int, str, str]],
) -> Dict[str, Any]:
    if action_name == "pty_run":
        raw_argv = action_dict.get("argv")
        if not isinstance(raw_argv, list) or not raw_argv:
            raise ValueError("tui-action 'pty_run' requires non-empty 'argv' list")
        wrapped = _wrap_env_argv(raw_argv, env, env_target)
        raw_inputs = action_dict.get("inputs") or ([] if action_dict.get("send") is None else [action_dict["send"]])
        rc, text = _run_pty_session(wrapped, [str(x) for x in raw_inputs], timeout=timeout)
        err = _check_expect(
            exit_code=rc,
            expect_exit=action_dict.get("expect_exit", 0),
            output_text=text,
            expect_text=action_dict.get("expect_text"),
        )
        return {
            "surface": "tui",
            "backend": "pty",
            "env": env,
            "action": action_name,
            "status": "failed" if err else "passed",
            "exit_code": rc,
            "screen_text": _bound_text(text),
            **({"message": err} if err else {}),
        }

    if action_name in ("terminal_type", "tui_twinerd") or env in TWINERD_COMPAT_ENVS:
        # A misspelled terminal command must never become implicit text input.
        if action_name not in ("terminal_type", "tui_twinerd", "text_insert", "keyboard_press"):
            return {
                "surface": "tui", "env": env, "action": action_name, "status": "failed",
                "backend": "twinerd_mcp", "outcome": "error", "message": "Unsupported Twinerd TUI action",
            }
        tool = "keyboard_press" if action_name == "keyboard_press" else "text_insert"
        args: Dict[str, Any] = {"target_id": str(action_dict.get("target_id", env_target) or "")}
        if tool == "keyboard_press":
            args.update({k: action_dict[k] for k in ("key", "combo") if k in action_dict})
        else:
            args["text"] = action_dict.get("text")
        return _mcp_action("tui", action_name, env, tool, args, mcp_client, timeout, action_dict.get("expect_text"))

    if action_name.startswith("tmux_"):
        argv = _build_tmux_argv(action_name, action_dict)
    elif action_name == "willmux_run":
        sub = action_dict.get("argv")
        if not isinstance(sub, list) or not sub:
            raise ValueError("tui-action 'willmux_run' requires non-empty 'argv' list")
        argv = ["willmux", *[str(x) for x in sub]]
    elif action_name == "shellmux_profile":
        sub = action_dict.get("argv")
        if not isinstance(sub, list) or not sub:
            raise ValueError("tui-action 'shellmux_profile' requires non-empty 'argv' list")
        argv = ["shellmux", *[str(x) for x in sub]]
    else:
        raise ValueError(f"Unsupported TUI action: {action_name!r}")

    wrapped = _wrap_env_argv(argv, env, env_target)
    rc, stdout, stderr = runner_fn(wrapped, timeout)
    combined = (stdout or "") + ("\n" + stderr if stderr else "")
    err = _check_expect(
        exit_code=rc,
        expect_exit=action_dict.get("expect_exit", 0),
        output_text=combined,
        expect_text=action_dict.get("expect_text"),
    )
    return {
        "surface": "tui",
        "backend": action_name.split("_", 1)[0],
        "env": env,
        "action": action_name,
        "status": "failed" if err else "passed",
        "exit_code": rc,
        "screen_text": _bound_text(combined),
        **({"message": err} if err else {}),
    }


def _build_tmux_argv(action_name: str, action_dict: Dict[str, Any]) -> List[str]:
    pane = str(action_dict.get("target") or action_dict.get("pane") or "").strip()
    if action_name == "tmux_capture":
        cmd = ["tmux", "capture-pane", "-p"]
        return [*cmd, "-t", pane] if pane else cmd
    if action_name == "tmux_send":
        keys = str(action_dict.get("keys") or action_dict.get("text") or "")
        if not keys:
            raise ValueError("tmux_send requires 'keys' or 'text'")
        cmd = ["tmux", "send-keys"]
        if pane:
            cmd.extend(["-t", pane])
        cmd.extend([keys, "Enter"])
        return cmd
    raise ValueError(f"Unsupported tmux action: {action_name!r}")


def _execute_gui_action(
    action_name: str,
    action_dict: Dict[str, Any],
    *,
    env: str,
    env_target: Optional[str],
    timeout: float,
    mcp_client: Optional[Any],
    runner_fn: Callable[[Sequence[str], float], Tuple[int, str, str]],
) -> Dict[str, Any]:
    backend = str(action_dict.get("backend") or "").strip().lower()
    if env == "willmux" or backend == "willmux":
        sub = action_dict.get("argv") or _willmux_gui_argv(action_name, action_dict)
        rc, stdout, stderr = runner_fn(["willmux", *[str(x) for x in sub]], timeout)
        combined = (stdout or "") + ("\n" + stderr if stderr else "")
        err = _check_expect(
            exit_code=rc,
            expect_exit=action_dict.get("expect_exit", 0),
            output_text=combined,
            expect_text=action_dict.get("expect_text"),
        )
        return {
            "surface": "gui",
            "backend": "willmux",
            "env": env,
            "action": action_name,
            "status": "failed" if err else "passed",
            "exit_code": rc,
            "output": _bound_text(combined),
            **({"message": err} if err else {}),
        }

    if backend == "local_x11":
        if not shutil.which("xdotool"):
            return {"surface": "gui", "backend": "local_x11", "env": env, "action": action_name, "status": "failed", "message": "xdotool is not installed"}
        cmd = _local_x11_argv(action_name, action_dict)
        rc, stdout, stderr = runner_fn(cmd, timeout)
        combined = (stdout or "") + ("\n" + stderr if stderr else "")
        err = _check_expect(exit_code=rc, expect_exit=action_dict.get("expect_exit", 0), output_text=combined, expect_text=action_dict.get("expect_text"))
        return {
            "surface": "gui",
            "backend": "local_x11",
            "env": env,
            "action": action_name,
            "status": "failed" if err else "passed",
            "exit_code": rc,
            "output": _bound_text(combined),
            **({"message": err} if err else {}),
        }

    if action_name not in _TWINERD_GUI_TOOLS:
        raise ValueError(f"Unsupported GUI action: {action_name!r}")
    mcp_args = {k: v for k, v in action_dict.items() if k not in ("action", "backend", "expect_text", "timeout")}
    if action_name not in ("targets_list", "kasm_workspace_create"):
        mcp_args.setdefault("target_id", str(env_target or ""))
    return _mcp_action("gui", action_name, env, action_name, mcp_args, mcp_client, timeout, action_dict.get("expect_text"))


def _willmux_gui_argv(action_name: str, action_dict: Dict[str, Any]) -> List[str]:
    win = str(action_dict.get("window") or action_dict.get("pane") or "A").strip()
    if action_name in ("window_focus", "focus"):
        return ["focus", win]
    if action_name == "open":
        url = str(action_dict.get("url") or "").strip()
        if not url:
            raise ValueError("willmux 'open' action requires 'url'")
        return ["open", url]
    if action_name == "window_info":
        return ["window-info", win]
    if action_name == "desktop_observe":
        return ["twin", "--json"]
    raise ValueError(f"Unsupported willmux GUI action: {action_name!r}")


def _local_x11_argv(action_name: str, action_dict: Dict[str, Any]) -> List[str]:
    if action_name == "text_insert":
        return ["xdotool", "type", "--clearmodifiers", "--", str(action_dict.get("text") or "")]
    if action_name == "keyboard_press":
        return ["xdotool", "key", str(action_dict.get("combo") or "Return")]
    if action_name == "desktop_click":
        x, y = int(action_dict.get("x") or 0), int(action_dict.get("y") or 0)
        return ["xdotool", "mousemove", str(x), str(y), "click", "1"]
    raise ValueError(f"Unsupported local_x11 GUI action: {action_name!r}")


def _execute_vui_action(
    action_name: str,
    action_dict: Dict[str, Any],
    *,
    env: str,
    env_target: Optional[str],
    timeout: float,
    mcp_client: Optional[Any],
    runner_fn: Callable[[Sequence[str], float], Tuple[int, str, str]],
) -> Dict[str, Any]:
    backend = str(action_dict.get("backend") or "").strip().lower()
    if action_name == "voice_test":
        args = {"username": str(action_dict.get("username") or "synthetic_student_twin")}
        return _mcp_action("vui", action_name, env, "digital_twin_voice_test_run", args, mcp_client, timeout)

    if action_name == "tts_speak":
        text = str(action_dict.get("text") or "").strip()
        if not text:
            raise ValueError("vui-action 'tts_speak' requires non-empty 'text'")
        tts_bin = shutil.which("espeak-ng") or shutil.which("spd-say")
        if not tts_bin:
            if action_dict.get("allow_dry_transcript"):
                return {"surface": "vui", "backend": "transcript_only", "env": env, "action": action_name, "status": "passed", "transcript": redact_secrets(text)}
            return {"surface": "vui", "backend": "local_tts", "env": env, "action": action_name, "status": "failed", "message": "No local TTS binary (espeak-ng/spd-say) available"}
        rc, stdout, stderr = runner_fn([tts_bin, text], timeout)
        return {
            "surface": "vui",
            "backend": tts_bin,
            "env": env,
            "action": action_name,
            "status": "passed" if rc == 0 else "failed",
            "exit_code": rc,
            "output": _bound_text((stdout or "") + ("\n" + stderr if stderr else "")),
        }

    if action_name in ("voice_dispatch", "utterance", "assert_voice_dsl"):
        utterance = str(action_dict.get("utterance") or "").strip()
        if not utterance:
            raise ValueError(f"vui-action {action_name!r} requires non-empty 'utterance'")
        use_twinerd = action_name != "assert_voice_dsl" and (backend == "twinerd" or env in TWINERD_COMPAT_ENVS)
        if use_twinerd:
            mcp_args = {
                "utterance": utterance,
                "target_id": str(action_dict.get("target_id", env_target) or ""),
                "max_staleness_ms": int(action_dict.get("max_staleness_ms") or 2000),
            }
            return _mcp_action(
                "vui", action_name, env, "voice_command_dispatch", mcp_args, mcp_client, timeout,
                action_dict.get("expect_text") or action_dict.get("expect_dsl"),
            )

        cmd = ["willmux", "dsl"]
        if action_name != "assert_voice_dsl" and bool(action_dict.get("execute")):
            cmd.append("--run")
        cmd.append(utterance)
        wrapped = _wrap_env_argv(cmd, env, env_target)
        rc, stdout, stderr = runner_fn(wrapped, timeout)
        combined = (stdout or "") + ("\n" + stderr if stderr else "")
        err = _check_expect(
            exit_code=rc,
            expect_exit=action_dict.get("expect_exit", 0),
            output_text=combined,
            expect_text=action_dict.get("expect_text") or action_dict.get("expect_dsl"),
        )
        return {
            "surface": "vui",
            "backend": "willmux_dsl",
            "env": env,
            "action": action_name,
            "status": "failed" if err else "passed",
            "exit_code": rc,
            "dsl_output": _bound_text(combined),
            **({"message": err} if err else {}),
        }

    raise ValueError(f"Unsupported VUI action: {action_name!r}")


def _extract_step_commands(step: TutorialStep) -> List[str]:
    seen: set[str] = set()
    cmds: List[str] = []
    for act in step.actions or []:
        if not isinstance(act, dict):
            continue
        direct = str(act.get("cmd") or "").strip()
        if direct and direct not in seen:
            seen.add(direct)
            cmds.append(direct)
        elif not direct and isinstance(act.get("payload"), dict):
            nested = str(act["payload"].get("command") or "").strip()
            if nested and nested not in seen:
                seen.add(nested)
                cmds.append(nested)
    for raw in step.bang_commands or []:
        text = str(raw).strip()
        if text and text not in seen:
            seen.add(text)
            cmds.append(text)
    return cmds


def execute_surface_step(
    step: TutorialStep,
    *,
    surface: str = "auto",
    env: str = "local",
    env_target: Optional[str] = None,
    global_allowed: Sequence[str] = (),
    per_step: Optional[Dict[str, List[str]]] = None,
    command_timeout: int = 30,
    mcp_client: Optional[Any] = None,
    runner_fn: Optional[Callable[[Sequence[str], float], Tuple[int, str, str]]] = None,
) -> Dict[str, Any]:
    """Execute a Co-Tutorial step across TUI, GUI, and/or VUI surfaces fail-closed."""
    enforce_surface = _validate_surface(surface)
    norm_env = _validate_env(env)
    run_argv = runner_fn or _default_argv_runner
    default_timeout = _bound_timeout(command_timeout)

    raw_cmds = _extract_step_commands(step)
    if not raw_cmds:
        return {
            "status": "skipped",
            "executor": "surface",
            "surface": enforce_surface,
            "env": norm_env,
            "message": "Step declares no surface or command actions; nothing was run.",
        }

    step_allowed = set((per_step or {}).get(step.id) or ()) | set(global_allowed or ())
    results: List[Dict[str, Any]] = []
    for raw in raw_cmds:
        decoded = decode_surface_action(raw)
        if decoded is None:
            if raw not in step_allowed:
                return {
                    "status": "awaiting_human",
                    "executor": "surface",
                    "surface": enforce_surface,
                    "env": norm_env,
                    "actions": results,
                    "message": f"Non-surface step command is not allowlisted with --cmd: {raw}",
                }
            rc, out, err = run_argv(_wrap_env_argv(shlex.split(raw), norm_env, env_target), default_timeout)
            rec = {"surface": "shell", "action": raw, "status": "passed" if rc == 0 else "failed", "exit_code": rc, "output": _bound_text(out + "\n" + err)}
            results.append(rec)
            if rc != 0:
                return {"status": "failed", "executor": "surface", "surface": enforce_surface, "env": norm_env, "actions": results, "message": f"Shell command failed (exit={rc})"}
            continue

        act_surface, act_dict = decoded
        if enforce_surface != "auto" and act_surface != enforce_surface:
            return {
                "status": "failed",
                "executor": "surface",
                "surface": enforce_surface,
                "env": norm_env,
                "actions": results,
                "message": f"Surface mismatch: step action targets {act_surface!r}, but --surface {enforce_surface!r} is enforced.",
            }
        act_name = str(act_dict["action"]).strip()
        act_env = str(act_dict.get("env") or norm_env).strip().lower()
        act_env_target = str(act_dict.get("env_target") or env_target or "").strip() or None
        if (env_target and act_env_target != env_target) or (
            act_env_target and "target_id" in act_dict and act_dict["target_id"] != act_env_target
        ):
            return {
                "status": "failed", "executor": "surface", "surface": enforce_surface,
                "env": norm_env, "actions": results, "message": "Conflicting surface target",
            }
        act_timeout = _bound_timeout(act_dict.get("timeout"), default=default_timeout)
        if act_surface == "tui":
            out_rec = _execute_tui_pty_or_mux(
                act_name, act_dict, env=act_env, env_target=act_env_target, timeout=act_timeout, mcp_client=mcp_client, runner_fn=run_argv,
            )
        elif act_surface == "gui":
            out_rec = _execute_gui_action(
                act_name, act_dict, env=act_env, env_target=act_env_target, timeout=act_timeout, mcp_client=mcp_client, runner_fn=run_argv,
            )
        else:
            out_rec = _execute_vui_action(
                act_name, act_dict, env=act_env, env_target=act_env_target, timeout=act_timeout, mcp_client=mcp_client, runner_fn=run_argv,
            )
        results.append(out_rec)
        if out_rec.get("status") != "passed":
            return {
                "status": "failed",
                "executor": "surface",
                "surface": enforce_surface,
                "env": norm_env,
                "env_target": env_target,
                "actions": results,
                "message": out_rec.get("message") or f"{act_surface} action {act_name!r} failed",
            }

    message = f"{len(results)} surface action(s) completed on env={norm_env}."
    if any(item.get("launch_attempted") for item in results):
        message = "Twinerd acknowledged application launch, process exit unverified."
    return {
        "status": "passed",
        "executor": "surface",
        "surface": enforce_surface,
        "env": norm_env,
        "env_target": env_target,
        "actions": results,
        "message": message,
    }
