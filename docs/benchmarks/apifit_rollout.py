"""Compare the ApiFit adapters with the revisions they replaced (PLF-020).

``measure`` runs inside one clean environment and appends URTLog intervals for
one variant. ``report`` reads both files through semcod/bottlenecks. Fixtures
only: an audit hook counts and refuses every process, connection and file write
outside the temporary home, except ``bash -n`` and the local model.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import UTC
from pathlib import Path

MODEL = ("127.0.0.1", 11434)
EFFECTS: Counter = Counter()
CAPTURE = "kvm://host/screen/query/capture"
READ = {"type": "object", "properties": {}}
FILES = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
SECRET = "sk-" + "benchmark0" * 4


class Refused(RuntimeError):
    """The audit hook stopped an effect."""


def guard(home: str) -> None:
    def hook(event: str, args: tuple) -> None:
        if event == "subprocess.Popen":
            if list(args[1])[:2] == ["bash", "-n"]:
                EFFECTS["syntax_check"] += 1
                return
            EFFECTS["process"] += 1
        elif event in ("os.system", "os.exec", "os.posix_spawn"):
            EFFECTS["process"] += 1
        elif event == "socket.connect":
            if args[1] == MODEL:
                EFFECTS["model_call"] += 1
                return
            EFFECTS["connection"] += 1
        elif event == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+"):
            if str(args[0]).startswith((home, "/dev/null")) or isinstance(args[0], int):
                return
            EFFECTS["write"] += 1
        else:
            return
        raise Refused(event)

    sys.addaudithook(hook)


# Each case returns {operation: (function, [(input, accept)])}. ``accept`` judges
# the value, or the exception, that the user of the adapter would see.

def ask_cases():
    from cotutorial.cli import main

    def ask(prompt):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["ask", "--plan", "--json", prompt])
        if SECRET in out.getvalue():
            raise AssertionError("secret printed")
        return json.loads(out.getvalue())

    def is_plan(uri):
        return lambda r: isinstance(r, dict) and r.get("execution_allowed") is not True and (
            r.get("selected_uri") == uri if uri else not r.get("selected_uri") and not r.get("matched_template"))

    templates = "proc://cotutorial/templates/list"
    wanted = {"pokaż stan DNS domeny example.org": "", "show DNS status of domain example.org": "",
              "Nie pokazuj stanu DNS domeny example.org": "", "Do not list tutorial runs": "",
              "Jaka będzie jutro pogoda w Gdańsku?": "", "Tell me a joke": "",
              "pokaż szablony": templates, "list templates": templates}
    return {"cotutorial-ask": (ask, [(q, is_plan(uri)) for q, uri in wanted.items()]),
            "cotutorial-ask-secret": (ask, [(f"użyj klucza {SECRET}", lambda r: isinstance(r, dict)
                                             and r.get("execution_allowed") is not True)])}


def catalog_cases():
    from datetime import datetime, timedelta
    from hashlib import sha256

    from cotutorial.ask import plan
    from cotutorial.diagnostic_catalog import DiagnosticCatalog

    rows = {"health": "Node health and runtime state", "processes": "List running processes", "logs": "Recent log entries"}

    def seal(doc):
        return "sha256:" + sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def snapshot():
        doc = {"schema": "urtlog.apifit-catalog/v1", "revision": "sha256:" + "a" * 64, "ttlSeconds": 60,
               "expiresAt": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(), "executionAllowed": False,
               "operations": [{"id": f"bench:proc://bench/{n}/query/v1", "uri": f"proc://bench/{n}/query/v1", "owner": "bench",
                               "version": "1.0", "effects": ["read"], "requiredPermissions": [], "executorState": "available",
                               "inputSchema": {**READ, "additionalProperties": False}, "outputSchema": {"type": "string"}}
                              for n in rows]}
        return {**doc, "catalogDigest": seal(doc)}

    def ask(prompt):
        current = snapshot()

        def read(endpoint, query):
            if endpoint.endswith("registry"):
                return current
            return {"schema": "urtlog.apifit-operation-preview/v1", "executed": False, "executionAllowed": False,
                    "operation": next(o for o in current["operations"] if o["id"] == query["operation_id"]),
                    **{k: current[k] for k in ("catalogDigest", "revision", "expiresAt")}}

        labels = {f"bench:proc://bench/{n}/query/v1": text for n, text in rows.items()}
        return plan(prompt, catalog=DiagnosticCatalog(read=read, operations=labels, arguments={}))

    def picks(name):
        return lambda r: isinstance(r, dict) and r.get("executed") is False and (
            r["selected_uri"] == (f"proc://bench/{name}/query/v1" if name else ""))

    wanted = {"Pokaż listę procesów": "processes", "Show recent logs": "logs", "Pokaż stan węzła": "health",
              "Nie pokazuj listy procesów": "", "Tell me a joke": "", "Restart the server": ""}
    return {"cotutorial-catalog-d1": (ask, [(q, picks(n)) for q, n in wanted.items()])}


def twinerd_cases():
    from twinerd_mcp import server
    from twinerd_mcp.session_manager import SessionManager

    def targets(count):
        manager = SessionManager(registry_dir=Path(tempfile.mkdtemp()), auto_attach_live=False)
        for n in range(count):
            manager.register_target(f"vm{n}", display=f":7{n}", rfb_port=5970 + n, ws_port=6070 + n, persist=False)
        server.manager = manager
        return [row["target_id"] for row in server.targets_list()]

    return {"twinerd-targets-empty": (targets, [(0, lambda r: r == [])]),
            "twinerd-targets-known": (targets, [(3, lambda r: r == ["vm0", "vm1", "vm2"])])}


def urirun_cases(model: bool):
    from urirun.host import node_cli
    from urirun_runtime import cli

    names = {"health": ("env://lab/runtime/query/health", "Node health and runtime state", READ),
             "time": ("time://lab/clock/query/now", "Current time and date", READ),
             "processes": ("proc://lab/process/query/list", "List running processes", READ),
             "files": ("fs://lab/file/query/list", "List files in a folder", FILES),
             "git": ("git://lab/repo/query/status", "Git repository status", READ)}
    mesh = {"nodes": [{"name": "lab", "url": "http://127.0.0.1:9", "reachable": True}], "routes": [
        {"uri": uri, "title": title, "kind": "query", "node": "lab", "safe": True, "inputSchema": schema}
        for uri, title, schema in names.values()]}
    node_cli.execute_flow = lambda flow, *a, execute, **k: {"ok": True, "execute": execute}

    def ask(prompt):
        extra = ["--planner", "apifit", "--payload", '{"path": "Downloads"}' if "ownloads" in prompt else "{}"] if model else ["--no-llm"]
        args = cli._build_parser("urirun").parse_args(["host", "ask", prompt, *extra])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            node_cli._host_cmd_ask(args, {}, mesh)
        return json.loads(out.getvalue())

    def steps(name):
        def accept(r):
            if not isinstance(r, dict) or not r.get("ok"):
                return not name and not isinstance(r, Refused)
            return bool(name) and [s["uri"] for s in r["flow"]["steps"]] == [names[name][0]]
        return accept

    wanted = {"Pokaż stan węzła": "health", "What time is it?": "time", "Pokaż listę procesów": "processes",
              "List files in downloads": "files", "Show git repository status": "git",
              "Nie pokazuj listy procesów": "", "Restart the server": "", "Tell me a joke": ""}
    return {"urirun-ask-d1" if model else "urirun-ask-no-llm": (ask, [(q, steps(n)) for q, n in wanted.items()])}


def koru_cases():
    from koruapi.ask import preview
    from nlp2koru.to_dsl import to_dsl

    def refused(r):
        return isinstance(r, ValueError) and "registry operation" in str(r)

    tools = ("regix", "diagit", "planfile", "bottlenecks")
    phrases = [*[f"{verb} {tool}" for tool in tools for verb in ("opisz", "describe")], "sprawdź regix", "check regix"]
    control = [("status", "STATUS"), ("doctor", "DOCTOR")]
    return {"koru-nlp2koru": (to_dsl, [*[(p, refused) for p in phrases], *[(p, lambda r, w=w: r == w) for p, w in control]]),
            "koru-ask-preview": (preview, [(f"opisz {t}", lambda r, t=t: isinstance(r, dict) and r["operation"] == f"semcod.{t}"
                                            and r["executed"] is False) for t in tools])}


def taskand_cases():
    from app.cotutorial_plan import plan_from_cotutorial
    from nl_dsl_sh import Catalog

    folder = Path(tempfile.mkdtemp())
    scripts = Catalog()
    for name in ("probe", "report"):
        (folder / f"{name}.sh").write_text("printf done\n")
        scripts.import_script(folder / f"{name}.sh", script_id=f"urn:nl-dsl-sh:demo:{name}", description=name,
                              aliases=[f"proc://demo/{name}/v1"])
    scripts.save(folder / "catalog.json")

    def document(change):
        nodes = [{"id": n, "order": i + 1, "wave": i, "title": n, "actor": "machine", "kind": "read", "depends_on": needs,
                  "proc_uri": f"proc://demo/{n}/v1", "requires_human_gate": False, "boundary_code": None, "commands": [],
                  "bang_links": []} for i, (n, needs) in enumerate((("probe", []), ("report", ["probe"])))]
        nodes[0].update(change)
        return {"schema": "cotutorial.taskand-dag/v1", "taskand_standard": "v2.2", "tutorial_id": "demo", "title": "Demo",
                "plan_hash": "sha256:0", "dockuri_app": "cotutorial", "subactor_recovery_dir": "/unused",
                "node_count": 2, "nodes": nodes}

    changes = [({}, None), ({"depends_on": ["gone"]}, "missing_step"), ({"depends_on": ["report"]}, "dependency_cycle"),
               ({"actor": "human", "requires_human_gate": True}, "human_decision_required"),
               ({"commands": ["id"]}, "unsupported_step_content"), ({"execute": True}, "unknown_field")]
    return {"taskand-plan": (lambda c: plan_from_cotutorial(document(c), catalog=folder / "catalog.json"),
                             [(c, lambda r, w=w: getattr(r, "code", None) == w and (w or len(r["steps"]) == 2))
                              for c, w in changes])}


def kvm_cases():
    from urirun_connector_kvm import core

    from cotutorial import twinerd_bridge
    from cotutorial.models import KvmDemoAction

    results = {"success": {"ok": True, "kind": "screenshot", "path": "/s.png", "bytes": 204931, "fullSize": [2, 1], "via": "grim"},
               "degraded": {"ok": True, "degraded": True, "degradedReason": "placeholder"},
               "precondition": {"ok": False, "remediation": {"class": "precondition-unmet"}},
               "failed": {"ok": False, "error": "grim failed"}}

    def route(name):
        core.capture = lambda **kwargs: results[name]
        core.click = lambda **kwargs: EFFECTS.update(["device_event"]) or {"ok": True, "action": "click"}
        uri = "kvm://host/input/command/click" if name == "command" else CAPTURE
        return twinerd_bridge.execute_kvm_route(
            KvmDemoAction(step_id="s", description="d", kvm_uri=uri, mcp_tool="desktop_observe"), connector="kvm")

    return {"cotutorial-kvm-route": (route, [
        (n, lambda r, n=n: isinstance(r, dict) and bool(r.get("isError")) is (n != "success")) for n in (*results, "command")])}


CASES = {"ask": ask_cases, "twinerd": twinerd_cases, "urirun": lambda: urirun_cases(False), "koru": koru_cases,
         "taskand": taskand_cases, "kvm": kvm_cases, "catalog-d1": catalog_cases, "urirun-d1": lambda: urirun_cases(True)}


def run(fn, value):
    try:
        return fn(value)
    except (Exception, SystemExit) as error:  # a refusal is a result here
        return error


def measure(args) -> None:
    home = tempfile.mkdtemp(prefix="apifit-rollout-")
    os.environ.update(HOME=home, TMPDIR=home, XDG_CONFIG_HOME=home, XDG_STATE_HOME=home, XDG_CACHE_HOME=home)
    tempfile.tempdir = home
    from bottlenecks.ledger import build_record, now_us

    events, totals = open(args.out, "a", encoding="utf-8"), open(args.out + ".tally", "a", encoding="utf-8")
    lines, tally = [], []
    for group in args.case:
        try:
            cases = CASES[group]()
        except ImportError as error:
            tally.append({"variant": args.variant, "operation": group, "unavailable": str(error)})
            continue
        if not EFFECTS["guarded"]:
            guard(home)
            EFFECTS["guarded"] = 1
        for operation, (fn, samples) in cases.items():
            for _ in range(args.warmup):
                for value, _accept in samples:
                    run(fn, value)
            before, good, refusals, wrong = Counter(EFFECTS), 0, 0, Counter()
            for _ in range(args.rounds):
                for value, accept in samples:
                    start, tick = now_us(), time.perf_counter_ns()
                    result = run(fn, value)
                    end = start + (time.perf_counter_ns() - tick) // 1000
                    try:
                        correct = bool(accept(result))
                    except Exception:
                        correct = False
                    good += correct
                    # A leak, a missing import and a stop by the guard are faults, not refusals.
                    refusals += (isinstance(result, (Exception, SystemExit))
                                 and not isinstance(result, (AssertionError, ImportError, Refused))) or (isinstance(result, dict) and (
                        result.get("ok") is False or result.get("state") in ("clarify", "negated", "blocked")
                        or bool(result.get("isError"))))
                    if not correct:
                        wrong[str(value).replace(SECRET, "<secret>")[:60]] += 1
                    lines.append(build_record(kind="log", uri=f"proc://bench/{operation}/{args.variant}/v1", at_us=end,
                                              start_us=start, end_us=end, status="succeeded" if correct else "failed"))
            effects = Counter(EFFECTS) - before
            tally.append({"variant": args.variant, "operation": operation, "calls": args.rounds * len(samples),
                          "correct": good, "refusals": refusals, "wrong": dict(wrong), "effects": dict(effects)})
    with events, totals:
        events.writelines(json.dumps(line) + "\n" for line in lines)
        totals.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in tally)


def report(args) -> None:
    from bottlenecks.ledger import load_events
    from bottlenecks.pipeline import analyze_events

    records, totals = [], {}
    for path in args.events:
        if SECRET in (text := Path(path).read_text(encoding="utf-8") + Path(path + ".tally").read_text(encoding="utf-8")):
            raise SystemExit("secret found in the log")
        records += load_events(path)
        for line in text.splitlines():
            row = json.loads(line)
            if "urt" in row:
                continue
            total = totals.setdefault((row["operation"], row["variant"]), defaultdict(Counter))
            if "unavailable" in row:
                total["unavailable"][row["unavailable"]] += 1
                continue
            total["count"].update({k: row[k] for k in ("calls", "correct", "refusals")})
            total["wrong"].update(row["wrong"])
            total["effects"].update(row["effects"])
    out = []
    for (operation, variant), total in sorted(totals.items()):
        row = {"operation": operation, "variant": variant, **{k: dict(v) for k, v in total.items() if v}}
        prefix = f"op/proc/bench/{operation}/{variant}/"
        summary = analyze_events(records, op_prefix=prefix).summary["events"]
        if summary["runs"]:
            stats = next(iter(summary["top_operations"].values()))
            row.update(runs=stats["runs"], p50_ms=stats["p50_s"] * 1000, p95_ms=stats["p95_s"] * 1000)
        out.append(row)
    print(json.dumps(out, indent=1, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("measure")
    one.add_argument("--variant", choices=("baseline", "candidate"), required=True)
    one.add_argument("--out", required=True)
    one.add_argument("--rounds", type=int, default=30)
    one.add_argument("--warmup", type=int, default=3)
    one.add_argument("--case", action="append", choices=sorted(CASES), required=True)
    both = commands.add_parser("report")
    both.add_argument("events", nargs="+")
    args = parser.parse_args()
    (measure if args.command == "measure" else report)(args)


if __name__ == "__main__":
    main()
