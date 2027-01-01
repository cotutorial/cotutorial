"""Cotutorial CLI — Heyasa ecosystem hybrid human+AI + Twinerd noVNC/KVM tutorial runner."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlparse

from cotutorial import redact_secrets
from cotutorial._compiled import render_tutorial_markdown
from cotutorial.auth import (
    DEFAULT_CLIENT_ID,
    DEFAULT_ISSUER,
    lease_tellmesh_grant_hmac,
    list_lockerless_metadata,
    load_credentials,
    logout,
    poll_device_token,
    start_device_flow,
    verify_userinfo,
)
from cotutorial.contract_enforcer import ContractEnforcer, ContractEnforcerError, load_contract_mandate
from cotutorial.curllm_bridge import AttachError
from cotutorial.models import format_version_output, get_api_registry, get_gbnf_grammar, get_poa_operations, probe_version
from cotutorial.ecosystem_bridge import discover_ecosystem_status, list_dockuri_procedures, tutorial_to_taskand_dag
from cotutorial.env_to_lockerless import format_env_import_report, import_env_to_lockerless, parse_name_map
from cotutorial.ops_bridge import parse_var_entries, render_tutorial_vars
from cotutorial.markdown_oql import MarkdownOqlBlock, select_oql_block
from cotutorial.oql_bridge import OqlSyntaxError, oql_to_tutorial
from cotutorial.oql_config_bridge import handle_config_nl, handle_from_oql_uribus, handle_to_oql
from cotutorial.oqllm_bridge import (
    OqllmGenerationError,
    analyze_blocker,
    generate_tutorial,
    get_template,
    load_builtin_templates,
    resolve_oqllm_base,
    resolve_oqllm_token,
)
from cotutorial.query import QueryBackendUnavailable, QueryOptions, query_runs, format_result
from cotutorial.portal_sync import (
    DEFAULT_API_BASE,
    execute_browser_scenario_cdp,
    list_local_runs,
    list_portal_executed_runs,
    list_user_registry_tutorials,
    revalidate_portal_runs,
    save_executed_run_to_portal,
    save_user_registry_tutorial,
)


def _run_exit_code(overall_status: str, *, dry_run: bool = False) -> int:
    """Exit code for a run: 0 completed, 2 awaiting a human, 1 otherwise.

    A dry run never executes steps, so it cannot complete. A dry run whose
    preflight is ``ready`` (machine steps could run) succeeded and exits 0;
    ``blocked`` still exits 1 so scripts and the installer see the failure.
    """
    if overall_status == "completed" or (dry_run and overall_status == "ready"):
        return 0
    return 2 if overall_status == "awaiting_human" else 1


def _graph_view() -> Any:
    """Lazy-import optional `twinerd-tui`-backed graph/GUI views only when graph/export flags run."""
    from cotutorial import graph_view

    return graph_view
from cotutorial.runner import (
    TutorialNotFoundError,
    format_run_report,
    is_local_markdown_scenario,
    load_run,
    plan_tutorial,
    refuse_markdown_resume,
    refuse_markdown_run,
    run_tutorial,
    runs_directory,
    verify_tutorial,
)
from cotutorial.secret_relay import (
    build_browser_clone_plan,
    build_seal_clipboard_plan,
    build_service_share_plan,
    build_tellmesh_zero_token_connect_plan,
    create_ephemeral_secret_relay,
    execute_browser_clone_snapshot,
    execute_seal_clipboard,
    read_secret_from_stdin_or_prompt,
    vm_inject_secret_from_share,
)
from cotutorial.tab_share import (
    list_shared_tab_sessions,
    revoke_shared_tab_session,
    run_lockerless_access,
    share_browser_tab_session,
)
from cotutorial.task_router import select_tutorial_executor
from cotutorial.twinerd_bridge import discover_twinerd_targets, launch_vm_browser_with_cdp, run_twinerd_demo, run_twinerd_guide
from cotutorial.uribus_runtime import emit_tutorial_uribus_jsonl, execute_tutorial_uribus
from cotutorial.workspace_server import create_workspace_server


@contextlib.contextmanager
def _rendered_tutorial_file(tut) -> Iterator[Path]:
    target_dir = runs_directory()
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"_rendered_{secrets.token_hex(6)}.json"
    path.write_text(json.dumps(tut.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def _browser_connector(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--connector", choices=("twinerd", "kvm", "curllm"), default="twinerd",
                        help="curllm uses isolated Firefox with --executor twinerd and "
                             "--tab-url. Add --cdp-port to attach to Chromium instead.")
    parser.add_argument("--premium-access", metavar="DOMAIN",
                        help="Allow one premium_access machine action for this domain using the bound session or Lockerless")
    parser.add_argument("--wait-for-human", metavar="STEP_ID",
                        help="Keep the curllm browser open for a named manual step until terminal confirmation")
    parser.add_argument("--cdp-target-id", help="Select one Chrome target when several pages match (curllm)")
    parser.add_argument("--open-novnc", action="store_true",
                        help="Open the selected Twinerd viewer locally on attach (curllm)")


def _positive_command_timeout(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer value: {raw!r}") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("--command-timeout must be a positive integer")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cotutorial",
        description="Cotutorial — hybrid human + AI operational tutorial & Twinerd VM noVNC/KVM CLI",
    )
    parser.add_argument("--version", "-v", action="store_true", help="Show 3-fact version and native .so verification")
    sub = parser.add_subparsers(dest="command")
    from cotutorial.google_pay_scan import register as register_google_scan
    register_google_scan(sub.add_parser("google-scan", help="Read Google transactions on Twinerd"))

    p_login = sub.add_parser("login", help="Sign in via PersonAuth RFC 8628 Device Grant")
    p_login.add_argument("--issuer", default=DEFAULT_ISSUER)
    p_login.add_argument("--client-id", default=DEFAULT_CLIENT_ID)
    p_login.add_argument("--no-poll", action="store_true", help="Start device flow and print code without polling")

    sub.add_parser("logout", help="Revoke and delete stored PersonAuth credentials")
    sub.add_parser("whoami", help="Verify and display current PersonAuth identity")

    p_gen = sub.add_parser("generate", help="Generate a hybrid human+AI tutorial via oqllm or template")
    p_gen.add_argument("problem", nargs="?", default="", help="Operational problem description")
    p_gen.add_argument("--template", help="Explicit built-in template id")
    p_gen.add_argument("--transcript-file", help="Path to terminal log/transcript to analyze")
    p_gen.add_argument("--lang", default="pl")
    p_gen.add_argument("--format", choices=("markdown", "json"), default="markdown")
    p_gen.add_argument("--no-llm", action="store_true")
    p_gen.add_argument("--require-oqllm", action="store_true", help="Fail instead of falling back when OQLLM generation is unavailable")

    p_oql = sub.add_parser("from-oql", help="Compile an OQL v6 scenario file into a human-readable Co-Tutorial (optionally with OQLLM & Twinerd VM)")
    p_oql.add_argument("oql_file", help="Path to an .oql scenario or, with --markdown, a Markdown document")
    p_oql.add_argument("--markdown", action="store_true", help="Compile one top-level fenced oql block offline (preview or tutorial JSON only)")
    p_oql.add_argument("--block", type=int, action="append", metavar="N", help="Select one OQL block by its 1-based position in --markdown input")
    p_oql.add_argument("--connect-url", default="", help="Target connect-scenario UI URL")
    p_oql.add_argument("--scenario-id", default="", help="Override scenario slug/id")
    p_oql.add_argument("--lang", default="pl", help="Human description language (pl/en)")
    p_oql.add_argument("--explain", action="store_true", help="Enrich descriptions via OQLLM /v1/chat/completions")
    p_oql.add_argument("--no-vm-probe", action="store_true", help="Omit pre-flight Twinerd VM probe step")
    p_oql.add_argument("--twinerd-guide", action="store_true", help="Launch compiled tutorial inside Twinerd VM embedded browser guide")
    p_oql.add_argument("--twinerd-demo", action="store_true", help="Plan/run KVM demo inside Twinerd VM via desktop_observe")
    p_oql.add_argument("--vm", default="default", help="Twinerd VM target id")
    p_oql.add_argument("--dry-run", action="store_true", help="Preview Twinerd demo without executing input actions")
    p_oql.add_argument("--output", default="", help="Optional output path for JSON tutorial")
    p_oql.add_argument("--uribus-out", default="", help="Emit enriched 5-mode UriBus JSONL to PATH")
    p_oql.add_argument("--urtlog-state", default="", help="Optional UrtLogStore state directory for live mirror")
    p_oql.add_argument("--json", action="store_true")

    p_to_oql = sub.add_parser("to-oql", help="Compile natural language into OQL v6 + enriched Co-Tutorial")
    p_to_oql.add_argument("nl_request", help="Natural-language test procedure description")
    p_to_oql.add_argument("--scenario-id", default="custom-oql-scenario", help="Target OQL scenario slug")
    p_to_oql.add_argument("--lang", default="pl", help="Human description language (pl/en)")
    p_to_oql.add_argument("--use-oqllm", action="store_true", help="Allow OQLLM fallback when deterministic rules match nothing")
    p_to_oql.add_argument("--output", default="", help="Optional output path for generated .oql")
    p_to_oql.add_argument("--uribus-out", default="", help="Emit 5-mode UriBus JSONL to PATH")
    p_to_oql.add_argument("--json", action="store_true")

    p_cfg_nl = sub.add_parser("config-nl", help="Inspect OQL config layer or compile NL config patch with human gate")
    p_cfg_nl.add_argument("layer_file", help="Path to OQL config layer (.oql)")
    p_cfg_nl.add_argument("--request", default="", help="Optional NL config change request (omit to render human view)")
    p_cfg_nl.add_argument("--lang", default="pl", help="Human description language (pl/en)")
    p_cfg_nl.add_argument("--use-oqllm", action="store_true", help="Allow OQLLM fallback when deterministic rules match nothing")
    p_cfg_nl.add_argument("--uribus-out", default="", help="Emit approval workflow UriBus JSONL to PATH")
    p_cfg_nl.add_argument("--json", action="store_true")

    p_plan = sub.add_parser("plan", help="Compute topological waves for a tutorial")
    p_plan.add_argument("target")
    p_plan.add_argument("--emit-uribus", default="", help="Write 5-mode UriBus JSONL output to PATH")
    p_plan.add_argument("--uribus-mode", choices=("template", "plan"), default="template")
    p_plan.add_argument("--to-taskand", action="store_true", help="Export tutorial DAG as taskand v2.2 Blueprint JSON")
    p_plan.add_argument("-g", "--graph", action="store_true", help="Show split-screen view (60%% waves/logs | 40%% DAG route & branches)")
    p_plan.add_argument("--theme", choices=("auto", "full-color", "256-color", "ansi16", "high-contrast", "bw"), default="auto",
                        help="Terminal color theme for -g / TUI output")
    p_plan.add_argument("--x-split", dest="x_split", type=float, default=None, help="Left/right split ratio (0.15-0.85, enables ◉ handle)")
    p_plan.add_argument("--y-split", dest="y_split", type=float, default=0.50, help="Top/bottom right-pane split ratio (0.15-0.85)")
    p_plan.add_argument("--ascii-html-out", dest="ascii_html_out", default=None, metavar="PATH",
                        help="Export interactive HTML/CSS ASCII web browser snapshot to PATH")
    p_plan.add_argument("--heyasa-state-out", dest="heyasa_state_out", default=None, metavar="PATH",
                        help="Export willcore.workspace-state/v1 JSON for Heyasa shellmux --state-file")
    p_plan.add_argument("--json", action="store_true")

    p_route = sub.add_parser("route", help="Route every step of a tutorial across web/desktop/shell adapters by environment & privilege")
    p_route.add_argument("target", help="Tutorial template ID, local JSON/YAML/OQL file, or registry URL")
    p_route.add_argument("--env", default="auto", help="Environment profile (auto, headless-ci, logged-in-cdp-tab, docker-novnc, local-wayland-uinput, local-x11-user, remote-ssh-sudo, local, twinerd, kasm, docker, ssh)")
    p_route.add_argument("--tab-url", dest="tab_url", default=None, help="Optional target browser tab URL")
    p_route.add_argument("--novnc-url", dest="novnc_url", default=None, help="Optional noVNC display URL")
    p_route.add_argument("--no-twinerd-tui", dest="no_twinerd_tui", action="store_true", help="Force pure-stdlib router fallback")
    p_route.add_argument("--json", action="store_true")

    p_verify = sub.add_parser("verify", help="Run read-only machine probes and show human boundaries")
    p_verify.add_argument("target")
    p_verify.add_argument("--var", dest="vars", action="append", default=[], metavar="KEY=VALUE",
                          help="Substitute {{KEY}} template variable (repeatable)")
    p_verify.add_argument("--allow-shell-probes", dest="allow_shell_probes", action="store_true",
                          help="Run the declared PROBE shell commands; mutating steps still do not run")
    p_verify.add_argument("-g", "--graph", action="store_true", help="Show split-screen view (60%% logs | 40%% DAG route & branches)")
    p_verify.add_argument("--theme", choices=("auto", "full-color", "256-color", "ansi16", "high-contrast", "bw"), default="auto",
                          help="Terminal color theme for -g / TUI output")
    p_verify.add_argument("--x-split", dest="x_split", type=float, default=None, help="Left/right split ratio (0.15-0.85, enables ◉ handle)")
    p_verify.add_argument("--y-split", dest="y_split", type=float, default=0.50, help="Top/bottom right-pane split ratio (0.15-0.85)")
    p_verify.add_argument("--json", action="store_true")

    p_run = sub.add_parser("run", help="Execute hybrid machine+human tutorial (optionally inside Twinerd VM)")
    p_run.add_argument("target", nargs="?", default="")
    p_run.add_argument("--resume", dest="resume_run_id", help="Resume an existing run id")
    p_run.add_argument("--human-done", action="store_true", help="Mark pending human boundary steps completed; the closed steps are listed on stderr")
    p_run.add_argument("--human-step", dest="human_step", action="append", default=[], metavar="STEP_ID",
                       help="Acknowledge only the named human boundary step (repeatable); STEP_ID is a plan step id such as step-4-owner-approves-the-adoption")
    p_run.add_argument("--receipt-out", dest="receipt_out", default=None, metavar="PATH",
                       help="Write a cotutorial.run-receipt/v1 evidence file for this run")
    p_run.add_argument("--allow-shell-probes", dest="allow_shell_probes", action="store_true",
                       help="Allow OQL PROBE shell steps to execute (default: fail closed)")
    p_run.add_argument("--cmd", dest="cmd", action="append", default=[], metavar="COMMAND|STEP_ID=COMMAND",
                       help="Exact step command to allow (repeatable); STEP_ID=COMMAND binds one step")
    p_run.add_argument("--probe", dest="probe", action="append", default=[], metavar="STEP_ID=JSON",
                       help="Supply a read-step probe at run time (repeatable), e.g. step-4={\"type\":\"git_ref\",\"ref\":\"HEAD\"}")
    p_run.add_argument("--var", dest="vars", action="append", default=[], metavar="KEY=VALUE",
                       help="Substitute {{KEY}} template variable (repeatable)")
    p_run.add_argument("--yes", action="store_true", help="Authorize mutating machine steps")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--grant", dest="grant_receipt", help="TellMesh tmrcpt1. grant receipt")
    p_run.add_argument("--contract", default="", help="UriBus CONTRACT id to enforce fail-closed before running")
    p_run.add_argument("--contract-mandate", dest="contract_mandate", default="", help="Path to local uritime.contract-mandate/v1 JSON file")
    p_run.add_argument("--uribus-url", dest="uribus_url", default="", help="UriBus HTTP base URL to resolve --contract")
    p_run.add_argument("--contract-actor", dest="contract_actor", default="agent:cotutorial", help="Executing grantee principal for --contract checks")
    p_run.add_argument("--executor", choices=("standard", "auto", "shell", "uribus", "twinerd", "surface"), default="standard")
    p_run.add_argument("--surface", choices=("auto", "tui", "gui", "vui"), default="auto",
                       help="Restrict or target TUI, GUI, or VUI surface for --executor surface")
    p_run.add_argument("--env", choices=("local", "twinerd", "kasm", "willmux", "docker", "ssh"), default="local",
                       help="Target execution environment for --executor surface (default: local)")
    p_run.add_argument("--env-target", dest="env_target", default=None,
                       help="Environment target binding (Twinerd target id, Docker container, or SSH [user@]host)")
    p_run.add_argument("--command-timeout", dest="command_timeout", type=_positive_command_timeout, default=30,
                       help="Per-command timeout in seconds for --executor shell (default: 30)")
    p_run.add_argument("--max-workers", dest="max_workers", type=int, default=None,
                       help="Max parallel workers for independent machine steps within a wave (default: 1 or COTUTORIAL_MAX_WORKERS)")
    p_run.add_argument("--uribus-log", default="", help="Append UriBus JSONL trace for the uribus and surface executors")
    p_run.add_argument("--urtlog-state", default="", help="Optional UrtLogStore state directory for live 5-mode mirror")
    p_run.add_argument("--cdp-port", type=int, help="Attach curllm to an existing Chromium tab via this local port")
    p_run.add_argument("--tab-url", dest="tab_url", default=None, help="Bind --executor twinerd strictly to this browser tab URL")
    p_run.add_argument("--tab", dest="tab_index", type=int, default=None, help="Bind --executor twinerd to Nth recent host browser tab")
    p_run.add_argument("--tab-match", dest="tab_match", default=None, help="Bind --executor twinerd to the recent host browser tab matching this host/title/URL substring")
    p_run.add_argument("--browser", choices=("auto", "firefox", "chrome", "chromium", "brave"), default="auto",
                       help="Host browser source for --tab / --executor twinerd session transfer")
    p_run.add_argument("--novnc-url", dest="novnc_url", default=None, help="Target noVNC URL to bind X11 display for --executor twinerd")
    p_run.add_argument("--no-transfer-session", dest="no_transfer_session", action="store_true",
                       help="Disable automatic domain-scoped host browser cookie/sessionStorage transfer")
    p_run.add_argument("--share-twinerd", dest="share_twinerd", action="store_true",
                       help="Create and display a live TellMesh https://share.twinerd.com/s/<id> browser/noVNC link")
    p_run.add_argument("--share-scope", dest="share_scope", default="",
                       help="Optional wellmanifest/scope URI for --share-twinerd (default: scope://<host>/cotutorial/live)")
    p_run.add_argument("--share-users", dest="share_users", default="",
                       help="Comma-separated allowed users/emails for --share-twinerd (default: logged-in PersonAuth email)")
    p_run.add_argument("--share-access", dest="share_access", choices=("view", "interactive"), default="view",
                       help="Access mode for --share-twinerd (default: view)")
    p_run.add_argument("--twinerd", action="store_true", help="Attach Twinerd VM noVNC guide/demo execution")
    p_run.add_argument("--twinerd-mode", choices=("guide", "demo"), default="guide")
    p_run.add_argument("--vm", default="default")
    _browser_connector(p_run)
    p_run.add_argument("--save-portal", action="store_true", help="Save executed run to api.cotutorial.com/v1/runs for reuse on user.cotutorial.com")
    p_run.add_argument("--api-base", default=DEFAULT_API_BASE, help="Override cotutorial API base URL")
    p_run.add_argument("-g", "--graph", action="store_true", help="Show split-screen view (60%% logs | 40%% live DAG route, forks & active step)")
    p_run.add_argument("--gui-mode", dest="gui_mode", choices=("auto", "semantic", "ocr", "pixels", "wireframe", "html", "desktop"), default=None,
                       help="GUI preview mode inside -g: auto/semantic DOM+OCR, html browser, desktop VM, ocr, pixels mosaic, or wireframe")
    p_run.add_argument("--theme", choices=("auto", "full-color", "256-color", "ansi16", "high-contrast", "bw"), default="auto",
                       help="Terminal color theme for -g / GUI screen output")
    p_run.add_argument("--x-split", dest="x_split", type=float, default=None, help="Left/right split ratio (0.15-0.85, enables ◉ handle)")
    p_run.add_argument("--y-split", dest="y_split", type=float, default=0.50, help="Top/bottom right-pane split ratio (0.15-0.85)")
    p_run.add_argument("--ascii-html-out", dest="ascii_html_out", default=None, metavar="PATH",
                       help="Export interactive HTML/CSS ASCII web browser snapshot to PATH")
    p_run.add_argument("--heyasa-state-out", dest="heyasa_state_out", default=None, metavar="PATH",
                       help="Export willcore.workspace-state/v1 JSON for Heyasa shellmux --state-file")
    p_run.add_argument("--json", action="store_true")

    p_runs = sub.add_parser("runs", help="List, save, or execute browser scenarios on user.cotutorial.com (/v1/runs)")
    p_runs.add_argument("--local", action="store_true", help="List local cotutorial run-state files")
    p_runs.add_argument("--save", dest="save_run_id", default="", help="Upload a local run_id to /v1/runs")
    p_runs.add_argument("--browser-url", default="", help="Execute a browser CDP scenario against URL and save to /v1/runs")
    p_runs.add_argument("--title", default="", help="Scenario title when executing --browser-url")
    p_runs.add_argument("--scenario-id", default="browser-scenario-cdp", help="Scenario ID for --browser-url")
    p_runs.add_argument("--cdp-port", type=int, default=0, help="Existing Chrome CDP port (0 = launch ephemeral Chromium)")
    p_runs.add_argument("--headed", action="store_true", help="Run Chromium non-headless (e.g. inside Twinerd DISPLAY)")
    p_runs.add_argument("--vm", default="default")
    p_runs.add_argument("--revalidate", action="store_true", help="Inspect open /v1/runs queue entries for duplicates or merged PRs")
    p_runs.add_argument("--apply", action="store_true", help="With --revalidate, PATCH superseded/resolved runs on api.cotutorial.com")
    p_runs.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_runs.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("record", help="Record Chrome CDP session or DOM trace into a secret-stripped cotutorial.tutorial/v1 + UriBus template")
    p_rec.add_argument("--vm", default="default")
    p_rec.add_argument("--cdp-port", type=int, default=9222)
    p_rec.add_argument("--cdp-host", default=None)
    p_rec.add_argument("--cdp-proxy-url", default=None)
    p_rec.add_argument("--from-trace", default="", help="Offline CDP/DOM event JSON file path")
    p_rec.add_argument("--duration", type=float, default=15.0, help="CDP capture duration in seconds")
    p_rec.add_argument("--id", dest="tutorial_id", default="", help="Compiled tutorial slug/id")
    p_rec.add_argument("--title", default="", help="Compiled tutorial title")
    p_rec.add_argument("--output", default="", help="Optional path to write compiled tutorial JSON")
    p_rec.add_argument("--emit-uribus", default="", help="Optional path to emit 5-mode UriBus TEMPLATE JSONL")
    p_rec.add_argument("--save-portal", action="store_true", help="Save compiled session to api.cotutorial.com/v1/runs")
    p_rec.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_rec.add_argument("--json", action="store_true")

    p_watch = sub.add_parser("watch", help="Run proactive SENSOR -> TRIGGER -> PLAN loop (TLS, HTTP, Lockerless staleness, Twinerd VM)")
    p_watch.add_argument("--once", action="store_true", default=True, help="Run a single sensor evaluation tick (default)")
    p_watch.add_argument("--loop", action="store_true", help="Poll repeatedly up to --max-ticks")
    p_watch.add_argument("--interval", type=float, default=60.0, help="Polling interval seconds when --loop is used")
    p_watch.add_argument("--max-ticks", type=int, default=1, help="Max ticks when --loop is enabled")
    p_watch.add_argument("--check-tls", action="append", default=[], help="Host[:port] to check TLS certificate expiry")
    p_watch.add_argument("--check-http", action="append", default=[], help="HTTP/HTTPS URL to check endpoint health")
    p_watch.add_argument("--check-lockerless-stale", action="store_true", help="Check Lockerless metadata for expiring/stale entries")
    p_watch.add_argument("--check-twinerd", action="store_true", help="Check Twinerd VM/noVNC readiness")
    p_watch.add_argument("--warn-days", type=int, default=30, help="TLS days-remaining warning threshold")
    p_watch.add_argument("--max-age-days", type=int, default=90, help="Lockerless secret max-age staleness threshold")
    p_watch.add_argument("--tutorial", default="", help="Override remediation template id on trigger")
    p_watch.add_argument("--uribus-log", default="", help="Append 5-mode UriBus events to JSONL")
    p_watch.add_argument("--urtlog-state", default="", help="Mirror UriBus events into UrtLogStore state dir")
    p_watch.add_argument("--save-portal", action="store_true", help="Save triggered remediation run to /v1/runs")
    p_watch.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_watch.add_argument("--json", action="store_true")

    p_tw = sub.add_parser("twinerd", help="Drive Twinerd VM noVNC embedded browser guides & AI KVM demos")
    tw_sub = p_tw.add_subparsers(dest="tw_command", required=True)
    p_tw_status = tw_sub.add_parser("status", help="Discover Twinerd VMs, noVNC URLs, TellMesh & KVM readiness")
    p_tw_status.add_argument("--json", action="store_true")

    p_preview = tw_sub.add_parser("preview", help="Watch the layout of a Twinerd browser tab via curllm without reading field values")
    p_preview.add_argument("--vm", default="default")
    p_preview.add_argument("--tab-url", required=True, help="Exact origin, optionally with a page path")
    p_preview.add_argument("--cdp-port", type=int, help="Attach curllm to an existing Chromium tab via this local port")
    p_preview.add_argument("--diagnose", action="store_true",
                           help="Classify a covered --check-target with curllm")
    p_preview.add_argument("--check-target", metavar="SELECTOR",
                           help="Report one read-only curllm hit test as JSON and exit")
    p_preview.add_argument("--cdp-target-id", help="Select one Chrome target when several pages match")
    p_preview.add_argument("--open-novnc", action="store_true", help="Also open the local Twinerd desktop viewer")
    p_preview.add_argument("--once", action="store_true", help="Print one terminal frame and disconnect")
    p_preview.add_argument("--refresh", type=float, default=1.0, help="Seconds between terminal frames (0.25 to 60)")

    p_tw_guide = tw_sub.add_parser("guide", help="Open tutorial step guide in Twinerd VM embedded browser + OSD")
    p_tw_guide.add_argument("target")
    p_tw_guide.add_argument("--vm", default="default")
    p_tw_guide.add_argument("--no-browser", action="store_true")
    p_tw_guide.add_argument("--kasm", action="store_true")
    p_tw_guide.add_argument("--educational", action="store_true")
    p_tw_guide.add_argument("--json", action="store_true")

    p_tw_demo = tw_sub.add_parser("demo", help="Observe VM, plan KVM actions via OQLLM Vision/POA, and run bounded AI KVM demo")
    p_tw_demo.add_argument("target")
    p_tw_demo.add_argument("--vm", default="default")
    p_tw_demo.add_argument("--connector", choices=("twinerd", "kvm"), default="twinerd")
    p_tw_demo.add_argument("--yes", action="store_true", help="Authorize guarded input control_acquire in VM")
    p_tw_demo.add_argument("--dry-run", action="store_true")
    p_tw_demo.add_argument("--grant", dest="grant_receipt", help="TellMesh tmrcpt1. grant receipt")
    p_tw_demo.add_argument("--no-llm", action="store_true")
    p_tw_demo.add_argument("--json", action="store_true")

    p_tw_clone = tw_sub.add_parser("clone-browser", help="Clone PC browser tabs/cookies to Twinerd VM + import passwords to Lockerless")
    p_tw_clone.add_argument("--browser", default="auto", choices=("auto", "firefox", "chrome", "chromium", "brave"))
    p_tw_clone.add_argument("--vm", default="cotutorial-vm")
    p_tw_clone.add_argument("--domains", default="", help="Comma-separated domains for --only filter")
    p_tw_clone.add_argument("--no-import-passwords", action="store_true")
    p_tw_clone.add_argument("--execute", action="store_true", help="Execute twinerd-browser-vault snapshot step")
    p_tw_clone.add_argument("--json", action="store_true")

    p_tw_relay = tw_sub.add_parser("secret-relay", help="Relay phone 2FA/OTP or extra password strictly via Lockerless single-use share (stdin/TTY only)")
    p_tw_relay.add_argument("--vm", default="default")
    p_tw_relay.add_argument("--kind", default="otp", choices=("otp", "password", "totp_secret", "api_key", "other"))
    p_tw_relay.add_argument("--origin", default="", help="Target origin URL (https://...)")
    p_tw_relay.add_argument("--ttl", type=int, default=90, help="Share TTL in seconds (15-300)")
    p_tw_relay.add_argument("--inject", default="cdp_then_clipboard", choices=("cdp_then_clipboard", "clipboard_only", "cdp_only"))
    p_tw_relay.add_argument("--from-stdin", action="store_true", help="Read secret from stdin instead of TTY prompt")
    p_tw_relay.add_argument("--dry-run", action="store_true")
    p_tw_relay.add_argument("--json", action="store_true")

    p_tw_seal = tw_sub.add_parser("seal-clipboard", help="Print or execute zero-exposure VM clipboard seal into Lockerless & wipe")
    p_tw_seal.add_argument("--vm", default="default")
    p_tw_seal.add_argument("--name", required=True, help="Lockerless entry name; `lockerless import --from browser` names entries after the origin domain, e.g. openrouter.ai")
    p_tw_seal.add_argument("--origin", required=True, help="Target origin URL (https://...)")
    p_tw_seal.add_argument("--field", default="api_key", choices=("api_key", "token", "password", "client_secret", "private_key", "totp_secret"))
    p_tw_seal.add_argument("--display", default=":101")
    p_tw_seal.add_argument("--execute", action="store_true", help="Read VM clipboard, execute lockerless put --value-stdin, and wipe clipboard")
    p_tw_seal.add_argument("--json", action="store_true")

    p_tw_env = tw_sub.add_parser(
        "env-to-lockerless", help="Plan moving the secrets of an env file into Lockerless; writes only with --apply"
    )
    p_tw_env.add_argument("env_file", help="Env file to read, for example .env")
    p_tw_env.add_argument("--host", default="", help="Origin each entry is bound to (https://service.example); defaults to LOCKERLESS_HOST")
    p_tw_env.add_argument("--map", action="append", default=[], metavar="KEY=ENTRY", help="Name one key's entry yourself; repeatable")
    p_tw_env.add_argument("--username", default="", help="Login name stored with a password entry")
    p_tw_env.add_argument("--apply", action="store_true", help="Write the planned entries; the default only plans")
    p_tw_env.add_argument("--json", action="store_true")

    p_tw_share = tw_sub.add_parser("share-service", help="Share OQLLM service via TellMesh to Codex/agents backed by Lockerless lease")
    p_tw_share.add_argument("--service", default="oqllm")
    p_tw_share.add_argument("--target", default="codex", help="Target AI tool (codex, opencode, aider, claude, shell)")
    p_tw_share.add_argument("--secret-name", default="", help="Lockerless entry to lease; defaults to the --origin hostname (e.g. openrouter.ai), which is how `lockerless import` names entries")
    p_tw_share.add_argument("--origin", default="https://openrouter.ai")
    p_tw_share.add_argument("--vm", default="default")
    p_tw_share.add_argument("--device-id", default="")
    p_tw_share.add_argument("--json", action="store_true")

    p_tw_zt = tw_sub.add_parser("zero-token-connect", help="Generate TellMesh -> Lockerless -> OQLLM zero-token URL & probe readiness")
    p_tw_zt.add_argument("--device-id", default="linux-711b")
    p_tw_zt.add_argument("--entry", default="tellmesh-oqllm-cli")
    p_tw_zt.add_argument("--group", default="twinerd")
    p_tw_zt.add_argument("--check", action="store_true", help="Probe PersonAuth, Lockerless metadata, and OQLLM Vault/models readiness")
    p_tw_zt.add_argument("--json", action="store_true")

    p_tw_inject = tw_sub.add_parser("vm-inject", help="Inside VM: open single-use Lockerless share from stdin & inject via CDP or auto-wiping clipboard")
    p_tw_inject.add_argument("--from-stdin", action="store_true", help="Read Lockerless share token from stdin")
    p_tw_inject.add_argument("--aes-key", default="", help="Optional base64 AES-GCM envelope key")
    p_tw_inject.add_argument("--expected-origin", default="")
    p_tw_inject.add_argument("--inject", default="cdp_then_clipboard", choices=("cdp_then_clipboard", "clipboard_only", "cdp_only"))
    p_tw_inject.add_argument("--ttl", type=int, default=20)
    p_tw_inject.add_argument("--display", default=":101")
    p_tw_inject.add_argument("--cdp-port", type=int, default=9222)
    p_tw_inject.add_argument("--dry-run", action="store_true")
    p_tw_inject.add_argument("--json", action="store_true")

    p_tw_ws = tw_sub.add_parser("workspace", help="Start loopback-only Split-Screen Co-Execution workspace server (127.0.0.1)")
    p_tw_ws.add_argument("--port", type=int, default=18442)
    p_tw_ws.add_argument("--vm", default="default")
    p_tw_ws.add_argument("--novnc-url", default="")
    p_tw_ws.add_argument("--form-only", action="store_true", help="Serve a standalone human input form (no VNC/chat)")
    p_tw_ws.add_argument("--form-title", default="Human input required")
    p_tw_ws.add_argument("--vault-name", default="human-input", help="Lockerless entry name for submitted data")
    p_tw_ws.add_argument("--form-origin", default="", help="Origin/service the value belongs to (https URL)")
    p_tw_ws.add_argument("--field", default="token", choices=["token", "password", "api_key", "client_secret", "private_key", "username"])
    p_tw_ws.add_argument("--kind", default="otp", choices=["otp", "password", "api_key", "token"], help="Form label/purpose")
    p_tw_ws.add_argument("--check", action="store_true", help="Verify server binding & CSRF initialization and exit")
    p_tw_ws.add_argument("--json", action="store_true")

    p_tw_launch = tw_sub.add_parser("launch-browser", help="Launch cloned VM Chrome with --remote-debugging-port for CDP control")
    p_tw_launch.add_argument("--vm", default="default")
    p_tw_launch.add_argument("--snapshot", default=None)
    p_tw_launch.add_argument("--template", default="", help="Optional template id to pre-select its first bang_links URL when --url is about:blank")
    p_tw_launch.add_argument("--url", default="about:blank")
    p_tw_launch.add_argument("--cdp-port", type=int, default=9222)
    p_tw_launch.add_argument("--cdp-host", default=None)
    p_tw_launch.add_argument("--cdp-proxy-url", default=None)
    p_tw_launch.add_argument("--display", default=None)
    p_tw_launch.add_argument("--execute", action="store_true")
    p_tw_launch.add_argument("--json", action="store_true")

    p_tw_share_tab = tw_sub.add_parser("share-tab", help="Share a browser tab session via Lockerless + TellMesh -> url.twinerd.com/s/<id>")
    p_tw_share_tab.add_argument("--browser", choices=("all", "firefox", "chrome", "chromium", "brave"), default="all")
    p_tw_share_tab.add_argument("--tab", type=int, default=None, help="1-based recent tab index (default: 1)")
    p_tw_share_tab.add_argument("--url", default="", help="Explicit HTTPS target URL instead of picking a tab")
    p_tw_share_tab.add_argument("--title", default="", help="Human-readable label for the shared session")
    p_tw_share_tab.add_argument("--scope", default="", help="wellmanifest/scope (domain/org/project[/workspace[/user]])")
    p_tw_share_tab.add_argument("--users", "--allow", dest="users", action="append", default=[], help="Allowed recipient email(s) or pa_... sub (repeatable or comma-separated)")
    p_tw_share_tab.add_argument("--access", choices=("view", "interactive"), default="view")
    p_tw_share_tab.add_argument("--open-mode", dest="open_mode", choices=("both", "twinerd", "url_twinerd"), default="both")
    p_tw_share_tab.add_argument("--ttl", type=int, default=3600, help="Share TTL in seconds (300..86400)")
    p_tw_share_tab.add_argument("--vm", default="default")
    p_tw_share_tab.add_argument("--novnc-url", default="")
    p_tw_share_tab.add_argument("--display", default="")
    p_tw_share_tab.add_argument("--device-id", default="")
    p_tw_share_tab.add_argument("--lockerless-entry", default="", help="Optional Lockerless entry name for cookie/sessionStorage bundle")
    p_tw_share_tab.add_argument("--no-store-session", action="store_true", help="Do not extract or store Firefox cookies/sessionStorage in Lockerless")
    p_tw_share_tab.add_argument("--acting-user", default="", help="Optional acting owner email for service-token calls")
    p_tw_share_tab.add_argument("--list", dest="list_shares", action="store_true", help="List existing TellMesh tab session shares")
    p_tw_share_tab.add_argument("--revoke", default="", help="Revoke an existing share_id (tbs_...)")
    p_tw_share_tab.add_argument("--dry-run", action="store_true")
    p_tw_share_tab.add_argument("--json", action="store_true")

    p_tw_tabs = tw_sub.add_parser("tabs", help="List recent host browser tabs with 1-based --tab indices for --executor twinerd")
    p_tw_tabs.add_argument("--browser", choices=("all", "firefox", "chrome", "chromium", "brave"), default="all")
    p_tw_tabs.add_argument("--limit", type=int, default=10, help="Maximum recent tabs to list (default: 10)")
    p_tw_tabs.add_argument("--match", default="", help="Optional case-insensitive host/title/URL substring filter")
    p_tw_tabs.add_argument("--json", action="store_true")

    p_query = sub.add_parser("query", help="Query cotutorial UriBus runs with the shared uribus SQL subset")
    p_query.add_argument("sql", nargs="?", default="select *", help="SQL subset (default: select *)")
    p_query.add_argument("--runs-dir", default="", help="Directory with *.uribus.jsonl (default: ~/.config/cotutorial/runs)")
    p_query.add_argument("--format", choices=("table", "json", "jsonl", "csv"), default="table")
    p_query.add_argument("--json", action="store_const", const="json", dest="format")
    p_query.add_argument("--jsonl", action="store_const", const="jsonl", dest="format")
    p_query.add_argument("--csv", action="store_const", const="csv", dest="format")
    p_query.add_argument("--engine", choices=("sqlite", "duckdb", "clickhouse"), default="sqlite")
    p_query.add_argument("--limit", type=int, default=None)
    p_query.add_argument("--sort", default=None, help="Field sort, e.g. -urt_at")
    p_query.add_argument("--run-id", default=None)
    p_query.add_argument("--kind", action="append", default=None)
    p_query.add_argument("--status", action="append", default=None)
    p_query.add_argument("--stage", default=None)
    p_query.add_argument("--source", default=None)
    p_query.add_argument("--ticket", default=None)
    p_query.add_argument("--repo", default=None)
    p_query.add_argument("--since", default=None, help="Start time (ISO or now() - interval 24 hour)")
    p_query.add_argument("--until", default=None, help="End time (ISO or now())")
    p_query.add_argument("--text", default=None, help="Free-text filter over the serialized record")
    p_query.add_argument("--tui", action="store_true", help="Open the live-tail TUI instead of printing a result")

    p_ctui = sub.add_parser("tui", help="Live-tail cotutorial UriBus runs in a terminal UI")
    p_ctui.add_argument("--runs-dir", default="")
    p_ctui.add_argument("--refresh", type=float, default=1.0)
    p_ctui.add_argument("--sort", default="-urt_at")
    p_ctui.add_argument("--group-by-run", action="store_true")
    p_ctui.add_argument("--export", default="cotutorial-export.jsonl")

    p_ana = sub.add_parser("analyze", help="Analyze a failing step or blocker via oqllm.com")
    p_ana.add_argument("target")
    p_ana.add_argument("--step", default="")
    p_ana.add_argument("--json", action="store_true")

    p_tpl = sub.add_parser("templates", help="List built-in operational tutorial templates")
    p_tpl.add_argument("--json", action="store_true")

    p_ask = sub.add_parser("ask", help="Match a PL/EN request to a tutorial template or API operation")
    p_ask.add_argument("query")
    p_ask.add_argument("--plan", action="store_true", help="Preview only. Skip package inspection, DNS, HTTP and vault calls.")
    p_ask.add_argument("--registry", metavar="PATH", help="Local repo/ApiFit registry JSON for catalog-routed NL preview.")
    p_ask.add_argument("--json", action="store_true")

    p_dec = sub.add_parser("decide", help="Run System One single-pass URI decision with Policy-DSL constraints (NUL-019/020)")
    p_dec.add_argument("query")
    p_dec.add_argument("--autonomy", choices=("suggest", "confirm", "auto"), default="confirm")
    p_dec.add_argument("--offline", action="store_true")
    p_dec.add_argument("--registry", metavar="PATH", help="Local repo/ApiFit registry JSON for catalog-routed NL preview.")
    p_dec.add_argument("--json", action="store_true")

    p_repo_reg = sub.add_parser("repo-registry", help="Generate a dynamic workspace ApiFit registry from Git repositories")
    p_repo_reg.add_argument("--root", action="append", default=None, metavar="DIR", help="Workspace root to scan (repeatable; default ~/github)")
    p_repo_reg.add_argument("--output", default=None, metavar="PATH", help="Registry JSON output path (default XDG cache)")
    p_repo_reg.add_argument("--ttl-seconds", type=int, default=300, help="ApiFit catalog TTL in seconds (0-300)")
    p_repo_reg.add_argument(
        "--include-dockuri-v1",
        action="store_true",
        default=None,
        help="Include read-only operations from operations/, profiles/, standard/, and src/dockuri.json (wellmanifest.dockuri/manifest/v1)",
    )
    p_repo_reg.add_argument(
        "--partitioned",
        action="store_true",
        help="Partition workspace into bounded ApiFit catalogs (<= 64 ops each) without bypassing MAX_OPERATIONS",
    )
    p_repo_reg.add_argument(
        "--max-operations-per-partition",
        type=int,
        default=64,
        help="Maximum operations per partition (1-64; cannot exceed ApiFit MAX_OPERATIONS)",
    )
    p_repo_reg.add_argument(
        "--domain-name",
        default="default",
        help="Stable domain label for partitioned registry output",
    )
    p_repo_reg.add_argument(
        "--markdown",
        action="store_true",
        help="Emit deterministic read-only Markdown summary (requires --partitioned)",
    )
    p_repo_reg.add_argument("--json", action="store_true")

    p_bn = sub.add_parser("bottleneck-report", help="Generate a read-only bottleneck report and optional two-window comparison (Atlas r6.56)")
    p_bn.add_argument("--input", required=True, metavar="PATH", help="JSON snapshot containing scope/window metadata and observed records")
    p_bn.add_argument("--compare-after", default=None, metavar="PATH", help="Second JSON snapshot to compare against --input over the same scope/release")
    p_bn.add_argument("--readback-receipts", action="append", default=[], metavar="PATH", help="Report readback receipts JSON file (repeatable)")
    p_bn.add_argument("--urg-gaps", action="append", default=[], metavar="PATH", help="URG criterion-gap audit JSON file (repeatable)")
    p_bn.add_argument("--urg-audits", action="append", default=[], metavar="PATH", help="URG evidence-file audit JSON file (repeatable)")
    p_bn.add_argument("--planfile-tasks", action="append", default=[], metavar="PATH", help="Planfile tasks JSON file (repeatable)")
    p_bn.add_argument("--after-readback-receipts", action="append", default=[], metavar="PATH", help="After-window report readback receipts JSON file (repeatable; requires --compare-after)")
    p_bn.add_argument("--after-urg-gaps", action="append", default=[], metavar="PATH", help="After-window URG criterion-gap audit JSON file (repeatable; requires --compare-after)")
    p_bn.add_argument("--after-urg-audits", action="append", default=[], metavar="PATH", help="After-window URG evidence-file audit JSON file (repeatable; requires --compare-after)")
    p_bn.add_argument("--after-planfile-tasks", action="append", default=[], metavar="PATH", help="After-window Planfile tasks JSON file (repeatable; requires --compare-after)")
    for prefix in ("--urg-", "--after-urg-"):
        p_bn.add_argument(prefix + "evidence-index", metavar="PATH",
                          help="Trusted JSON index for full URG audits in this window. Requires matching evidence files.")
        p_bn.add_argument(prefix + "evidence", action="append", default=[], metavar="PATH",
                          help="Verify bound criteria against these local JSON files and the index (repeatable).")
    p_bn.add_argument("--jsonl", action="store_true", help="Emit deterministic JSONL (single snapshot only)")
    p_bn.add_argument("--markdown", action="store_true", help="Emit deterministic read-only Markdown")
    p_bn.add_argument("--json", action="store_true", help="Emit JSON output")

    from cotutorial.wellman_gate_probe import register_wellman_gate_probe_parser

    p_wgp = sub.add_parser(
        "wellman-gate-probe",
        help="Plan or evaluate read-only Wellman isolated Git-fixture discrimination (Atlas r6.56/r6.57)",
    )
    register_wellman_gate_probe_parser(p_wgp)

    from cotutorial.runtime_parity import register_runtime_parity_parser

    p_rp = sub.add_parser(
        "runtime-parity",
        help="Compare CoTutorial source checkout against installed runtime read-only without mutating venv",
    )
    register_runtime_parity_parser(p_rp)

    p_receipt = sub.add_parser("receipt", help="Inspect a cotutorial.run-receipt/v1 evidence file")
    receipt_sub = p_receipt.add_subparsers(dest="receipt_command", required=True)
    p_receipt_verify = receipt_sub.add_parser(
        "verify", help="Re-derive a receipt's digest and structure without trusting its emitter"
    )
    p_receipt_verify.add_argument("path", help="Path to a cotutorial.run-receipt/v1 JSON file")
    p_receipt_verify.add_argument("--json", action="store_true", help="Emit the verification report as JSON")

    p_cat = sub.add_parser("catalog", help="Export Heyasa POA / nl-api-llm / A2A / MCP / GBNF / JSON-Schema catalog")
    p_cat.add_argument("--format", choices=("json", "poa", "nl-api", "menu", "gbnf", "a2a", "mcp", "json-schema", "federated", "help-md", "help-json"), default="poa")

    p_reg = sub.add_parser("registry", help="List, save, or run tutorials from PersonAuth user registry")
    reg_sub = p_reg.add_subparsers(dest="reg_command", required=True)
    p_reg_list = reg_sub.add_parser("list", help="List private/shared user registry tutorials")
    p_reg_list.add_argument("--visibility", choices=("all", "private", "shared"), default="all")
    p_reg_list.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_reg_list.add_argument("--json", action="store_true")

    p_reg_run = reg_sub.add_parser("run", help="Run a registry tutorial by id or URL")
    p_reg_run.add_argument("target")
    p_reg_run.add_argument("--yes", action="store_true")
    p_reg_run.add_argument("--dry-run", action="store_true")
    p_reg_run.add_argument("--human-done", action="store_true", help="Mark pending human boundary steps completed; the closed steps are listed on stderr")
    p_reg_run.add_argument("--human-step", dest="human_step", action="append", default=[], metavar="STEP_ID",
                           help="Acknowledge only the named human boundary step (repeatable); STEP_ID is a plan step id such as step-4-owner-approves-the-adoption")
    p_reg_run.add_argument("--receipt-out", dest="receipt_out", default=None, metavar="PATH",
                           help="Write a cotutorial.run-receipt/v1 evidence file for this run")
    p_reg_run.add_argument("--allow-shell-probes", dest="allow_shell_probes", action="store_true",
                           help="Allow OQL PROBE shell steps to execute (default: fail closed)")
    p_reg_run.add_argument("--cmd", dest="cmd", action="append", default=[], metavar="COMMAND|STEP_ID=COMMAND",
                           help="Exact step command to allow (repeatable); STEP_ID=COMMAND binds one step")
    p_reg_run.add_argument("--probe", dest="probe", action="append", default=[], metavar="STEP_ID=JSON",
                           help="Supply a read-step probe at run time (repeatable)")
    p_reg_run.add_argument("--grant", dest="grant_receipt", default=None)
    p_reg_run.add_argument("--executor", choices=("standard", "auto", "shell", "uribus", "twinerd", "surface"), default="standard")
    p_reg_run.add_argument("--surface", choices=("auto", "tui", "gui", "vui"), default="auto",
                           help="Restrict or target TUI, GUI, or VUI surface for --executor surface")
    p_reg_run.add_argument("--env", choices=("local", "twinerd", "kasm", "willmux", "docker", "ssh"), default="local",
                           help="Target execution environment for --executor surface (default: local)")
    p_reg_run.add_argument("--env-target", dest="env_target", default=None,
                           help="Environment target binding (Twinerd target id, Docker container, or SSH [user@]host)")
    p_reg_run.add_argument("--command-timeout", dest="command_timeout", type=_positive_command_timeout, default=30,
                           help="Per-command timeout in seconds for --executor shell (default: 30)")
    p_reg_run.add_argument("--max-workers", dest="max_workers", type=int, default=None,
                           help="Max parallel workers for independent machine steps within a wave (default: 1 or COTUTORIAL_MAX_WORKERS)")
    p_reg_run.add_argument("--uribus-log", default="", help="Append UriBus JSONL trace for the uribus and surface executors")
    p_reg_run.add_argument("--urtlog-state", default="", help="Optional UrtLogStore state directory")
    p_reg_run.add_argument("--tab-url", dest="tab_url", default=None, help="Bind --executor twinerd strictly to this browser tab URL")
    p_reg_run.add_argument("--tab", dest="tab_index", type=int, default=None, help="Bind --executor twinerd to Nth recent host browser tab")
    p_reg_run.add_argument("--tab-match", dest="tab_match", default=None, help="Bind --executor twinerd to the recent host browser tab matching this host/title/URL substring")
    p_reg_run.add_argument("--browser", choices=("auto", "firefox", "chrome", "chromium", "brave"), default="auto")
    p_reg_run.add_argument("--novnc-url", dest="novnc_url", default=None, help="Target noVNC URL for --executor twinerd")
    p_reg_run.add_argument("--no-transfer-session", dest="no_transfer_session", action="store_true")
    p_reg_run.add_argument("--share-twinerd", dest="share_twinerd", action="store_true",
                           help="Create and display a live TellMesh https://share.twinerd.com/s/<id> browser/noVNC link")
    p_reg_run.add_argument("--share-scope", dest="share_scope", default="",
                           help="Optional wellmanifest/scope URI for --share-twinerd (default: scope://<host>/cotutorial/live)")
    p_reg_run.add_argument("--share-users", dest="share_users", default="",
                           help="Comma-separated allowed users/emails for --share-twinerd (default: logged-in PersonAuth email)")
    p_reg_run.add_argument("--share-access", dest="share_access", choices=("view", "interactive"), default="view",
                           help="Access mode for --share-twinerd (default: view)")
    p_reg_run.add_argument("--vm", default="default")
    _browser_connector(p_reg_run)
    p_reg_run.add_argument("--cdp-port", type=int, help="Attach curllm to an existing Chromium tab via this local port")
    p_reg_run.add_argument("--save-portal", action="store_true")
    p_reg_run.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_reg_run.add_argument("-g", "--graph", action="store_true", help="Show split-screen view (60%% logs | 40%% live DAG route, forks & active step)")
    p_reg_run.add_argument("--gui-mode", dest="gui_mode", choices=("auto", "semantic", "ocr", "pixels", "wireframe", "html", "desktop"), default=None,
                           help="GUI preview mode inside -g: auto/semantic DOM+OCR, html browser, desktop VM, ocr, pixels mosaic, or wireframe")
    p_reg_run.add_argument("--theme", choices=("auto", "full-color", "256-color", "ansi16", "high-contrast", "bw"), default="auto",
                           help="Terminal color theme for -g / GUI screen output")
    p_reg_run.add_argument("--x-split", dest="x_split", type=float, default=None, help="Left/right split ratio (0.15-0.85, enables ◉ handle)")
    p_reg_run.add_argument("--y-split", dest="y_split", type=float, default=0.50, help="Top/bottom right-pane split ratio (0.15-0.85)")
    p_reg_run.add_argument("--ascii-html-out", dest="ascii_html_out", default=None, metavar="PATH",
                           help="Export interactive HTML/CSS ASCII web browser snapshot to PATH")
    p_reg_run.add_argument("--heyasa-state-out", dest="heyasa_state_out", default=None, metavar="PATH",
                           help="Export willcore.workspace-state/v1 JSON for Heyasa shellmux --state-file")
    p_reg_run.add_argument("--json", action="store_true")

    p_reg_save = reg_sub.add_parser("save", help="Save a tutorial into PersonAuth user registry")
    p_reg_save.add_argument("--id", required=True)
    p_reg_save.add_argument("--title", required=True)
    p_reg_save.add_argument("--summary", default="")
    p_reg_save.add_argument("--cmd", action="append", default=[], help="Repeatable shell/URL step command")
    p_reg_save.add_argument("--action", action="append", default=[],
                            help="Repeatable JSON CDP/KVM action for --executor twinerd (encoded as twinerd-action)")
    p_reg_save.add_argument("--tutorial-file", dest="tutorial_file", default=None,
                            help="Load steps/actions from a cotutorial.tutorial/v1 JSON file")
    p_reg_save.add_argument("--tab-url", dest="tab_url", default=None,
                            help="Bind saved Twinerd scenario to this URL (adds initial navigate when needed)")
    p_reg_save.add_argument("--expect-exit", dest="expect_exit", type=int, default=None,
                            help="Exit code the saved command(s) must return (default 0; use 2 when a step pauses on a human gate)")
    p_reg_save.add_argument("--visibility", choices=("private", "shared"), default="private")
    p_reg_save.add_argument("--scope", default="")
    p_reg_save.add_argument("--category", default="custom")
    p_reg_save.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_reg_save.add_argument("--json", action="store_true")

    p_mcp = sub.add_parser("mcp", help="Run stdio JSON-RPC 2.0 MCP server")
    p_mcp.add_argument("--local", action="store_true", help="Expose planning, local package checks and the public Heyasa² status check")
    p_mcp.add_argument("--registry", metavar="PATH", help="Local repo/ApiFit registry JSON used as the MCP ask catalog.")

    p_eco = sub.add_parser("ecosystem", help="Inspect dockuri, taskand, paxlet, and subactor integration readiness")
    eco_sub = p_eco.add_subparsers(dest="eco_command", required=True)
    p_eco_st = eco_sub.add_parser("status", help="Show local dockuri/taskand/paxlet/subactor integration status")
    p_eco_st.add_argument("--workspace", default="", help="Optional cotutorial repository path")
    p_eco_st.add_argument("--json", action="store_true")
    p_eco_procs = eco_sub.add_parser("procedures", help="List dockuri.json proc:// routes exposed by cotutorial")
    p_eco_procs.add_argument("--query", default="")
    p_eco_procs.add_argument("--workspace", default="")
    p_eco_procs.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Check native .so artifacts, PersonAuth, OQLLM, Lockerless, and Twinerd readiness")
    p_doc.add_argument("--json", action="store_true")

    p_access = sub.add_parser("access", help="Search Vault & SSH credentials table via lockerless find")
    p_access.add_argument("query", nargs="*", default=[], help="Search keywords (entry name, host, origin)")
    p_access.add_argument("--markdown", action="store_true")
    p_access.add_argument("--table", action="store_true")
    p_access.add_argument("--json", action="store_true")
    p_access.add_argument("--select", type=int, default=None)
    p_access.add_argument("--ssh-authorize", action="store_true")

    p_surf = sub.add_parser("surfaces", help="Discover TUI, GUI, and VUI surface backends across local/twinerd/kasm/willmux/docker/ssh")
    p_surf.add_argument("--env", choices=("all", "local", "twinerd", "kasm", "willmux", "docker", "ssh"), default="all")
    p_surf.add_argument("--target", default="default")
    p_surf.add_argument("--json", action="store_true")

    from cotutorial.queue_cli import configure_queue_parser

    p_queue = sub.add_parser(
        "queue",
        help="Manage continuous unbounded multi-queue tickets and live operational tasks",
    )
    configure_queue_parser(p_queue, command_dest="queue_command")

    return parser


def _unused_allowlist_entries(tut, allowed) -> List[str]:
    """Return `--cmd` entries that match no declared step command.

    A typo in an allowlist entry is invisible today: the step simply keeps waiting and the
    operator believes it authorised something. The split matches the executor's own parser
    (`_parse_command_allowlist`), so a `STEP=CMD` binding with an unknown step id is reported
    too.
    """
    from cotutorial.runner import _declared_step_commands, _parse_command_allowlist

    declared = {entry["command"] for step in tut.steps for entry in _declared_step_commands(step)}
    step_ids = {step.id for step in tut.steps}
    global_allowed, per_step = _parse_command_allowlist(tuple(allowed or ()))
    unused = [command for command in global_allowed if command not in declared]
    unused.extend(f"{step_id}={command}" for step_id, commands in per_step.items()
                  if step_id not in step_ids for command in commands)
    return unused


def _registry_invocation_hint(target: str, tut, args) -> str:
    """Return the invocation that actually runs a saved registry task, flags included."""
    from cotutorial.runner import _declared_step_commands
    from cotutorial.twinerd_executor import infer_tutorial_tab_url, parse_twinerd_step_actions

    tw_actions = [a for step in tut.steps for a in parse_twinerd_step_actions(step)]
    if tw_actions or getattr(args, "executor", "standard") == "twinerd":
        tab_hint = getattr(args, "tab_url", None) or infer_tutorial_tab_url(tut.steps)
        extra = ""
        if getattr(args, "tab_match", None):
            extra += f" --tab-match {shlex.quote(str(args.tab_match))}"
        elif tab_hint:
            extra += f" --tab-url {shlex.quote(tab_hint)}"
        if getattr(args, "novnc_url", None):
            extra += f" --novnc-url {shlex.quote(str(args.novnc_url))}"
        if any(step.actor == "human" for step in tut.steps):
            extra += " --human-done"
        if getattr(args, "allow_shell_probes", False):
            extra += " --allow-shell-probes"
        if getattr(args, "share_twinerd", False):
            extra += " --share-twinerd"
        if getattr(args, "graph", False):
            extra += " -g"
        if getattr(args, "gui_mode", None):
            extra += f" --gui-mode {shlex.quote(str(args.gui_mode))}"
        if getattr(args, "theme", "auto") != "auto":
            extra += f" --theme {shlex.quote(str(args.theme))}"
        return f"!cotutorial registry run {target} --executor twinerd{extra} --yes"

    commands = [entry["command"] for step in tut.steps for entry in _declared_step_commands(step)]
    if not commands:
        return f"!cotutorial registry run {target} --executor standard"
    # shlex.quote: a command holding quotes, `$` or backticks must paste back as one argument.
    flags = " ".join(f"--cmd {shlex.quote(command)}" for command in commands)
    if any(step.actor == "human" for step in tut.steps):
        flags += " --human-done"
    if getattr(args, "allow_shell_probes", False):
        flags += " --allow-shell-probes"
    return f"!cotutorial registry run {target} --executor shell --yes {flags}"


def _parse_share_users(raw: Any) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(u.strip() for u in str(raw).split(",") if u.strip())


def _collect_twinerd_live_links(
    run: Any,
    *,
    gui_state: Optional[Dict[str, Any]] = None,
    executor: str = "",
    share_requested: bool = False,
) -> List[str]:
    """Collect clickable share.twinerd.com, url.twinerd.com, and local noVNC links for Twinerd runs."""
    g = dict(gui_state or {})
    share_url = str(g.get("share_url") or "")
    url_twinerd = str(g.get("url_twinerd") or "")
    novnc_url = str(g.get("novnc_url") or "")
    share_error = str(g.get("share_error") or "")

    saw_twinerd = bool(executor == "twinerd" or novnc_url or share_url)
    for rec in (getattr(run, "step_results", None) or {}).values():
        if not isinstance(rec, dict):
            continue
        if rec.get("executor") == "twinerd" or rec.get("display") or rec.get("novnc_url"):
            saw_twinerd = True
        if not share_url and rec.get("share_twinerd"):
            share_url = str(rec["share_twinerd"])
        if not url_twinerd and rec.get("url_twinerd"):
            url_twinerd = str(rec["url_twinerd"])
        if not novnc_url and (rec.get("novnc_url") or rec.get("vm_novnc_url")):
            novnc_url = str(rec.get("novnc_url") or rec.get("vm_novnc_url"))
        if not share_error and rec.get("share_error"):
            share_error = str(rec["share_error"])

    lines: List[str] = []
    if share_url:
        lines.append(f"share.twinerd.com: !{share_url}")
    if url_twinerd:
        lines.append(f"url.twinerd.com:   !{url_twinerd}")
    if novnc_url:
        lines.append(f"Twinerd noVNC:     !{novnc_url}")
    if share_error:
        lines.append(f"note: TellMesh share unavailable: {redact_secrets(share_error)}")
    elif saw_twinerd and not share_requested and not share_url:
        lines.append("Tip: pass --share-twinerd to mint a TellMesh share link on https://share.twinerd.com/s/<id>.")
    return lines


def _run_with_browser(args: argparse.Namespace, target: str, **kwargs: Any) -> Any:
    if kwargs.get("executor") == "surface" and args.uribus_log:
        kwargs["surface_uribus_log"] = Path(args.uribus_log)
    if args.connector != "curllm" or args.dry_run or not args.yes:
        return run_tutorial(target, **kwargs)

    from cotutorial.curllm_bridge import browser_session, open_viewer, with_preview

    port = args.cdp_port
    with browser_session(tab_url=args.tab_url, port=port, vm=args.vm,
                         target_id=args.cdp_target_id, novnc_url=args.novnc_url) as session:
        kwargs.update(twinerd_session=session, transfer_session=False, cdp_port=port or 0)
        session.premium_domain = args.premium_access
        if args.open_novnc:
            open_viewer(session)
        if kwargs.get("on_step_event"):
            kwargs["on_step_event"] = with_preview(session.curllm_tab, kwargs["on_step_event"])
        tut, run = run_tutorial(target, **kwargs)
        gate = args.wait_for_human
        if gate and run.overall_status == "awaiting_human":
            pending = [key for key, result in run.step_results.items()
                       if result.get("status") not in ("passed", "completed", "skipped")]
            manual = any(s.id == gate and s.actor == "human" and not s.human_input for s in tut.steps)
            if (manual and pending == [gate]
                    and run.step_results[gate].get("status") == "awaiting_human"):
                print(f"Complete {gate!r} in Twinerd. Never type credentials here. "
                      "Type done to acknowledge this step, or Enter to pause.", file=sys.stderr)
                try:
                    confirmed = input().strip() == "done"
                except (EOFError, KeyboardInterrupt):
                    confirmed = False
                if confirmed:
                    from cotutorial.runner import load_run

                    saved, previous = load_run(run.run_id)
                    if (saved.to_dict() != tut.to_dict() or previous.run_id != run.run_id
                            or previous.step_results != run.step_results):
                        raise AttachError("Saved run changed while waiting for the operator")
                    kwargs.update(resume_run_id=run.run_id, human_steps=(gate,))
                    return run_tutorial(target, **kwargs)
        return tut, run


def _ask_cutover(args: argparse.Namespace) -> int | None:
    """Keep ambiguous registrar prompts out of generic URI ranking."""

    if getattr(args, "registry", None):
        return None
    from cotutorial.curllm_bridge import cutover_request, run_cutover

    request = cutover_request(args.query)
    if request is None:
        return None
    plan_only = args.command == "decide" or args.plan
    if plan_only:
        from cotutorial.ask import plan
        report = plan(args.query)
    else:
        report = run_cutover(request, plan_only=False)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        messages = {
            "clarify": "Podaj jedną domenę .pl, premium.pl i adres Pleska. Określ, czy wystawić TLS dla domeny i www.",
            "negated": "Polecenie zawiera zakaz. Nie wykonano operacji.",
            "plan": "Plan lokalny. Nie uruchomiono operacji.",
            "profile_required": "Brak profilu Pleska dns-cutover.json lub profil nie pasuje do polecenia.",
            "grant_required": "Wymagana jest ważna zgoda TellMesh dla wskazanego URI.",
            "dns_timeout": "Trzy próby odczytu DNS nie powiodły się. Przerwano weryfikację.",
            "dns_pending": "Trwa publikacja delegacji. Ponów polecenie, aby sprawdzić postęp.",
            "propagation_pending": "Delegacja i TLS są poprawne. Część odpowiedzi DNS wciąż się różni lub jest niedostępna.",
            "https_pending": "Certyfikat jest zaufany. Publiczny HTTPS nie został jeszcze potwierdzony.",
            "tls_pending": "Oczekiwanie na weryfikację TLS. Ponów polecenie, aby sprawdzić postęp.",
            "verified": "Potwierdzono DNS, certyfikat i odpowiedź HTTPS dla domeny i www.",
            "dns_verified": "Potwierdzono delegację i glue. Zakres obejmował tylko DNS.",
            "reconcile": "Sprawdź poprzednią próbę. Zapis nie zostanie powtórzony.",
        }
        print(messages.get(report["state"], report["state"]))
        if report["slots"]:
            print(" → ".join(report["steps"]))
            print(report["selected_uri"])
            for server, answers in report.get("public_dns", {}).items():
                print(
                    server,
                    " · ".join(f"{host} {status}" for host, status in answers.items()),
                )
    if report["state"] in {"plan", "negated", "verified", "dns_verified"}:
        return 0
    return (
        1
        if report["state"]
        in {"dns_pending", "tls_pending", "https_pending", "propagation_pending"}
        else 2
    )


def main(argv: Optional[List[str]] = None) -> int:
    try:
        return _main(argv)
    except (TutorialNotFoundError, AttachError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _normalize_dash_values(values: Optional[List[str]]) -> Optional[List[str]]:
    """Accept ``--sort -urt_at`` while argparse would read it as an option."""
    if values is None:
        return None
    normalized: List[str] = []
    index = 0
    while index < len(values):
        token = values[index]
        if token == "--sort" and index + 1 < len(values) and values[index + 1].startswith("-"):
            normalized.append(f"--sort={values[index + 1]}")
            index += 2
            continue
        normalized.append(token)
        index += 1
    return normalized


def _emit_tui_exports(
    args: argparse.Namespace,
    tut: Any,
    run: Any = None,
    *,
    gui_state: Optional[Dict[str, Any]] = None,
) -> tuple[List[str], Dict[str, str]]:
    lines: List[str] = []
    paths: Dict[str, str] = {}
    html_out = getattr(args, "ascii_html_out", None)
    if html_out:
        written = _graph_view().export_ascii_html_snapshot(
            tut,
            run,
            out_path=html_out,
            gui_state=gui_state,
            theme=str(getattr(args, "theme", "full-color") or "full-color"),
        )
        paths["ascii_html"] = str(written)
        lines.append(f"ASCII HTML preview exported: {written}")
    heyasa_out = getattr(args, "heyasa_state_out", None)
    if heyasa_out:
        written = _graph_view().export_heyasa_workspace_state(
            out_path=heyasa_out,
            color_mode=str(getattr(args, "theme", "full-color") or "full-color"),
            x_split=getattr(args, "x_split", None),
            y_split=float(getattr(args, "y_split", 0.50) or 0.50),
        )
        paths["heyasa_state"] = str(written)
        lines.append(f"Heyasa workspace state exported: {written}")
    return lines, paths


def _read_oql_input(args: argparse.Namespace, path: Path) -> tuple[str, MarkdownOqlBlock | None]:
    if not args.markdown:
        if args.block:
            raise ValueError("--block requires --markdown")
        if path.suffix.lower() in {".md", ".markdown", ".mdown", ".mkd", ".mdx"}:
            raise ValueError("Markdown input requires from-oql --markdown")
        if path.suffix.lower() != ".oql":
            raise ValueError("Expected an .oql scenario or explicit --markdown input")
        return path.read_text(encoding="utf-8"), None

    if args.explain or args.twinerd_guide or args.twinerd_demo or args.uribus_out or args.urtlog_state:
        raise ValueError("--markdown is compile-only. OQLLM, Twinerd, UriBus export and UrtLog are unavailable")
    if args.block and len(args.block) != 1:
        raise ValueError("Specify --block only once")
    if args.output and Path(args.output).exists() and path.samefile(args.output):
        raise ValueError("--output must not overwrite the source Markdown")
    block = select_oql_block(path.read_bytes().decode("utf-8"), args.block[0] if args.block else None)
    return block.source, block


def _handle_from_oql(args: argparse.Namespace) -> int:
    src_path = Path(args.oql_file)
    if not src_path.is_file():
        print(f"OQL file not found: {src_path}", file=sys.stderr)
        return 2
    block = None
    try:
        src_text, block = _read_oql_input(args, src_path)
        tut = oql_to_tutorial(
            src_text,
            scenario_id=args.scenario_id or None,
            source_path=str(src_path),
            connect_url=args.connect_url or None,
            lang=args.lang,
            explain_via_oqllm=bool(args.explain),
            include_twinerd_probe=not args.no_vm_probe,
            strict=block is not None,
        )
        tut, uribus_meta = handle_from_oql_uribus(
            tut,
            src_text,
            scenario_id=args.scenario_id or None,
            uribus_out=args.uribus_out,
            urtlog_state=args.urtlog_state,
        )
        if block is not None:
            gate = uribus_meta.get("urirun_gate")
            if not isinstance(gate, dict) or gate.get("accepted") is not True:
                raise ValueError("URI action validation rejected the selected OQL plan")
            tut.source_provenance = block.provenance()
            # The normal CLI envelope can propose an automatic next intent.
            # Markdown exports only the validated tutorial, including its provenance.
            uribus_meta = {}
        if args.output:
            Path(args.output).write_text(json.dumps(tut.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        location = str(src_path)
        if block is not None and not isinstance(exc, OSError):
            line = block.start_line + exc.line - 1 if isinstance(exc, OqlSyntaxError) else block.start_line
            location += f":{line} (OQL block {block.block_id})"
        print(f"from-oql: {location}: {exc}", file=sys.stderr)
        return 2

    tw_res = None
    if args.twinerd_demo:
        tw_res = run_twinerd_demo(tut, target_id=args.vm, dry_run=bool(args.dry_run), use_llm=bool(args.explain))
    elif args.twinerd_guide:
        tw_res = run_twinerd_guide(tut, target_id=args.vm)
    if args.json:
        payload = {**tut.to_dict(), **uribus_meta} if tw_res is None else {"tutorial": tut.to_dict(), "twinerd": tw_res, **uribus_meta}
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(render_tutorial_markdown(tut.to_dict()))
        if tw_res is not None:
            print(f"Twinerd [{tw_res.get('status')}] planned_actions={len(tw_res.get('planned_actions') or [])} frame_b64={tw_res.get('captured_frame_bytes', 0)}")
    return 0


def _main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(_normalize_dash_values(argv))

    connector = getattr(args, "connector", None)
    if getattr(args, "premium_access", None) is not None and (
            connector != "curllm" or not args.yes or args.dry_run
            or args.wait_for_human or args.human_done or args.human_step
            or args.tab_url != "https://premium.pl"):
        parser.error("--premium-access requires --connector curllm --yes --tab-url https://premium.pl without manual acknowledgements")
    if getattr(args, "wait_for_human", None) and (
            connector != "curllm" or not args.yes or args.dry_run or args.human_done
            or args.human_step or not sys.stdin.isatty()):
        parser.error("--wait-for-human requires interactive --connector curllm --yes without other acknowledgements")
    if connector == "curllm" or getattr(args, "tw_command", None) == "preview":
        if args.cdp_target_id and args.cdp_port is None:
            parser.error("--cdp-target-id requires --cdp-port")
        if args.cdp_port is not None and not 1 <= args.cdp_port <= 65535:
            parser.error("--cdp-port must be between 1 and 65535")
        browser = getattr(args, "browser", "auto")
        if browser != "auto" and (browser == "firefox") != (args.cdp_port is None):
            parser.error("Use --browser firefox without a port, or a Chromium browser with --cdp-port")
    elif connector is not None and getattr(args, "cdp_port", None) is None:
        args.cdp_port = 9222 if args.command == "run" else 0
    if connector == "curllm":
        if args.executor != "twinerd" or not args.tab_url or args.tab_index is not None or args.tab_match:
            parser.error("--connector curllm requires --executor twinerd and a single --tab-url")
        if (getattr(args, "twinerd", False) or args.share_twinerd
                or os.environ.get("COTUTORIAL_SHARE_TWINERD") == "1"):
            parser.error("curllm attaches locally and cannot launch a demo or share an existing session")
    elif getattr(args, "tw_command", None) != "preview" and (
        getattr(args, "cdp_target_id", None) or getattr(args, "open_novnc", False)
    ):
        parser.error("--cdp-target-id and --open-novnc require --connector curllm")

    if args.version:
        print(format_version_output())
        return 0
    if not args.command:
        parser.print_help()
        return 0

    if args.command == "google-scan":
        from cotutorial.google_pay_scan import run
        return run(args)

    if args.command == "login":
        flow = start_device_flow(issuer=args.issuer, client_id=args.client_id)
        print(f"Code: {flow.get('user_code')}")
        print(f"!{flow.get('verification_uri_complete') or flow.get('verification_uri')}")
        if args.no_poll:
            print(json.dumps(flow, indent=2))
            return 0
        info = poll_device_token(
            str(flow["device_code"]), issuer=args.issuer, client_id=args.client_id,
            interval=int(flow.get("interval") or 5), expires_in=int(flow.get("expires_in") or 600),
        )
        print(f"Signed in as {info.get('email')} ({info.get('principal')})")
        return 0

    if args.command == "logout":
        print("Logged out." if logout() else "No stored credentials found.")
        return 0

    if args.command == "whoami":
        creds = load_credentials()
        if not creds or not creds.get("access_token"):
            print("Not signed in. Run: cotutorial login", file=sys.stderr)
            return 1
        info = verify_userinfo(str(creds["access_token"]), issuer=str(creds.get("issuer") or DEFAULT_ISSUER), expected_client_id=str(creds.get("client_id") or DEFAULT_CLIENT_ID))
        print(json.dumps(info, indent=2))
        return 0

    if args.command == "generate":
        transcript = Path(args.transcript_file).read_text(encoding="utf-8") if args.transcript_file else ""
        problem = args.problem or ("Analyze transcript" if transcript else "")
        if not problem and not args.template:
            print("Provide a problem string or --template", file=sys.stderr)
            return 2
        if args.require_oqllm and args.no_llm:
            print("--require-oqllm conflicts with --no-llm", file=sys.stderr)
            return 2
        try:
            tut = generate_tutorial(problem, template_id=args.template, transcript=transcript, lang=args.lang,
                                    use_llm=not args.no_llm, require_llm=args.require_oqllm)
        except OqllmGenerationError as exc:
            print(json.dumps({"error": str(exc), "details": exc.details}, ensure_ascii=False), file=sys.stderr)
            return 2
        print(json.dumps(tut.to_dict(), indent=2, ensure_ascii=False) if args.format == "json" else render_tutorial_markdown(tut.to_dict()), end="")
        return 0

    if args.command == "plan":
        tut, waves = plan_tutorial(args.target)
        if args.to_taskand:
            print(json.dumps(tutorial_to_taskand_dag(tut), indent=2, ensure_ascii=False))
            return 0
        emit_meta = None
        if args.emit_uribus:
            emit_meta = emit_tutorial_uribus_jsonl(tut, Path(args.emit_uribus), mode=args.uribus_mode)
        export_lines, export_paths = _emit_tui_exports(args, tut)
        if args.json:
            payload = {"tutorial": tut.to_dict(), "waves": waves}
            if emit_meta is not None:
                payload["uribus_emit"] = emit_meta
            if export_paths:
                payload["tui_exports"] = export_paths
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        elif getattr(args, "graph", False):
            extra: List[str] = []
            if emit_meta is not None:
                extra.append(f"UriBus JSONL emitted ({emit_meta['mode']}): {emit_meta['path']} ({emit_meta['event_count']} events)")
            extra.extend(export_lines)
            print(_graph_view().format_plan_graph(
                tut, waves, extra_log_lines=(extra or None),
                color_mode=getattr(args, "theme", "auto"),
                x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
            ))
        else:
            print(f"Tutorial: {tut.id} (plan_hash=sha256:{tut.plan_hash})")
            for w in waves:
                print(f"  wave {w['wave']}: [{w['actor']:<7}] {w['id']} -> {w['next_state']}")
            if emit_meta is not None:
                print(f"UriBus JSONL emitted ({emit_meta['mode']}): {emit_meta['path']} ({emit_meta['event_count']} events)")
            for line in export_lines:
                print(line)
        return 0

    if args.command == "route":
        tut, _waves = plan_tutorial(args.target)
        res = select_tutorial_executor(
            tut,
            env=getattr(args, "env", "auto"),
            tab_url=getattr(args, "tab_url", None),
            novnc_url=getattr(args, "novnc_url", None),
            use_twinerd_tui=not bool(getattr(args, "no_twinerd_tui", False)),
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Tutorial: {tut.id} | recommended_executor={res['recommended_executor']} | backend={res['router_backend']} | env={res['resolved_env']}")
            for dec in res["decisions"]:
                gate = " [HUMAN_GATE]" if dec.get("human_gate_required") else ""
                print(f"  - {dec['step_id']}: exec={dec['executor']} adapter={dec['selected_adapter']} priv={dec['privilege_used']}{gate}")
        return 0

    if args.command == "verify":
        if args.vars:
            rendered = render_tutorial_vars(plan_tutorial(args.target)[0], parse_var_entries(args.vars))
            with _rendered_tutorial_file(rendered) as rendered_path:
                tut, run = verify_tutorial(
                    str(rendered_path), allow_shell_probes=args.allow_shell_probes,
                    from_markdown=is_local_markdown_scenario(args.target),
                )
        else:
            tut, run = verify_tutorial(args.target, allow_shell_probes=args.allow_shell_probes)
        if args.json:
            print(json.dumps({"tutorial": tut.to_dict(), "run": run.to_dict()}, indent=2, ensure_ascii=False))
        elif getattr(args, "graph", False):
            print(_graph_view().format_run_report_graph(
                tut, run,
                color_mode=getattr(args, "theme", "auto"),
                x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
            ))
        else:
            print(format_run_report(tut, run))
        return _run_exit_code(run.overall_status, dry_run=bool(getattr(args, "dry_run", False)))

    if args.command == "run":
        if not args.target and not args.resume_run_id:
            print("Provide tutorial target or --resume <run_id>", file=sys.stderr)
            return 2
        if args.resume_run_id:
            refuse_markdown_resume(args.resume_run_id)
        else:
            refuse_markdown_run(args.target)
        contract_eval: Optional[Dict[str, Any]] = None
        if args.contract or args.contract_mandate:
            try:
                tut_for_gate = (
                    load_run(args.resume_run_id)[0]
                    if args.resume_run_id
                    else plan_tutorial(args.target)[0]
                )
                if not args.resume_run_id and args.vars:
                    tut_for_gate = render_tutorial_vars(tut_for_gate, parse_var_entries(args.vars))
                mandate, c_status, exp_digest, calls_used, mut_used = load_contract_mandate(
                    contract_id=args.contract,
                    mandate_path=args.contract_mandate,
                    uribus_url=args.uribus_url,
                )
                hmac_secret = os.environ.get("OQLLM_TELLMESH_RECEIPT_SECRET", "").strip() or lease_tellmesh_grant_hmac() or None
                enforcer = ContractEnforcer(
                    mandate,
                    status=c_status,
                    expected_digest=exp_digest,
                    calls_used=calls_used,
                    mutations_used=mut_used,
                )
                contract_eval = enforcer.evaluate_tutorial(
                    tut_for_gate,
                    actor=args.contract_actor,
                    receipt_token=args.grant_receipt,
                    hmac_secret=hmac_secret,
                    require_hmac=bool(hmac_secret),
                )
            except (ContractEnforcerError, TutorialNotFoundError, FileNotFoundError, ValueError) as exc:
                err_msg = redact_secrets(str(exc))
                if args.json:
                    print(json.dumps({"ok": False, "error": err_msg}, indent=2, ensure_ascii=False))
                else:
                    print(f"Contract gate error: {err_msg}", file=sys.stderr)
                return 1
            if not contract_eval["allowed"]:
                blocking = contract_eval.get("blocking_step") or {}
                if args.json:
                    print(json.dumps({"contract_evaluation": contract_eval}, indent=2, ensure_ascii=False))
                else:
                    print(
                        f"Contract gate blocked ({contract_eval['verdict']}): "
                        f"{blocking.get('code')} step={blocking.get('step_id')} — {blocking.get('reason')}",
                        file=sys.stderr,
                    )
                    if contract_eval.get("tellmesh_url"):
                        print(f"!{contract_eval['tellmesh_url']}")
                return 2 if contract_eval["verdict"] == "awaiting_human" else 1
        if args.executor == "uribus":
            tut_obj = None if args.resume_run_id else plan_tutorial(args.target)[0]
            if tut_obj is not None and args.vars:
                tut_obj = render_tutorial_vars(tut_obj, parse_var_entries(args.vars))
            log_path = Path(args.uribus_log) if args.uribus_log else (Path.home() / ".config" / "cotutorial" / "runs" / f"{args.resume_run_id or args.target}.uribus.jsonl")
            use_graph = bool(getattr(args, "graph", False) and not args.json)
            live_renderer = _graph_view().SplitGraphLiveRenderer(
                stream=sys.stdout,
                gui_enabled=(args.executor == "twinerd" or bool(getattr(args, "twinerd", False))),
                gui_mode=getattr(args, "gui_mode", None),
                color_mode=getattr(args, "theme", "auto"),
                x_split=getattr(args, "x_split", None),
                y_split=getattr(args, "y_split", 0.50),
            ) if use_graph else None
            tut, run, uribus_summary = execute_tutorial_uribus(
                tut_obj,
                uribus_path=log_path,
                vm=args.vm,
                cdp_port=args.cdp_port,
                dry_run=args.dry_run,
                yes=args.yes,
                grant_receipt=args.grant_receipt,
                resume_run_id=args.resume_run_id,
                mark_human_done=args.human_done,
                human_steps=tuple(args.human_step),
                receipt_out=args.receipt_out,
                allowed_commands=tuple(args.cmd),
                allow_shell_probes=args.allow_shell_probes,
                command_timeout=args.command_timeout,
                urtlog_state_dir=(Path(args.urtlog_state).expanduser() if args.urtlog_state else None),
                on_step_event=(live_renderer.handle_event if live_renderer else None),
            )
            uribus_gui_st = live_renderer.gui_state if live_renderer else None
            export_lines, export_paths = _emit_tui_exports(args, tut, run, gui_state=uribus_gui_st)
            if args.json:
                out_obj = {"tutorial": tut.to_dict(), "run": run.to_dict(), "uribus": uribus_summary}
                if contract_eval is not None:
                    out_obj["contract_evaluation"] = contract_eval
                if export_paths:
                    out_obj["tui_exports"] = export_paths
                if args.save_portal:
                    out_obj["portal_sync"] = save_executed_run_to_portal(
                        tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-cli", vm_name=args.vm
                    )
                print(json.dumps(out_obj, indent=2, ensure_ascii=False))
            elif use_graph:
                extra_lines = [f"UriBus Log: {uribus_summary['uribus_path']} (accepted={uribus_summary['decision_loop']['accepted']})"]
                extra_lines.extend(export_lines)
                if args.save_portal:
                    ps = save_executed_run_to_portal(
                        tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-cli", vm_name=args.vm
                    )
                    extra_lines.append(f"!{ps['run']['reuse_url']}")
                print(_graph_view().format_run_report_graph(
                    tut, run, extra_log_lines=extra_lines,
                    gui_state=uribus_gui_st,
                    color_mode=getattr(args, "theme", "auto"),
                    gui_mode=getattr(args, "gui_mode", None),
                    x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
                ))
            else:
                print(format_run_report(tut, run))
                print(f"UriBus Log: {uribus_summary['uribus_path']} (accepted={uribus_summary['decision_loop']['accepted']})")
                for line in export_lines:
                    print(line)
                if args.save_portal:
                    ps = save_executed_run_to_portal(
                        tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-cli", vm_name=args.vm
                    )
                    print(f"!{ps['run']['reuse_url']}")
            return _run_exit_code(run.overall_status, dry_run=bool(getattr(args, "dry_run", False)))
        eff_executor = str(args.executor or "standard")
        auto_uses_twinerd = False
        auto_routed_plan: Optional[Dict[str, Any]] = None
        if eff_executor == "auto":
            try:
                tut_auto = load_run(args.resume_run_id)[0] if args.resume_run_id else plan_tutorial(args.target)[0]
                if not args.resume_run_id and args.vars:
                    tut_auto = render_tutorial_vars(tut_auto, parse_var_entries(args.vars))
                auto_routed_plan = select_tutorial_executor(
                    tut_auto,
                    env=str(getattr(args, "env", "local") or "local"),
                    tab_url=getattr(args, "tab_url", None),
                    novnc_url=getattr(args, "novnc_url", None),
                )
                auto_uses_twinerd = auto_routed_plan["recommended_executor"] == "twinerd"
            except (TutorialNotFoundError, FileNotFoundError, ValueError):
                auto_routed_plan = None
                auto_uses_twinerd = False
        use_graph = bool(getattr(args, "graph", False) and not args.json)
        live_renderer = _graph_view().SplitGraphLiveRenderer(
            stream=sys.stdout,
            gui_enabled=(eff_executor == "twinerd" or auto_uses_twinerd or bool(getattr(args, "twinerd", False))),
            gui_mode=getattr(args, "gui_mode", None),
            color_mode=getattr(args, "theme", "auto"),
            x_split=getattr(args, "x_split", None),
            y_split=getattr(args, "y_split", 0.50),
        ) if use_graph else None
        run_cdp_port = (
            args.cdp_port
            if (eff_executor == "twinerd" or auto_uses_twinerd) and args.cdp_port != 9222
            else 0
        )
        if args.vars and not args.resume_run_id:
            rendered = render_tutorial_vars(plan_tutorial(args.target)[0], parse_var_entries(args.vars))
            with _rendered_tutorial_file(rendered) as rendered_path:
                tut, run = _run_with_browser(
                    args, str(rendered_path), dry_run=args.dry_run, yes=args.yes,
                    grant_receipt=args.grant_receipt, resume_run_id=args.resume_run_id, mark_human_done=args.human_done,
                    human_steps=tuple(args.human_step), receipt_out=args.receipt_out,
                    allow_shell_probes=args.allow_shell_probes,
                    executor=eff_executor, allowed_commands=tuple(args.cmd),
                    probe_overrides=tuple(args.probe),
                    command_timeout=args.command_timeout,
                    max_workers=args.max_workers,
                    tab_url=args.tab_url, tab_index=args.tab_index, tab_match=args.tab_match,
                    browser=args.browser, novnc_url=args.novnc_url,
                    transfer_session=not bool(args.no_transfer_session),
                    vm=args.vm, connector=args.connector,
                    cdp_port=run_cdp_port,
                    on_step_event=(live_renderer.handle_event if live_renderer else None),
                    share_twinerd=bool(getattr(args, "share_twinerd", False)),
                    share_scope=str(getattr(args, "share_scope", "") or ""),
                    share_users=_parse_share_users(getattr(args, "share_users", "")),
                    share_access=str(getattr(args, "share_access", "view") or "view"),
                    surface=str(getattr(args, "surface", "auto") or "auto"),
                    env=str(getattr(args, "env", "local") or "local"),
                    env_target=getattr(args, "env_target", None),
                    routed_plan=auto_routed_plan,
                )
        else:
            tut, run = _run_with_browser(
                args, args.target or "", dry_run=args.dry_run, yes=args.yes,
                grant_receipt=args.grant_receipt, resume_run_id=args.resume_run_id, mark_human_done=args.human_done,
                human_steps=tuple(args.human_step), receipt_out=args.receipt_out,
                allow_shell_probes=args.allow_shell_probes,
                executor=eff_executor, allowed_commands=tuple(args.cmd),
                probe_overrides=tuple(args.probe),
                command_timeout=args.command_timeout,
                max_workers=args.max_workers,
                tab_url=args.tab_url, tab_index=args.tab_index, tab_match=args.tab_match,
                browser=args.browser, novnc_url=args.novnc_url,
                transfer_session=not bool(args.no_transfer_session),
                vm=args.vm, connector=args.connector,
                cdp_port=run_cdp_port,
                on_step_event=(live_renderer.handle_event if live_renderer else None),
                share_twinerd=bool(getattr(args, "share_twinerd", False)),
                share_scope=str(getattr(args, "share_scope", "") or ""),
                share_users=_parse_share_users(getattr(args, "share_users", "")),
                share_access=str(getattr(args, "share_access", "view") or "view"),
                surface=str(getattr(args, "surface", "auto") or "auto"),
                env=str(getattr(args, "env", "local") or "local"),
                env_target=getattr(args, "env_target", None),
                routed_plan=auto_routed_plan,
            )
        tw_res = None
        if args.twinerd:
            tw_res = (
                run_twinerd_demo(tut, target_id=args.vm, connector=args.connector, grant_receipt=args.grant_receipt,
                                 authorize_input=bool(args.yes and not args.dry_run), dry_run=bool(args.dry_run or not args.yes))
                if args.twinerd_mode == "demo"
                else run_twinerd_guide(tut, run=run, target_id=args.vm)
            )
        portal_sync_res = (
            save_executed_run_to_portal(tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-cli", vm_name=args.vm)
            if args.save_portal
            else None
        )
        gui_st_for_export = dict(live_renderer.gui_state) if live_renderer else {}
        export_lines, export_paths = _emit_tui_exports(args, tut, run, gui_state=(gui_st_for_export or None))
        if args.json:
            payload = {"tutorial": tut.to_dict(), "run": run.to_dict(), "twinerd": tw_res}
            if contract_eval is not None:
                payload["contract_evaluation"] = contract_eval
            if portal_sync_res is not None:
                payload["portal_sync"] = portal_sync_res
            if export_paths:
                payload["tui_exports"] = export_paths
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        elif use_graph:
            extra_lines = [f'note: --cmd entry matched no step and ran nothing: "{entry}"' for entry in _unused_allowlist_entries(tut, args.cmd)]
            extra_lines.extend(export_lines)
            gui_st = gui_st_for_export
            extra_lines.extend(
                _collect_twinerd_live_links(
                    run,
                    gui_state=gui_st,
                    executor=eff_executor,
                    share_requested=bool(getattr(args, "share_twinerd", False)),
                )
            )
            if portal_sync_res is not None:
                extra_lines.append(f"!{portal_sync_res['run']['reuse_url']}")
            if tw_res:
                novnc = tw_res.get("novnc_url") or tw_res.get("tellmesh_connect_url")
                extra_lines.append(f"Twinerd VM noVNC: !{novnc}")
                if novnc:
                    gui_st.update({"enabled": True, "novnc_url": novnc})
            print(_graph_view().format_run_report_graph(
                tut, run, extra_log_lines=extra_lines, gui_state=(gui_st or None),
                color_mode=getattr(args, "theme", "auto"),
                gui_mode=getattr(args, "gui_mode", None),
                x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
            ))
        else:
            print(format_run_report(tut, run))
            for entry in _unused_allowlist_entries(tut, args.cmd):
                print(f'note: --cmd entry matched no step and ran nothing: "{entry}"')
            for line in export_lines:
                print(line)
            for link_line in _collect_twinerd_live_links(
                run,
                executor=eff_executor,
                share_requested=bool(getattr(args, "share_twinerd", False)),
            ):
                print(link_line)
            if portal_sync_res is not None:
                print(f"!{portal_sync_res['run']['reuse_url']}")
            if tw_res:
                print(f"Twinerd VM noVNC: !{tw_res.get('novnc_url') or tw_res.get('tellmesh_connect_url')}")
        return _run_exit_code(run.overall_status, dry_run=bool(getattr(args, "dry_run", False)))

    if args.command == "runs":
        if args.revalidate:
            rep = revalidate_portal_runs(api_base=args.api_base, apply=bool(args.apply))
            if args.json:
                print(json.dumps(rep, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Revalidate open={rep['before_open']} superseded={rep['superseded']} "
                    f"resolved={rep['resolved']} kept_open={rep['kept_open']} apply={rep['apply']}"
                )
                for act in rep["actions"]:
                    print(f"  {act['run_id']}  ->  {act['recommended_action']} (applied={act['applied']})")
            return 0
        if args.browser_url:
            res = execute_browser_scenario_cdp(
                args.browser_url,
                title=args.title,
                scenario_id=args.scenario_id,
                cdp_port=args.cdp_port,
                headless=not args.headed,
                save_portal=True,
                api_base=args.api_base,
                vm_name=args.vm,
            )
            print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Executed browser scenario {res['run_id']}: status={res['overall_status']} portal={res.get('portal_sync', {}).get('run', {}).get('reuse_url', '')}")
            return 0 if res.get("ok") else 1
        if args.save_run_id:
            tut, run = load_run(args.save_run_id)
            saved = save_executed_run_to_portal(tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-cli", vm_name=args.vm)
            print(json.dumps(saved, indent=2, ensure_ascii=False) if args.json else f"Saved {args.save_run_id} -> !{saved['run']['reuse_url']}")
            return 0
        if args.local:
            rows = list_local_runs()
            out = {"schema": "cotutorial.local-runs/v1", "runs": rows}
            print(json.dumps(out, indent=2, ensure_ascii=False) if args.json else "\n".join(f"{r['run_id']}  [{r['overall_status']}]  {r['title']}" for r in rows))
            return 0
        out = list_portal_executed_runs(api_base=args.api_base)
        print(json.dumps(out, indent=2, ensure_ascii=False) if args.json else "\n".join(f"{r['run_id']}  [{r['status']}]  {r['title']}  {r.get('reuse_url', '')}" for r in out.get("runs", [])))
        return 0

    if args.command == "record":
        from cotutorial.recorder import record_browser_session

        res = record_browser_session(
            vm=args.vm,
            cdp_port=args.cdp_port,
            cdp_host=args.cdp_host,
            cdp_proxy_url=args.cdp_proxy_url,
            from_trace=args.from_trace or None,
            duration_seconds=args.duration,
            tutorial_id=args.tutorial_id,
            title=args.title,
            output_path=args.output or None,
            uribus_out=args.emit_uribus or None,
            save_portal=bool(args.save_portal),
            api_base=args.api_base,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        elif res.get("status") == "compiled":
            tut_d = res["tutorial"]
            print(f"Recorded tutorial: {tut_d['id']} steps={res['compiled_step_count']} stripped_secrets={res['stripped_secret_count']} plan_hash=sha256:{tut_d['plan_hash']}")
            for st in tut_d["steps"]:
                if st.get("actor") == "human":
                    for lnk in st.get("bang_links") or []:
                        print(f"!{lnk}")
                    for cmd in st.get("bang_commands") or []:
                        print(f"!{cmd}")
        else:
            print(f"Record status={res.get('status')}: {res.get('error') or res.get('fallback_hint')}", file=sys.stderr)
        return 0 if res.get("status") == "compiled" else 2

    if args.command == "watch":
        from cotutorial.watcher import run_watch_loop

        eff_once = not bool(args.loop or int(args.max_ticks) > 1)
        res = run_watch_loop(
            once=eff_once,
            interval_seconds=args.interval,
            max_ticks=max(1, int(args.max_ticks)),
            tls_targets=args.check_tls,
            http_targets=args.check_http,
            check_lockerless=bool(args.check_lockerless_stale),
            check_twinerd=bool(args.check_twinerd),
            warn_days=args.warn_days,
            max_age_days=args.max_age_days,
            tutorial_override=args.tutorial,
            uribus_log=args.uribus_log or None,
            urtlog_state_dir=args.urtlog_state or None,
            save_portal=bool(args.save_portal),
            api_base=args.api_base,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Watch status={res.get('overall_status')} sensors={len(res.get('sensors') or [])} triggers_fired={len(res.get('triggers_fired') or [])} plans={len(res.get('materialized_plans') or [])}")
            for tr in res.get("triggers_fired") or []:
                print(f"  TRIGGER [{tr['status']}] {tr['sensor_uri']} -> !cotutorial plan {tr['remediation_template']}")
        return 0 if res.get("overall_status") == "healthy" else 2

    if args.command == "twinerd":
        if args.tw_command == "preview":
            from cotutorial.curllm_bridge import browser_session, open_viewer, watch_preview

            if args.diagnose and args.check_target is None:
                parser.error("--diagnose requires --check-target")
            if not 0.25 <= args.refresh <= 60:
                parser.error("--refresh must be between 0.25 and 60 seconds")
            with browser_session(tab_url=args.tab_url, port=args.cdp_port, vm=args.vm,
                                 target_id=args.cdp_target_id) as session:
                if args.open_novnc:
                    open_viewer(session)
                if args.check_target is not None:
                    action = {"action": "detect_obstructions", "selector": args.check_target}
                    if args.diagnose:
                        action["diagnose"] = True
                    result = session.curllm_tab.run(action)
                    print(json.dumps(result, ensure_ascii=False))
                    return 0 if result["status"] == "passed" else 1
                watch_preview(session, once=args.once, refresh=args.refresh)
            return 0
        if args.tw_command == "status":
            st = discover_twinerd_targets()
            if args.json:
                print(json.dumps(st, indent=2, ensure_ascii=False))
            else:
                print(f"Twinerd available={st['available']} mcp_bin={st['twinerd_mcp_bin']} kvm_connector={st['kvm_connector_available']}")
                for t in st["targets"]:
                    print(f"  - target={t['target_id']} source={t['source']} display={t['display']} resolution={t['resolution']}")
                    if t.get("novnc_url"):
                        print(f"!{t['novnc_url']}")
                print(f"!{st['tellmesh_connect_url']}")
            return 0
        if args.tw_command in ("status", "tabs", "clone-browser", "secret-relay", "seal-clipboard", "env-to-lockerless", "share-service", "share-tab", "zero-token-connect", "vm-inject", "workspace", "launch-browser"):
            tut = None
        else:
            if args.tw_command == "demo":
                refuse_markdown_run(args.target)
            tut, _ = plan_tutorial(args.target)
        if args.tw_command == "tabs":
            from cotutorial.secret_relay import list_recent_browser_tabs

            snap = list_recent_browser_tabs(browser=args.browser, limit=max(1, int(args.limit)))
            needle = str(args.match or "").strip().lower()
            raw_tabs = list(snap.get("tabs") or [])
            if needle:
                raw_tabs = [
                    t for t in raw_tabs
                    if isinstance(t, dict)
                    and needle in f"{t.get('browser', '')} {t.get('url', '')} {t.get('title', '')}".lower()
                ]
            if args.json:
                redacted_tabs = [
                    {
                        "index": t.get("index"),
                        "browser": t.get("browser"),
                        "domain": t.get("domain") or (urlparse(str(t.get("url") or "")).hostname or ""),
                        "path": urlparse(str(t.get("url") or "")).path or "/",
                        "title": redact_secrets(str(t.get("title") or "")),
                    }
                    for t in raw_tabs
                    if isinstance(t, dict)
                ]
                print(json.dumps({"schema": "cotutorial.browser-tabs-summary/v1", "browser": args.browser, "count": len(redacted_tabs), "tabs": redacted_tabs}, indent=2, ensure_ascii=False))
            else:
                print(f"Recent host browser tabs (browser={args.browser}, count={len(raw_tabs)}):")
                for t in raw_tabs:
                    if not isinstance(t, dict):
                        continue
                    parsed_u = urlparse(str(t.get("url") or ""))
                    host = t.get("domain") or (parsed_u.hostname or "")
                    path = parsed_u.path or "/"
                    title = redact_secrets(str(t.get("title") or ""))[:72]
                    print(f"  --tab {t.get('index')} --browser {t.get('browser')} | {host}{path} | {title}")
            return 0
        if args.tw_command == "guide":
            res = run_twinerd_guide(tut, target_id=args.vm, open_browser=not args.no_browser, use_kasm=args.kasm, educational=args.educational)
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"Twinerd Guide ready: tutorial={res['tutorial_id']} osd_sent={res['osd_sent']} browser_launched={res['browser_launched']}")
                print(f"Guide HTML: {res['guide_html_path']}")
                for u in res["bang_links"]:
                    print(f"!{u}")
            return 0
        if args.tw_command == "demo":
            res = run_twinerd_demo(
                tut, target_id=args.vm, connector=args.connector, grant_receipt=args.grant_receipt,
                authorize_input=bool(args.yes and not args.dry_run), dry_run=bool(args.dry_run or not args.yes), use_llm=not args.no_llm,
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"Twinerd KVM Demo [{res['status']}] connector={res['connector']} frame_b64={res['captured_frame_bytes']} chars")
                for i, act in enumerate(res["planned_actions"], 1):
                    mark = "HUMAN" if act["human_only"] else "KVM  "
                    print(f"  {i}. [{mark}] {act['kvm_uri']} ({act['mcp_tool']}) -> {act['description']}")
                for u in res["bang_links"]:
                    print(f"!{u}")
                for c in res["bang_commands"]:
                    print(f"!{c}")
            return 0 if res["status"] in ("completed", "preview_ready") else 2
        if args.tw_command == "clone-browser":
            doms = [d.strip() for d in str(args.domains or "").split(",") if d.strip()]
            plan = build_browser_clone_plan(
                browser=args.browser, vm_name=args.vm, domains=doms, import_passwords=not args.no_import_passwords,
            )
            if args.execute:
                plan["execution"] = execute_browser_clone_snapshot(plan["selected_browser"], plan["vm_name"])
            if args.json:
                print(json.dumps(plan, indent=2, ensure_ascii=False))
            else:
                print(f"Browser Clone Plan: browser={plan['selected_browser']} vm={plan['vm_name']} open_tabs={len(plan.get('open_tabs') or [])}")
                if "execution" in plan:
                    ex = plan["execution"]
                    print(f"  Executed snapshot: status={ex.get('status')} path={ex.get('snapshot_path') or ex.get('snapshot_dest')}")
                for w in plan["warnings"]:
                    print(f"  WARN: {w}")
                for st in plan["steps"]:
                    print(f"  [{st['plane']}] {st['title']}\n!{st['command']}")
            return 0
        if args.tw_command == "secret-relay":
            secret_val = read_secret_from_stdin_or_prompt(
                from_stdin=bool(args.from_stdin), prompt=f"Lockerless {args.kind} secret (hidden, never logged): ",
            )
            res = create_ephemeral_secret_relay(
                secret_val, kind=args.kind, origin=args.origin, ttl=args.ttl,
                target_vm=args.vm, inject_mode=args.inject, dry_run=bool(args.dry_run),
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"Lockerless Secret Relay [{res['status']}]: relay_id={res['relay_id']} ttl={res['ttl']}s inject={args.inject}")
                print(f"Open endpoint: {res['vm_inject_recipe']['lockerless_open_endpoint']} (single-use, auto-wipe={res['vm_inject_recipe']['clipboard_wipe_seconds']}s)")
            return 0
        if args.tw_command == "seal-clipboard":
            res = (
                execute_seal_clipboard(args.name, args.origin, field=args.field, display=args.display)
                if args.execute
                else build_seal_clipboard_plan(vault_name=args.name, origin=args.origin, field=args.field, vm_name=args.vm, display=args.display)
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                if args.execute:
                    print(f"Sealed clipboard -> Lockerless ({res['vault_name']}), wiped={res['clipboard_wiped']}")
                else:
                    print(f"Seal VM Clipboard -> Lockerless ({res['vault_name']} @ {res['origin']}):")
                    print(f"!{res['seal_command']}")
                    print(f"!{res['verify_command']}")
            return 0
        if args.tw_command == "env-to-lockerless":
            try:
                env_import = import_env_to_lockerless(
                    args.env_file, host=args.host, apply=bool(args.apply),
                    name_map=parse_name_map(args.map), username=args.username,
                )
            except (FileNotFoundError, ValueError, RuntimeError) as exc:
                message = redact_secrets(str(exc))
                if args.json:
                    print(
                        json.dumps(
                            {"schema": "cotutorial.env-to-lockerless/v1", "status": "blocked", "error": message},
                            indent=2,
                            ensure_ascii=False,
                        )
                    )
                print(f"Env import [blocked]: {message}", file=sys.stderr)
                return 2
            if args.json:
                print(json.dumps(env_import, indent=2, ensure_ascii=False))
            else:
                print(format_env_import_report(env_import))
            # In --json mode stdout is the document, so the one-line reason for a non-zero exit goes
            # to stderr: a probe that fails shows why without anyone opening the document.
            if env_import["status"] == "blocked":
                if args.json:
                    print(f"Env import [blocked]: {env_import.get('hint')}", file=sys.stderr)
                return 2
            if env_import["status"] == "failed":
                # A refused entry is not an exit-0 outcome: the caller must not read it as stored.
                if args.json:
                    print(
                        f"Env import [failed]: {env_import['failed']} entry(ies) were refused by Lockerless",
                        file=sys.stderr,
                    )
                return 1
            return 0
        if args.tw_command == "share-service":
            # `lockerless import --from browser` names entries after the origin domain, so a
            # provider-specific default silently pointed at an entry the flow never wrote.
            secret_name = args.secret_name or (urlparse(args.origin).hostname or "")
            res = build_service_share_plan(
                service=args.service, target_agent=args.target, secret_name=secret_name,
                origin=args.origin, vm_name=args.vm, device_id=args.device_id,
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"Share Service Plan: {res['service']} -> {res['target_agent']} (Lockerless + TellMesh)")
                print(f"  [Secret Plane / Lockerless] !{res['secret_plane']['lease_command']}")
                print(f"  [Infra Plane / TellMesh]    !{res['infrastructure_plane']['oqllm_connect_url']}")
                print(f"  [Infra Plane / Bootstrap]   !{res['infrastructure_plane']['bootstrap_llm_command']}")
                for cmd in res["agent_binding"]["commands"]:
                    print(f"  [Agent Binding]             !{cmd}")
            return 0
        if args.tw_command == "zero-token-connect":
            res = build_tellmesh_zero_token_connect_plan(
                device_id=args.device_id,
                entry_name=args.entry,
                group=args.group,
                check=bool(args.check),
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"TellMesh -> Lockerless -> OQLLM Zero-Token Connect (device={res['device_id']}, entry={res['entry_name']}):")
                print(f"!{res['connect_url']}")
                print(f"!{res['verify_command']}")
                if res.get("probes", {}).get("checked"):
                    lk = res["probes"].get("lockerless", {})
                    oq = res["probes"].get("oqllm", {})
                    print(f"  [Lockerless] available={lk.get('available')} entry_present={lk.get('entry_present')} fields={lk.get('entry_fields')}")
                    print(f"  [OQLLM]      vault_api={oq.get('vault_endpoint_available')} private_bound={oq.get('private_tellmesh_bound')} global_mode={oq.get('global_tellmesh_mode')} twinerd_agy={oq.get('twinerd_agy_model_visible')}")
            return 0
        if args.tw_command == "vm-inject":
            share_tok = read_secret_from_stdin_or_prompt(
                from_stdin=bool(args.from_stdin), prompt="Lockerless share token (hidden): ",
            )
            res = vm_inject_secret_from_share(
                share_tok,
                aes_key_b64=args.aes_key,
                expected_origin=args.expected_origin,
                inject_mode=args.inject,
                clipboard_ttl=args.ttl,
                display=args.display,
                cdp_port=args.cdp_port,
                dry_run=bool(args.dry_run),
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.tw_command == "workspace":
            if args.form_only and not args.form_origin:
                print("cotutorial twinerd workspace --form-only requires --form-origin https://service.example", file=sys.stderr)
                return 2
            novnc = args.novnc_url
            if not args.form_only and not novnc and not args.check:
                tlist = discover_twinerd_targets().get("targets") or []
                if tlist and tlist[0].get("novnc_url"):
                    novnc = str(tlist[0]["novnc_url"])
            srv = create_workspace_server(
                port=args.port,
                vm_name=args.vm,
                novnc_url=novnc,
                form_only=bool(args.form_only),
                form_title=args.form_title,
                vault_name=args.vault_name,
                vault_origin=args.form_origin,
                vault_field=args.field,
                form_kind=args.kind,
            )
            bound_port = srv.server_address[1]
            info = {
                "schema": "cotutorial.workspace-server/v1",
                "url": f"http://127.0.0.1:{bound_port}/",
                "vm_name": args.vm,
                "novnc_url": None if args.form_only else novnc,
                "mode": "form-only" if args.form_only else "split-screen",
                "vault_name": args.vault_name if args.form_only else None,
                "origin": args.form_origin if args.form_only else None,
                "field": args.field if args.form_only else None,
                "status": "ready",
            }
            if args.check:
                srv.server_close()
                print(json.dumps(info, indent=2, ensure_ascii=False) if args.json else f"!{info['url']}")
                return 0
            label = "Human input form" if args.form_only else "Workspace"
            print(json.dumps(info, indent=2, ensure_ascii=False) if args.json else f"{label} listening on !{info['url']}", flush=True)
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                srv.server_close()
            return 0
        if args.tw_command == "launch-browser":
            launch_url = args.url
            if launch_url == "about:blank" and args.template:
                tpl_doc = get_template(args.template)
                if tpl_doc:
                    for st in tpl_doc.get("steps") or []:
                        links = st.get("bang_links") or []
                        if links:
                            launch_url = str(links[0])
                            break
            res = launch_vm_browser_with_cdp(
                vm=args.vm, snapshot_dir=args.snapshot, url=launch_url,
                cdp_port=args.cdp_port, cdp_host=args.cdp_host, cdp_proxy_url=args.cdp_proxy_url,
                display=args.display, execute=bool(args.execute),
            )
            print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"{res['status']}: {res['command']}")
            if res.get("status") == "cdp_ready_target_missing":
                # CDP answers, but the page this call asked for never opened: say so and fail closed.
                diagnostics = res.get("cdp_diagnostics") or {}
                print(
                    f"launch-browser: CDP answers on {res.get('cdp_url')} but no page on "
                    f"{res.get('requested_origin') or 'about:blank'} is open; "
                    f"{diagnostics.get('next_action') or 'open the page yourself'}",
                    file=sys.stderr,
                )
                return 3
            return 0
        if args.tw_command == "share-tab":
            try:
                if args.list_shares:
                    res = list_shared_tab_sessions(scope=args.scope, acting_user=args.acting_user)
                    if args.json:
                        print(json.dumps(res, indent=2, ensure_ascii=False))
                    else:
                        print(f"shares={len(res.get('items') or [])} status={res.get('status')}")
                        for item in res.get("items") or []:
                            share_link = item.get("share_twinerd") or item.get("url_twinerd") or ""
                            print(f"  {item.get('share_id')} | {item.get('title')} | !{share_link}")
                    return 0 if res.get("status") == "ok" else 1
                if args.revoke:
                    res = revoke_shared_tab_session(args.revoke, acting_user=args.acting_user)
                    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"revoked={args.revoke} status={res.get('status')}")
                    return 0 if res.get("status") == "revoked" else 1
                if not args.scope or not args.users:
                    print("cotutorial twinerd share-tab requires --scope domain/org/project and --users recipient@example.com", file=sys.stderr)
                    return 2
                res = share_browser_tab_session(
                    url=args.url,
                    browser=args.browser,
                    tab_index=args.tab,
                    title=args.title,
                    scope=args.scope,
                    allowed_users=args.users,
                    access_level=args.access,
                    open_mode=args.open_mode,
                    ttl_s=args.ttl,
                    vm=args.vm,
                    novnc_url=args.novnc_url or None,
                    display=args.display or None,
                    device_id=args.device_id,
                    lockerless_entry=args.lockerless_entry,
                    store_session=not bool(args.no_store_session),
                    acting_user=args.acting_user,
                    dry_run=bool(args.dry_run),
                )
            except (ValueError, RuntimeError) as exc:
                msg = redact_secrets(str(exc))
                if args.json:
                    print(json.dumps({"schema": "cotutorial.tab-share/v1", "status": "error", "error": msg}, indent=2, ensure_ascii=False))
                else:
                    print(f"share-tab error: {msg}", file=sys.stderr)
                return 2
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                if res.get("status") == "dry_run":
                    print(f"Dry-run share-tab ready for {res.get('target_url')} ({res.get('scope_uri')})")
                    print(f"Manage UI: !{res.get('tellmesh_manage_url')}")
                elif res.get("status") == "shared":
                    print(f"Shared tab {res.get('share_id')} ({res.get('session_store', {}).get('note', '')})")
                    if res.get("share_twinerd"):
                        print(f"share.twinerd.com: !{res.get('share_twinerd')}")
                    print(f"url.twinerd.com:   !{res.get('url_twinerd')}")
                    print(f"Twinerd Portal:    !{res.get('twinerd_portal_url')}")
                    print(f"TellMesh Manage:   !{res.get('tellmesh_manage_url')}")
                else:
                    print(f"share-tab failed ({res.get('http_status')}): {redact_secrets(str(res.get('error')))}", file=sys.stderr)
            return 0 if res.get("status") in ("shared", "dry_run") else 1

    if args.command == "query":
        if args.tui:
            from cotutorial.tui import run_cotutorial_tui

            try:
                return run_cotutorial_tui(
                    runs_dir=args.runs_dir or None,
                    sort=args.sort or "-urt_at",
                )
            except (QueryBackendUnavailable, FileNotFoundError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        options = QueryOptions(
            format=args.format,
            engine=args.engine,
            limit=args.limit,
            run_id=args.run_id,
            kind=args.kind,
            status=args.status,
            stage=args.stage,
            source=args.source,
            ticket=args.ticket,
            repo=args.repo,
            since=args.since,
            until=args.until,
            text=args.text,
            sort=args.sort,
        )
        try:
            result = query_runs(args.sql, runs_dir=args.runs_dir or None, options=options)
        except (QueryBackendUnavailable, FileNotFoundError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        output = format_result(result, args.format)
        if output:
            print(output)
        return 0

    if args.command == "tui":
        from cotutorial.tui import run_cotutorial_tui

        try:
            return run_cotutorial_tui(
                runs_dir=args.runs_dir or None,
                refresh_seconds=args.refresh,
                sort=args.sort,
                group_by_run=args.group_by_run,
                export_path=args.export,
            )
        except (QueryBackendUnavailable, FileNotFoundError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    if args.command == "analyze":
        tut, run = verify_tutorial(args.target)
        step_id = args.step or next((k for k, v in run.step_results.items() if v.get("status") != "passed"), tut.steps[0].id)
        res = analyze_blocker(tut, step_id, run.step_results.get(step_id) or {})
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"[{res.get('source')}] next_actor={res.get('next_actor')}: {res.get('root_cause')}")
            for lnk in res.get("bang_links") or []:
                print(f"!{lnk}")
            for cmd in res.get("bang_commands") or []:
                print(f"!{cmd}")
        return 0

    if args.command == "templates":
        tpls = load_builtin_templates()
        if args.json:
            print(json.dumps({"templates": tpls}, indent=2, ensure_ascii=False))
        else:
            for t in tpls:
                print(f"  {t['id']:<34} {t['title']}")
        return 0

    if args.command in ("ask", "decide"):
        from cotutorial.heyasa_publish import release_plan

        if not args.query.strip() or len(args.query) > 4096:
            print('{"error":"invalid_query"}' if args.json else "Podaj od 1 do 4096 znaków.")
            return 2
        cutover_status = None if release_plan(args.query) is not None else _ask_cutover(args)
        if cutover_status is not None:
            return cutover_status

    if args.command == "ask":
        from cotutorial.ask import run_cli

        catalog = None
        if args.registry:
            try:
                from cotutorial.repo_registry import build_diagnostic_catalog, load_repo_registry

                catalog = build_diagnostic_catalog(load_repo_registry(args.registry))
            except (OSError, ValueError, KeyError) as exc:
                if args.json:
                    print(json.dumps({"error": "invalid_registry", "detail": str(exc)}, ensure_ascii=False))
                else:
                    print(f"Nie można wczytać rejestru: {exc}")
                return 2
        out = run_cli(args.query, plan_only=args.plan, catalog=catalog)
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        elif "observation" in out:
            data = out["observation"]["data"]
            print(out["title"])
            print(" · ".join(f"{key}={value}" for key, value in data["checks"].items()))
            if out["observation"]["endpointId"] == "heyasa.preflight":
                if data.get("files_verified"):
                    print(f'Zweryfikowano {data["files_verified"]} plików pakietu.')
                if not out["observation"]["success"]:
                    print(out["observation"]["error"]["message"])
            elif data["checks"]["login"] == "plesk_default":
                print("Pod domeną działa strona domyślna Pleska. Sprawdź powiązanie usługi i klienta PersonAuth.")
            elif out["observation"]["success"]:
                print("Publiczne testy przeszły. Sesja po zalogowaniu wymaga osobnego sprawdzenia.")
        elif out.get("blocked_by_constraint") == "deployment_requires_controller":
            print("Publikacja wymaga kontrolera wdrożeń. Nie wprowadzono zmian.")
            print("Sprawdź pakiet, klienta PersonAuth apk-heyasa-com, gniazdo usługi i konfigurację hosta.")
            print('!cotutorial ask "Sprawdź pakiet i powiązanie Heyasa2"')
            print("!cotutorial plan heyasa2-release")
        elif out["state"] == "plan":
            print(f"{out.get('title', '')} · {out['selected_uri']} · plan bez wykonania")
        else:
            print(f"Nie wykonano operacji. {out.get('blocked_by_constraint') or out['state']}")
        return 0 if out["state"] in ("plan", "public_checks_passed", "package_verified") else 2

    if args.command == "decide":
        from cotutorial.decision import decide_action_uri

        catalog = None
        if args.registry:
            try:
                from cotutorial.repo_registry import build_diagnostic_catalog, load_repo_registry

                catalog = build_diagnostic_catalog(load_repo_registry(args.registry))
            except (OSError, ValueError, KeyError) as exc:
                if args.json:
                    print(json.dumps({"error": "invalid_registry", "detail": str(exc)}, ensure_ascii=False))
                else:
                    print(f"Nie można wczytać rejestru: {exc}")
                return 2
        decision = decide_action_uri(
            args.query,
            autonomy_mode=args.autonomy,
            use_remote=not args.offline,
            catalog=catalog,
        )
        if args.json:
            print(json.dumps(decision, indent=2, ensure_ascii=False))
        else:
            print(
                f"Decision [{decision['decision_source']}]: uri={decision['selected_uri']} "
                f"risk={decision['risk_score']} allowed={decision['execution_allowed']} "
                f"constraint={decision['blocked_by_constraint'] or 'none'}"
            )
        return 0 if (
            decision["execution_allowed"]
            or (decision.get("decision_source") == "diagnostic-catalog" and decision.get("state") == "plan")
        ) else 2

    if args.command == "repo-registry":
        from cotutorial.repo_registry import (
            build_partitioned_repo_registries,
            build_repo_registry,
            default_registry_path,
            render_partitioned_repo_registry_markdown,
            write_partitioned_repo_registries,
            write_repo_registry,
        )

        output = Path(args.output) if args.output else default_registry_path()
        include_v1 = True if getattr(args, "include_dockuri_v1", None) else None
        want_md = bool(getattr(args, "markdown", False))
        want_part = bool(getattr(args, "partitioned", False))
        if want_md and not want_part:
            print("--markdown requires --partitioned", file=sys.stderr)
            return 2
        if want_md and args.json:
            print("--json and --markdown are mutually exclusive", file=sys.stderr)
            return 2
        if want_part:
            try:
                bundle = build_partitioned_repo_registries(
                    roots=args.root,
                    ttl_seconds=args.ttl_seconds,
                    include_dockuri_v1=include_v1,
                    max_operations_per_partition=args.max_operations_per_partition,
                    domain_name=args.domain_name,
                )
                written = write_partitioned_repo_registries(bundle, output)
            except (OSError, ValueError) as exc:
                if args.json:
                    print(json.dumps({"error": "registry_failed", "detail": str(exc)}, ensure_ascii=False))
                else:
                    print(f"Nie można wygenerować rejestru: {exc}")
                return 2
            if want_md:
                print(render_partitioned_repo_registry_markdown(bundle), end="")
                return 0
            summary = {
                "schema": "cotutorial.repo-registry-partition-result/v1",
                "path": written["indexPath"],
                "partitionPaths": written["partitionPaths"],
                "domain": bundle["domain"],
                "generatedAt": bundle["generatedAt"],
                "partitionCount": bundle["partitionCount"],
                "repositories": bundle["totalRepositories"],
                "operations": bundle["totalOperations"],
                "maxOperationsCap": bundle["maxOperationsCap"],
                "maxOperationsPerPartition": bundle["maxOperationsPerPartition"],
                "completeUnionVerified": bundle["completeUnionVerified"],
                "duplicateUriCount": bundle["duplicateUriCount"],
                "missingOperationCount": bundle["missingOperationCount"],
                "unionUriDigest": bundle["unionUriDigest"],
                "outputSchemaSummary": bundle["outputSchemaSummary"],
                "nonClosedOperationCount": len(bundle["nonClosedOperations"]),
                "nonClosedOperations": bundle["nonClosedOperations"],
                "partitionDigest": bundle["partitionDigest"],
                "executionAllowed": False,
                "authority": "advisory_only",
                "autoImport": False,
                "acceptanceGranted": False,
                "productionGate": "HOLD",
            }
            if args.json:
                print(json.dumps(summary, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Partitioned repo registry: {summary['partitionCount']} partitions, "
                    f"{summary['repositories']} repositories, {summary['operations']} ApiFit operations "
                    f"-> {written['indexPath']}"
                )
            return 0
        try:
            registry = build_repo_registry(
                roots=args.root,
                ttl_seconds=args.ttl_seconds,
                include_dockuri_v1=include_v1,
            )
            path = write_repo_registry(registry, output)
        except (OSError, ValueError) as exc:
            if args.json:
                print(json.dumps({"error": "registry_failed", "detail": str(exc)}, ensure_ascii=False))
            else:
                print(f"Nie można wygenerować rejestru: {exc}")
            return 2
        summary = {
            "schema": "cotutorial.repo-registry-result/v1",
            "path": str(path),
            "generatedAt": registry["generatedAt"],
            "repositories": len(registry["repositories"]),
            "operations": len(registry["apiFitCatalog"]["operations"]),
            "ttlSeconds": registry["apiFitCatalog"]["ttlSeconds"],
        }
        if args.json:
            print(json.dumps(summary, indent=2, ensure_ascii=False))
        else:
            print(
                f"Repo registry: {summary['repositories']} repositories, "
                f"{summary['operations']} ApiFit operations -> {path}"
            )
        return 0

    if args.command == "bottleneck-report":
        from cotutorial.bottleneck_report import (
            build_bottleneck_report,
            compare_bottleneck_windows,
            render_bottleneck_jsonl,
            render_bottleneck_markdown,
        )
        from cotutorial.urg_audit import load_json_payload as _load_json_payload
        from cotutorial.urg_audit import project_window_sources

        def _load_source_rows(paths: list[str], keys: tuple[str, ...]) -> list[dict]:
            rows: list[dict] = []

            def _append_from_dict(container: dict, default_obs: object) -> bool:
                for key in keys:
                    candidate = container.get(key)
                    if isinstance(candidate, list):
                        for item in candidate:
                            if not isinstance(item, dict):
                                continue
                            if (
                                isinstance(default_obs, str)
                                and default_obs.strip()
                                and not item.get("observed_at")
                                and not item.get("observedAt")
                                and not item.get("timestamp")
                            ):
                                item = {**item, "observed_at": default_obs}
                            rows.append(item)
                        return True
                return False

            for raw_path in paths:
                payload = _load_json_payload(raw_path, allow_list=True)
                if isinstance(payload, list):
                    rows.extend(item for item in payload if isinstance(item, dict))
                else:
                    default_obs = (
                        payload.get("as_of")
                        or payload.get("observed_at")
                        or payload.get("observedAt")
                    )
                    if not _append_from_dict(payload, default_obs):
                        nested = payload.get("consolidated_result")
                        if isinstance(nested, dict):
                            nested_obs = (
                                default_obs
                                or nested.get("as_of")
                                or nested.get("observed_at")
                                or nested.get("observedAt")
                            )
                            _append_from_dict(nested, nested_obs)
            return rows

        def _build_from_snapshot(data: dict, extra_sources: dict | None, index_path, evidence_paths) -> dict:
            has_records = "records" in data and data["records"] is not None
            raw_sources = data.get("sources")
            if raw_sources is not None and not isinstance(raw_sources, dict):
                raise ValueError("snapshot_sources_must_be_object")
            has_cli_sources = bool(extra_sources) and any(extra_sources.values())
            if not has_records and raw_sources is None and not has_cli_sources:
                raise ValueError("records_or_sources_required")

            combined = project_window_sources(data, extra_sources, index_path, evidence_paths)
            return build_bottleneck_report(
                combined,
                scope_id=data["scope_id"],
                release_id=data["release_id"],
                delta_sha256=data["delta_sha256"],
                window_start=data["window_start"],
                window_end=data["window_end"],
                observed_at=data["observed_at"],
                catalog_scopes=data.get("catalog_scopes"),
                causal_hypotheses=data.get("causal_hypotheses"),
            )

        try:
            if args.jsonl and args.compare_after:
                raise ValueError("jsonl_not_supported_with_compare_after")
            has_external_sources = any(
                (
                    args.readback_receipts,
                    args.urg_gaps,
                    args.urg_audits,
                    args.planfile_tasks,
                )
            )
            has_after_sources = any(
                (
                    args.after_readback_receipts,
                    args.after_urg_gaps,
                    args.after_urg_audits,
                    args.after_urg_evidence_index is not None,
                    args.after_urg_evidence,
                    args.after_planfile_tasks,
                )
            )
            if has_after_sources and not args.compare_after:
                raise ValueError("after_source_flags_require_compare_after")
            if has_external_sources and args.compare_after and not has_after_sources:
                raise ValueError("source_flags_not_supported_with_compare_after")

            def _collect_external_sources(
                receipts: list[str],
                gaps: list[str],
                audits: list[str],
                tasks: list[str],
            ) -> dict[str, list]:
                return {
                    "readback_receipts": _load_source_rows(receipts, ("receipts",)),
                    "urg_criterion_gaps": _load_source_rows(
                        gaps,
                        ("rows", "gaps", "evaluations"),
                    ),
                    "urg_file_audits": [_load_json_payload(path, allow_list=True) for path in audits],
                    "planfile_tasks": _load_source_rows(tasks, ("tasks", "rows")),
                }

            extra_sources = (
                _collect_external_sources(
                    args.readback_receipts,
                    args.urg_gaps,
                    args.urg_audits,
                    args.planfile_tasks,
                )
                if has_external_sources
                else None
            )
            after_extra_sources = (
                _collect_external_sources(
                    args.after_readback_receipts,
                    args.after_urg_gaps,
                    args.after_urg_audits,
                    args.after_planfile_tasks,
                )
                if has_after_sources
                else None
            )
            if sum(bool(flag) for flag in (args.json, args.jsonl, args.markdown)) > 1:
                raise ValueError("conflicting_output_format_flags")
            before = _build_from_snapshot(
                _load_json_payload(args.input), extra_sources, args.urg_evidence_index, args.urg_evidence
            )
            if args.compare_after:
                if args.jsonl:
                    raise ValueError("jsonl_not_supported_with_compare_after")
                after = _build_from_snapshot(
                    _load_json_payload(args.compare_after), after_extra_sources,
                    args.after_urg_evidence_index, args.after_urg_evidence,
                )
                comparison = compare_bottleneck_windows(before, after)
                if args.markdown:
                    print(render_bottleneck_markdown(comparison), end="")
                    return 0
                if args.json:
                    print(json.dumps(comparison, indent=2, ensure_ascii=False))
                else:
                    print(
                        f"Bottleneck comparison: status={comparison['status']} "
                        f"digest={comparison['comparison_digest']}"
                    )
                return 0
            if args.markdown:
                print(render_bottleneck_markdown(before), end="")
                return 0
            if args.jsonl:
                print(render_bottleneck_jsonl(before), end="")
                return 0
            if args.json:
                print(json.dumps(before, indent=2, ensure_ascii=False))
            else:
                metrics = before["metrics"]
                print(
                    f"Bottleneck report: scope={before['scope_id']} "
                    f"accepted={metrics['accepted_count']} wip={metrics['wip_count']} "
                    f"digest={before['report_digest']}"
                )
            return 0
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if args.json:
                print(json.dumps({"error": "bottleneck_report_failed", "detail": str(exc)}, ensure_ascii=False))
            else:
                print(f"bottleneck-report failed: {exc}", file=sys.stderr)
            return 2

    if args.command == "wellman-gate-probe":
        from cotutorial.wellman_gate_probe import handle_wellman_gate_probe

        return handle_wellman_gate_probe(args)

    if args.command == "runtime-parity":
        from cotutorial.runtime_parity import handle_runtime_parity

        return handle_runtime_parity(args)

    if args.command == "from-oql":
        return _handle_from_oql(args)

    if args.command == "to-oql":
        return handle_to_oql(args)

    if args.command == "config-nl":
        return handle_config_nl(args)

    if args.command == "receipt":
        from cotutorial.run_receipt import verify_run_receipt

        report = verify_run_receipt(args.path)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            status = "OK" if report.get("ok") else "FAILED"
            print(f"[{status}] {report.get('path')}")
            print(f"digestMatches={report.get('digestMatches')} schemaMatches={report.get('schemaMatches')} steps={report.get('steps')} actor={report.get('actor')}")
            for error in report.get("errors") or []:
                print(f"  - {error}")
            print(report.get("note"))
        return 0 if report.get("ok") else 1

    if args.command == "catalog":
        if args.format in ("help-md", "help-json"):
            from cotutorial.catalog_help import render_help
            try:
                print(render_help(args.format))
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
            return 0
        from cotutorial.contracts import (
            build_a2a_agent_card,
            build_api_registry,
            build_mcp_tools,
            build_tutorial_json_schema,
        )

        if args.format == "gbnf":
            print(get_gbnf_grammar(), end="")
        elif args.format == "nl-api":
            print(json.dumps(get_api_registry(), indent=2, ensure_ascii=False))
        elif args.format == "federated":
            print(json.dumps(build_api_registry(federated=True), indent=2, ensure_ascii=False))
        elif args.format == "a2a":
            print(json.dumps(build_a2a_agent_card(), indent=2, ensure_ascii=False))
        elif args.format == "menu":
            from cotutorial.contracts import build_local_menu
            print(json.dumps(build_local_menu(), indent=2, ensure_ascii=False))
        elif args.format == "mcp":
            from cotutorial.mcp_server import SERVER_NAME, SERVER_VERSION
            print(json.dumps({"serverName": SERVER_NAME, "version": SERVER_VERSION,
                              "tools": build_mcp_tools(include_lockerless=True)}, indent=2, ensure_ascii=False))
        elif args.format == "json-schema":
            print(json.dumps(build_tutorial_json_schema(), indent=2, ensure_ascii=False))
        else:
            print(json.dumps({"operations": get_poa_operations()}, indent=2, ensure_ascii=False))
        return 0

    if args.command == "registry":
        if args.reg_command == "list":
            data = list_user_registry_tutorials(visibility=args.visibility, api_base=args.api_base)
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                for t in data.get("tutorials", []):
                    tid = t.get("id", "")
                    print(f"[{t.get('visibility', 'private')}] {tid} — {t.get('title', '')}")
                    print(f"  !cotutorial registry run {tid} --executor uribus --yes")
                    print(f"  curl -fsSL \"{args.api_base.rstrip('/')}/v1/user/tutorials/{tid}?format=shell\"")
            return 0
        if args.reg_command == "run":
            refuse_markdown_run(args.target)
            eff_reg_executor = str(args.executor or "standard")
            reg_auto_uses_twinerd = False
            reg_auto_routed_plan: Optional[Dict[str, Any]] = None
            if eff_reg_executor == "auto":
                try:
                    tut_reg_auto = plan_tutorial(args.target)[0]
                    reg_auto_routed_plan = select_tutorial_executor(
                        tut_reg_auto,
                        env=str(getattr(args, "env", "local") or "local"),
                        tab_url=getattr(args, "tab_url", None),
                        novnc_url=getattr(args, "novnc_url", None),
                    )
                    reg_auto_uses_twinerd = reg_auto_routed_plan["recommended_executor"] == "twinerd"
                except (TutorialNotFoundError, FileNotFoundError, ValueError):
                    reg_auto_routed_plan = None
                    reg_auto_uses_twinerd = False
            use_graph = bool(getattr(args, "graph", False) and not args.json)
            live_renderer = _graph_view().SplitGraphLiveRenderer(
                stream=sys.stdout,
                gui_enabled=(eff_reg_executor == "twinerd" or reg_auto_uses_twinerd or bool(getattr(args, "twinerd", False))),
                gui_mode=getattr(args, "gui_mode", None),
                color_mode=getattr(args, "theme", "auto"),
                x_split=getattr(args, "x_split", None),
                y_split=getattr(args, "y_split", 0.50),
            ) if use_graph else None
            if args.executor == "uribus":
                if args.human_step or args.receipt_out or args.allow_shell_probes:
                    print("--human-step, --receipt-out and --allow-shell-probes are not supported with --executor uribus; use --executor standard", file=sys.stderr)
                    return 2
                tut = plan_tutorial(args.target)[0]
                safe_target = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in args.target)[-80:]
                log_path = Path(args.uribus_log) if args.uribus_log else (
                    Path.home() / ".config" / "cotutorial" / "runs" / f"{safe_target}.uribus.jsonl"
                )
                tut, run, uribus_summary = execute_tutorial_uribus(
                    tut,
                    uribus_path=log_path,
                    dry_run=args.dry_run,
                    yes=args.yes,
                    grant_receipt=args.grant_receipt,
                    mark_human_done=args.human_done,
                    command_timeout=args.command_timeout,
                    urtlog_state_dir=(Path(args.urtlog_state).expanduser() if args.urtlog_state else None),
                    on_step_event=(live_renderer.handle_event if live_renderer else None),
                )
                if args.save_portal:
                    save_executed_run_to_portal(tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-registry")
                reg_uribus_gui_st = live_renderer.gui_state if live_renderer else None
                export_lines, export_paths = _emit_tui_exports(args, tut, run, gui_state=reg_uribus_gui_st)
                if args.json:
                    reg_obj: Dict[str, Any] = {"tutorial": tut.to_dict(), "run": run.to_dict(), "uribus": uribus_summary}
                    if export_paths:
                        reg_obj["tui_exports"] = export_paths
                    print(json.dumps(reg_obj, indent=2, ensure_ascii=False))
                elif use_graph:
                    print(_graph_view().format_run_report_graph(
                        tut, run, extra_log_lines=(export_lines or None),
                        gui_state=reg_uribus_gui_st,
                        color_mode=getattr(args, "theme", "auto"),
                        gui_mode=getattr(args, "gui_mode", None),
                        x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
                    ))
                else:
                    print(format_run_report(tut, run))
                    for line in export_lines:
                        print(line)
                return _run_exit_code(run.overall_status, dry_run=bool(getattr(args, "dry_run", False)))
            tut, run = _run_with_browser(
                args, args.target,
                dry_run=args.dry_run,
                yes=args.yes,
                grant_receipt=args.grant_receipt,
                mark_human_done=args.human_done,
                human_steps=tuple(args.human_step),
                receipt_out=args.receipt_out,
                allow_shell_probes=args.allow_shell_probes,
                executor=eff_reg_executor,
                allowed_commands=tuple(args.cmd),
                probe_overrides=tuple(args.probe),
                command_timeout=args.command_timeout,
                tab_url=args.tab_url,
                tab_index=args.tab_index,
                tab_match=args.tab_match,
                browser=args.browser,
                novnc_url=args.novnc_url,
                transfer_session=not bool(args.no_transfer_session),
                vm=args.vm,
                connector=args.connector,
                cdp_port=(args.cdp_port if (eff_reg_executor == "twinerd" or reg_auto_uses_twinerd) and args.cdp_port != 9222 else 0),
                on_step_event=(live_renderer.handle_event if live_renderer else None),
                share_twinerd=bool(getattr(args, "share_twinerd", False)),
                share_scope=str(getattr(args, "share_scope", "") or ""),
                share_users=_parse_share_users(getattr(args, "share_users", "")),
                share_access=str(getattr(args, "share_access", "view") or "view"),
                surface=str(getattr(args, "surface", "auto") or "auto"),
                env=str(getattr(args, "env", "local") or "local"),
                env_target=getattr(args, "env_target", None),
                routed_plan=reg_auto_routed_plan,
            )
            if args.save_portal:
                save_executed_run_to_portal(tut.to_dict(), run_state=run.to_dict(), api_base=args.api_base, source="cotutorial-registry")
            gui_st = dict(live_renderer.gui_state) if live_renderer else {}
            export_lines, export_paths = _emit_tui_exports(args, tut, run, gui_state=(gui_st or None))
            if args.json:
                reg_payload: Dict[str, Any] = {"tutorial": tut.to_dict(), "run": run.to_dict()}
                if export_paths:
                    reg_payload["tui_exports"] = export_paths
                print(json.dumps(reg_payload, indent=2, ensure_ascii=False))
            elif use_graph:
                extra_lines = _collect_twinerd_live_links(
                    run,
                    gui_state=gui_st,
                    executor=eff_reg_executor,
                    share_requested=bool(getattr(args, "share_twinerd", False)),
                )
                extra_lines.extend(export_lines)
                if run.overall_status != "completed":
                    extra_lines.append(_registry_invocation_hint(args.target, tut, args))
                for entry in _unused_allowlist_entries(tut, args.cmd):
                    extra_lines.append(f'note: --cmd entry matched no step and ran nothing: "{entry}"')
                print(_graph_view().format_run_report_graph(
                    tut, run, extra_log_lines=extra_lines, gui_state=(gui_st or None),
                    color_mode=getattr(args, "theme", "auto"),
                    gui_mode=getattr(args, "gui_mode", None),
                    x_split=getattr(args, "x_split", None), y_split=getattr(args, "y_split", 0.50),
                ))
            else:
                print(format_run_report(tut, run))
                for line in export_lines:
                    print(line)
                for link_line in _collect_twinerd_live_links(
                    run,
                    executor=eff_reg_executor,
                    share_requested=bool(getattr(args, "share_twinerd", False)),
                ):
                    print(link_line)
                if run.overall_status != "completed":
                    print(_registry_invocation_hint(args.target, tut, args))
                for entry in _unused_allowlist_entries(tut, args.cmd):
                    print(f'note: --cmd entry matched no step and ran nothing: "{entry}"')
            return _run_exit_code(run.overall_status, dry_run=bool(getattr(args, "dry_run", False)))
        if args.reg_command == "save":
            from cotutorial.twinerd_executor import encode_twinerd_action_command, parse_cli_action_json

            steps: List[Dict[str, Any]] = []
            if args.tutorial_file:
                tut_doc = json.loads(Path(args.tutorial_file).read_text(encoding="utf-8"))
                for idx, raw_step in enumerate(tut_doc.get("steps") or []):
                    if not isinstance(raw_step, dict):
                        continue
                    s_actions = [a for a in (raw_step.get("actions") or []) if isinstance(a, dict)]
                    bangs: List[str] = list(raw_step.get("bang_commands") or [])
                    cmd_val = str(raw_step.get("command") or "")
                    for act_item in s_actions:
                        if act_item.get("action"):
                            bangs.append(encode_twinerd_action_command(act_item))
                    if not cmd_val and bangs:
                        cmd_val = bangs[0]
                    step_payload: Dict[str, Any] = {
                        "id": str(raw_step.get("id") or f"step-{idx + 1}"),
                        "title": str(raw_step.get("title") or f"Step {idx + 1}"),
                        "actor": str(raw_step.get("actor") or "machine"),
                        "description": str(raw_step.get("description") or ""),
                    }
                    if cmd_val:
                        step_payload["command"] = cmd_val
                    if bangs:
                        step_payload["bang_commands"] = bangs
                    if raw_step.get("bang_links"):
                        step_payload["bang_links"] = list(raw_step["bang_links"])
                    if args.tab_url and idx == 0 and not step_payload.get("bang_links"):
                        step_payload["bang_links"] = [str(args.tab_url)]
                    steps.append(step_payload)
            else:
                parsed_actions = [parse_cli_action_json(a) for a in (args.action or [])]
                if args.tab_url and parsed_actions and not any(
                    str(a.get("action") or "").strip().lower() == "navigate" for a in parsed_actions
                ):
                    parsed_actions.insert(0, {"action": "navigate", "url": str(args.tab_url)})
                encoded_actions = [encode_twinerd_action_command(a) for a in parsed_actions]
                all_cmds = list(args.cmd or []) + encoded_actions
                if not all_cmds:
                    all_cmds = ["cotutorial doctor --json"]
                for i, c in enumerate(all_cmds):
                    st_item: Dict[str, Any] = {
                        "id": f"step-{i + 1}",
                        "title": f"Step {i + 1}",
                        "command": c,
                        **({"actor": "machine", "kind": "write"} if c.startswith("twinerd-action") else {}),
                        **({"expect_exit": args.expect_exit} if args.expect_exit is not None else {}),
                    }
                    if args.tab_url and i == 0 and not c.startswith("twinerd-action"):
                        st_item["bang_links"] = [str(args.tab_url)]
                    steps.append(st_item)
            saved = save_user_registry_tutorial(
                {"id": args.id, "title": args.title, "summary": args.summary or args.title, "steps": steps},
                visibility=args.visibility,
                scope=args.scope,
                category=args.category,
                api_base=args.api_base,
            )
            stored_id = str((saved or {}).get("id") or "").strip()
            if stored_id and stored_id != args.id:
                print(
                    f"warning: the registry stored this tutorial as '{stored_id}', not '{args.id}'. "
                    "The server redacts secret-looking substrings (an 'sk-' fragment) in identifiers, "
                    "so the entry is not addressable by the id you asked for (REG-001). "
                    "Re-save with an id that avoids an 'sk-' fragment, e.g. underscores.",
                    file=sys.stderr,
                )
            effective_id = stored_id or args.id
            if args.json:
                print(json.dumps(saved, indent=2, ensure_ascii=False))
            else:
                print(f"Saved registry tutorial: {effective_id} ({args.visibility})")
                print(f"!cotutorial run {effective_id}")
            return 0

    if args.command == "queue":
        from cotutorial.queue_cli import dispatch_queue

        return dispatch_queue(args, command_attr="queue_command")

    if args.command == "surfaces":
        from cotutorial.surface_executor import discover_surfaces

        info = discover_surfaces(env=args.env, target=args.target)
        if args.json:
            print(json.dumps(info, indent=2, ensure_ascii=False))
        else:
            for sname, sdata in info["surfaces"].items():
                print(f"{sname.upper()}: available={sdata['available']} backends={sdata['backends']}")
            envs = [k for k, v in info["environments"].items() if v.get("available")]
            print(f"Environments available: {', '.join(envs)}")
        return 0

    if args.command == "mcp":
        from cotutorial.mcp_server import serve_mcp_stdio

        catalog = None
        if args.registry:
            try:
                from cotutorial.repo_registry import build_diagnostic_catalog, load_repo_registry

                catalog = build_diagnostic_catalog(load_repo_registry(args.registry))
            except (OSError, ValueError, KeyError) as exc:
                print(f"invalid_repo_registry: {exc}", file=sys.stderr)
                return 2
        return serve_mcp_stdio(profile="local" if args.local else "full", catalog=catalog)

    if args.command == "ecosystem":
        ws = Path(args.workspace) if getattr(args, "workspace", "") else None
        if args.eco_command == "status":
            st = discover_ecosystem_status(ws)
            if args.json:
                print(json.dumps(st, indent=2, ensure_ascii=False))
            else:
                print(f"Ecosystem root: {st['cotutorial_root']}")
                print(f"  personauth: logged_in={st['personauth']['logged_in']} email={st['personauth'].get('email')}")
                print(f"  lockerless: available={st['lockerless']['available']} entries={st['lockerless']['entry_count']}")
                print(f"  tellmesh:   twinerd={st['tellmesh']['twinerd_available']} targets={st['tellmesh']['target_count']} kvm={st['tellmesh']['kvm_connector']}")
                print(f"  oqllm:      base={st['oqllm']['base']} token={st['oqllm']['token_configured']}")
                print(f"  dockuri:  manifest={st['dockuri']['manifest_present']} procs={st['dockuri']['procedure_count']} workspace={st['dockuri']['workspace_present']}")
                print(f"  taskand:  workspace={st['taskand']['workspace_present']} schema={st['taskand']['dag_export_schema']}")
                print(f"  paxlet:   workspace={st['paxlet']['workspace_present']} entrypoint={st['paxlet']['registry_entrypoint']}")
                print(f"  subactor: workspace={st['subactor']['workspace_present']} runs={st['subactor']['recovery_run_count']} validator={bool(st['subactor']['validator_script'])}")
            return 0
        if args.eco_command == "procedures":
            procs = list_dockuri_procedures(query=args.query, workspace_root=ws)
            if args.json:
                print(json.dumps({"procedures": procs}, indent=2, ensure_ascii=False))
            else:
                for p in procs:
                    print(f"[{p['kind']}] {p['uri']} — {p['desc']}")
            return 0

    if args.command == "access":
        find_args: List[str] = list(args.query or [])
        if args.markdown:
            find_args.append("--markdown")
        if args.table:
            find_args.append("--table")
        if args.json:
            find_args.append("--json")
        if args.select is not None:
            find_args.extend(["--select", str(args.select)])
        if args.ssh_authorize:
            find_args.append("--ssh-authorize")
        res = run_lockerless_access(find_args)
        if res["status"] == "unavailable":
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(res["stderr"], file=sys.stderr)
            return 2
        if res["stdout"]:
            print(res["stdout"], end="")
        if res["stderr"]:
            print(res["stderr"], end="", file=sys.stderr)
        return int(res["returncode"])

    if args.command == "doctor":
        vinfo, creds, lockerless, tw = probe_version(), load_credentials(), list_lockerless_metadata(), discover_twinerd_targets()
        report = {
            "version": vinfo,
            "personauth": {"logged_in": bool(creds and creds.get("access_token")), "email": (creds or {}).get("email")},
            "oqllm": {"base": resolve_oqllm_base(), "token_configured": bool(resolve_oqllm_token())},
            "lockerless": {"available": lockerless.get("available"), "entry_count": len(lockerless.get("entries", []))},
            "twinerd": {"available": tw.get("available"), "targets": len(tw.get("targets", [])), "kvm_connector": tw.get("kvm_connector_available")},
        }
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(format_version_output())
            print(f"PersonAuth: logged_in={report['personauth']['logged_in']} email={report['personauth']['email']}")
            print(f"OQLLM: base={report['oqllm']['base']} token_configured={report['oqllm']['token_configured']}")
            print(f"Lockerless: available={report['lockerless']['available']} entries={report['lockerless']['entry_count']}")
            print(f"Twinerd: available={report['twinerd']['available']} targets={report['twinerd']['targets']} kvm_connector={report['twinerd']['kvm_connector']}")
        return 0 if vinfo["native"].get("mode") != "error" else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
