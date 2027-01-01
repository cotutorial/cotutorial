"""Tests for 5-mode UriBus runtime, VM Chrome CDP launcher, and tellmesh-jetson-orin-to-oqllm scenario."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import generate_tutorial, get_template, load_builtin_templates
from cotutorial.twinerd_bridge import launch_vm_browser_with_cdp
from cotutorial.uribus_runtime import (
    URTLOG_RECORD_SCHEMA,
    _execute_mutating_step,
    build_uribus_record,
    dispatch_uri_action,
    emit_tutorial_uribus_jsonl,
    execute_tutorial_uribus,
    main as uribus_cli_main,
)


def test_uribus_scenario_merges_into_templates_without_changing_v1_hashes() -> None:
    templates = load_builtin_templates()
    ids = {t["id"] for t in templates}
    assert "tellmesh-jetson-orin-to-oqllm" in ids
    assert "github-app-install-lockerless" in ids

    v1 = generate_tutorial("github-app-install-lockerless", template_id="github-app-install-lockerless", use_llm=False)
    h1 = v1.compute_plan_hash()
    assert len(h1) == 64
    assert any("--field client_id" in c for c in v1.steps[1].bang_commands)
    assert v1.steps[2].probe["required_fields"] == ["client_id", "private_key"]

    tpl_dict = get_template("tellmesh-jetson-orin-to-oqllm")
    assert tpl_dict is not None
    tut = Tutorial.from_dict(tpl_dict)
    waves = tut.validate()
    assert len(waves) == 5
    assert tut.steps[0].sensors
    assert tut.steps[0].triggers
    assert tut.steps[2].actions[0]["fallback_uri"] == "browser://kvm/page/command/navigate"


def test_emit_uribus_jsonl_template_and_plan_modes(tmp_path: Path) -> None:
    tut = generate_tutorial("tellmesh-jetson-orin-to-oqllm", template_id="tellmesh-jetson-orin-to-oqllm", use_llm=False)

    tpl_path = tmp_path / "scenario.template.uribus.jsonl"
    tpl_meta = emit_tutorial_uribus_jsonl(tut, tpl_path, mode="template", device_id="jetson-867e")
    assert tpl_meta["mode"] == "template"
    tpl_rows = [json.loads(line) for line in tpl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert all(r["schema"] == URTLOG_RECORD_SCHEMA for r in tpl_rows)
    kinds = {r["kind"] for r in tpl_rows}
    assert kinds == {"template", "sensor", "trigger"}
    assert any(r["dsl"].startswith("TEMPLATE ") for r in tpl_rows)
    assert any(r["dsl"].startswith("SENSOR ") for r in tpl_rows)
    assert any(r["dsl"].startswith("TRIGGER ") for r in tpl_rows)

    plan_path = tmp_path / "scenario.plan.uribus.jsonl"
    plan_meta = emit_tutorial_uribus_jsonl(tut, plan_path, mode="plan", device_id="jetson-867e", run_id="run_demo_1")
    assert plan_meta["mode"] == "plan"
    plan_rows = [json.loads(line) for line in plan_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(r["kind"] == "intent" and r["dsl"].startswith("PLAN ") for r in plan_rows)


def test_dispatch_shell_script_uses_bash_and_payload_timeout(monkeypatch) -> None:
    calls = {}

    def fake_run(cmd, **kwargs):
        calls["cmd"] = cmd
        calls["timeout"] = kwargs.get("timeout")
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr("cotutorial.uribus_runtime.subprocess.run", fake_run)
    result = dispatch_uri_action(
        {
            "uri": "shell://local/exec",
            "payload": {"command": "set -e\necho ok", "shell": True, "timeout_seconds": 42},
        },
        dry_run=False,
        yes=True,
    )
    assert result["status"] == "passed"
    assert calls["cmd"][:2] == ["bash", "-c"]
    assert calls["timeout"] == 42.0


def test_dispatch_shell_script_timeout_is_bounded(monkeypatch) -> None:
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout"))

    monkeypatch.setattr("cotutorial.uribus_runtime.subprocess.run", fake_run)
    result = dispatch_uri_action(
        {
            "uri": "shell://local/exec",
            "payload": {"command": "sleep 5", "shell": True, "timeout_seconds": 1},
        },
        dry_run=False,
        yes=True,
    )
    assert result["status"] == "failed"
    assert "timed out" in result["message"]


def test_execute_tutorial_uribus_dry_run_redacts_secrets_and_pauses_at_human(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(
        "cotutorial.uribus_runtime.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "default", "novnc_url": "http://127.0.0.1:40401/vnc.html"}]},
    )

    tut = generate_tutorial("tellmesh-jetson-orin-to-oqllm", template_id="tellmesh-jetson-orin-to-oqllm", use_llm=False)
    log_path = tmp_path / "exec.uribus.jsonl"
    _tut, run, summary = execute_tutorial_uribus(tut, uribus_path=log_path, vm="default", cdp_port=9222, dry_run=True)

    assert run.overall_status == "awaiting_human"
    assert summary["emitted_plan_events"] >= 5
    assert summary["appended_live_events"] >= 3
    rows = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    emitted_kinds = {r["kind"] for r in rows}
    assert {"template", "intent", "sensor", "trigger", "log"}.issubset(emitted_kinds)

    # Secret redaction check inside UriBus record builder
    redacted_rec = build_uribus_record(
        kind="log",
        uri="shell://local/exec",
        summary="token sk-supersecret1234567890 leaked?",
        metadata={"note": "ghp_0123456789abcdefghijklmnopqrstuvwxyz"},
    )
    serialized = json.dumps(redacted_rec)
    assert "sk-supersecret1234567890" not in serialized
    assert "ghp_0123456789abcdefghijklmnopqrstuvwxyz" not in serialized


def test_launch_vm_browser_with_cdp_plan_and_module_cli(tmp_path: Path, capsys) -> None:
    snap_dir = tmp_path / "chrome-snap"
    plan = launch_vm_browser_with_cdp(vm="default", snapshot_dir=str(snap_dir), url="https://user.oqllm.com", cdp_port=9222, execute=False)
    assert plan["schema"] == "cotutorial.vm-browser-cdp/v1"
    assert plan["status"] == "planned"
    assert plan["cdp_url"] == "http://127.0.0.1:9222"
    assert "--remote-debugging-port=9222" in plan["command"]
    assert f"--user-data-dir={snap_dir}" in plan["command"]

    out_jsonl = tmp_path / "cli.uribus.jsonl"
    assert uribus_cli_main(["emit", "tellmesh-jetson-orin-to-oqllm", "--out", str(out_jsonl), "--mode", "template"]) == 0
    capsys.readouterr()
    assert out_jsonl.is_file()

    assert uribus_cli_main(["launch-browser", "--vm", "default", "--snapshot", str(snap_dir), "--cdp-port", "9222", "--json"]) == 0
    cli_cdp = json.loads(capsys.readouterr().out)
    assert cli_cdp["cdp_port"] == 9222

    # Smoke invoke `python -m cotutorial.uribus_runtime run ... --dry-run`
    src_root = Path(__file__).resolve().parents[1] / "src"
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(filter(None, [str(src_root), os.environ.get("PYTHONPATH", "")])),
        COTUTORIAL_RUNS_DIR=str(tmp_path / "runs"),
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "cotutorial.uribus_runtime",
            "run",
            "tellmesh-jetson-orin-to-oqllm",
            "--uribus-log",
            str(tmp_path / "subproc.uribus.jsonl"),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["schema"] == "cotutorial.uribus-run/v1"


def test_cli_plan_emit_uribus_run_resume_and_twinerd_launch_browser(tmp_path: Path, monkeypatch, capsys) -> None:
    from cotutorial.cli import main as cotutorial_cli_main

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "cli-runs"))
    monkeypatch.setattr(
        "cotutorial.uribus_runtime.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "default", "novnc_url": "http://127.0.0.1:40401/vnc.html"}]},
    )

    emit_file = tmp_path / "cli-plan.uribus.jsonl"
    assert cotutorial_cli_main(["plan", "tellmesh-jetson-orin-to-oqllm", "--emit-uribus", str(emit_file), "--uribus-mode", "template", "--json"]) == 0
    plan_out = json.loads(capsys.readouterr().out)
    assert plan_out["uribus_emit"]["mode"] == "template"
    assert emit_file.is_file()

    run_log = tmp_path / "cli-run.uribus.jsonl"
    rc1 = cotutorial_cli_main(["run", "tellmesh-jetson-orin-to-oqllm", "--executor", "uribus", "--uribus-log", str(run_log), "--dry-run", "--json"])
    assert rc1 == 2  # paused awaiting human boundary step-3
    run1_out = json.loads(capsys.readouterr().out)
    run_id = run1_out["run"]["run_id"]
    assert run1_out["uribus"]["decision_loop"]["accepted"] is True

    rc2 = cotutorial_cli_main(["run", "--executor", "uribus", "--resume", run_id, "--human-done", "--uribus-log", str(run_log), "--dry-run", "--json"])
    assert rc2 == 0
    run2_out = json.loads(capsys.readouterr().out)
    assert run2_out["run"]["overall_status"] == "completed"

    assert cotutorial_cli_main(["twinerd", "launch-browser", "--vm", "default", "--cdp-port", "9222", "--json"]) == 0
    lb_out = json.loads(capsys.readouterr().out)
    assert "--remote-debugging-port=9222" in lb_out["command"]
    assert "--no-sandbox" in lb_out["command"]


def test_github_app_template_emits_all_5_modes_upcoming_grants_and_step4_dry_run(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(
        "cotutorial.uribus_runtime.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "default", "display": ":130", "novnc_url": "http://127.0.0.1:55455/vnc.html"}]},
    )
    monkeypatch.setattr(
        "cotutorial.uribus_runtime.execute_read_probe",
        lambda probe, **_kwargs: {"status": "passed", "needs_human": True, "message": "Missing willman-integration in heyasa"},
    )

    urtlog_src = Path("/home/tom/github/uritime/urtlog/src")
    state_dir = tmp_path / "urtlog-state" if urtlog_src.is_dir() else None
    if urtlog_src.is_dir() and str(urtlog_src) not in sys.path:
        sys.path.insert(0, str(urtlog_src))

    tut = generate_tutorial("github-app-install-lockerless", template_id="github-app-install-lockerless", use_llm=False)
    assert "https://github.com/organizations/heyasa/settings/apps/new" in tut.steps[1].bang_links

    log_path = tmp_path / "gh.uribus.jsonl"
    _t, run, summary = execute_tutorial_uribus(
        tut,
        uribus_path=log_path,
        vm="default",
        cdp_port=9222,
        dry_run=True,
        urtlog_state_dir=state_dir,
    )
    assert run.overall_status == "awaiting_human"
    rows = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert {"template", "intent", "sensor", "trigger", "log"}.issubset({r["kind"] for r in rows})
    assert any(g["step_id"] == "step-4-configure-repo-secrets" for g in summary["upcoming_grants"])
    assert run.step_results["step-2-human-install-app"]["vm_novnc_url"] == "http://127.0.0.1:55455/vnc.html"
    if state_dir is not None:
        assert summary["urtlog_mirror"]["mirrored"] >= 5

    step4_dry = _execute_mutating_step(tut.steps[3], dry_run=True, yes=False)
    assert step4_dry["status"] == "passed"
    assert any("lockerless exec" in c for c in step4_dry["planned_commands"])
    assert any("--field client_id" in c for c in step4_dry["planned_commands"])


def test_launch_vm_browser_resolves_display_novnc_and_cleans_singleton_locks(tmp_path: Path, monkeypatch, capsys) -> None:
    snap_dir = tmp_path / "chrome-snap"
    snap_dir.mkdir(parents=True)
    (snap_dir / "SingletonLock").write_text("stale", encoding="utf-8")
    (snap_dir / "SingletonSocket").write_text("stale", encoding="utf-8")

    monkeypatch.setattr(
        "cotutorial.twinerd_bridge.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "vm-x", "display": ":130", "novnc_url": "http://127.0.0.1:55455/vnc.html"}]},
    )
    monkeypatch.setattr("cotutorial.twinerd_bridge.find_twinerd_mcp_bin", lambda: "")

    class _FakePopen:
        def __init__(self, *args, **kwargs):
            self.env = kwargs.get("env") or {}

    monkeypatch.setattr("cotutorial.twinerd_bridge.subprocess.Popen", _FakePopen)
    monkeypatch.setattr("cotutorial.twinerd_bridge.urllib.request.urlopen", lambda *a, **kw: (_ for _ in ()).throw(OSError("closed")))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr("time.time", lambda _seq=iter([0.0, 1.0, 6.0]): next(_seq, 6.0))

    res = launch_vm_browser_with_cdp(vm="vm-x", snapshot_dir=str(snap_dir), cdp_port=9222, execute=True)
    assert res["display"] == ":130"
    assert res["novnc_url"] == "http://127.0.0.1:55455/vnc.html"
    assert not (snap_dir / "SingletonLock").exists()
    assert not (snap_dir / "SingletonSocket").exists()
    assert "cdp_diagnostics" in res
    assert "--no-sandbox" in res["command"]

    from cotutorial.cli import main as cotutorial_cli_main

    assert cotutorial_cli_main(["twinerd", "launch-browser", "--vm", "vm-x", "--template", "github-app-install-lockerless", "--json"]) == 0
    out_tpl = json.loads(capsys.readouterr().out)
    assert "https://github.com/organizations/heyasa/settings/installations" in out_tpl["command"]


def test_mirror_records_to_urtlog_cli_bridge_and_spool_fallback(tmp_path: Path, monkeypatch) -> None:
    import types
    from cotutorial.models import probe_version
    from cotutorial.urirun_gate import mirror_records_to_urtlog

    monkeypatch.setitem(sys.modules, "urtlog", None)  # type: ignore[arg-type]
    records = [
        build_uribus_record(kind="template", uri="proc://cotutorial/step/1", event_id="evt-t1"),
        build_uribus_record(kind="sensor", uri="sensor://cotutorial/probe/1", event_id="evt-s1"),
    ]

    # Tier 2: urtlog CLI bridge when urtlog Python package is absent
    cli_calls: list[list[str]] = []

    class _FakeCompleted:
        def __init__(self, stdout: str, returncode: int = 0) -> None:
            self.stdout = stdout
            self.stderr = ""
            self.returncode = returncode

    def _fake_subproc_run(cmd, **_kwargs):
        cli_calls.append(list(cmd))
        inserted = len(cli_calls) == 1
        return _FakeCompleted(json.dumps({"inserted": inserted, "event_id": f"e{len(cli_calls)}"}))

    monkeypatch.setattr("cotutorial.urirun_gate.shutil.which", lambda name: "/usr/local/bin/urtlog" if name == "urtlog" else None)
    monkeypatch.setattr("cotutorial.urirun_gate.subprocess.run", _fake_subproc_run)

    cli_state = tmp_path / "cli-state"
    res_cli = mirror_records_to_urtlog(records, state_dir=cli_state)
    assert res_cli["mode"] == "urtlog_cli_bridge"
    assert res_cli["mirrored"] == 1
    assert res_cli["skipped"] == 1
    assert len(cli_calls) == 2
    assert cli_calls[0][:4] == ["/usr/local/bin/urtlog", "--state", str(cli_state), "append-dsl"]

    # Tier 3: zero-dependency JSONL spool fallback (must NOT write events.jsonl)
    monkeypatch.setattr("cotutorial.urirun_gate.shutil.which", lambda _name: None)
    spool_state = tmp_path / "spool-state"
    res_spool1 = mirror_records_to_urtlog(records, state_dir=spool_state)
    assert res_spool1["mode"] == "jsonl_spool_fallback"
    assert res_spool1["mirrored"] == 2
    assert res_spool1["skipped"] == 0
    assert not (spool_state / "events.jsonl").exists()
    spool_file = spool_state / "cotutorial-uribus-spool.jsonl"
    assert spool_file.is_file()
    assert len([ln for ln in spool_file.read_text(encoding="utf-8").splitlines() if ln.strip()]) == 2

    res_spool2 = mirror_records_to_urtlog(records, state_dir=spool_state)
    assert res_spool2["mode"] == "jsonl_spool_fallback"
    assert res_spool2["mirrored"] == 0
    assert res_spool2["skipped"] == 2

    # Wheel version probe does not regress to "0.2.0" when VERSION is absent
    fake_dist = types.SimpleNamespace(version="0.6.0", read_text=lambda _n: "{}")
    monkeypatch.setattr("importlib.metadata.distribution", lambda _pkg: fake_dist)
    monkeypatch.setattr("pathlib.Path.is_file", lambda p: False if p.name == "VERSION" else os.path.isfile(p))
    vinfo = probe_version()
    assert vinfo["installed_version"] == "0.6.0"
    assert vinfo["source_version"] == "0.6.0"


def test_launch_vm_browser_cdp_proxy_and_tunnel_diagnostics(tmp_path: Path, monkeypatch) -> None:
    snap_dir = tmp_path / "chrome-snap-proxy"
    snap_dir.mkdir(parents=True)

    monkeypatch.setattr(
        "cotutorial.twinerd_bridge.discover_twinerd_targets",
        lambda: {"available": True, "targets": [{"target_id": "vm-p", "display": ":131", "novnc_url": "http://127.0.0.1:55455/vnc.html"}]},
    )
    monkeypatch.setattr("cotutorial.twinerd_bridge.find_twinerd_mcp_bin", lambda: "")

    class _FakePopen:
        def __init__(self, *args, **kwargs):
            pass

    class _FakeResp:
        status = 200

        def __init__(self, payload) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def _fake_cdp(url, timeout=0.6):
        text = str(url)
        if "19222" not in text:
            raise OSError("closed")
        if text.endswith("/json/list"):
            return _FakeResp([{"type": "page", "url": "about:blank"}])
        return _FakeResp({"Browser": "Chrome/132"})

    monkeypatch.setattr("cotutorial.twinerd_bridge.subprocess.Popen", _FakePopen)
    monkeypatch.setattr("cotutorial.twinerd_bridge.urllib.request.urlopen", _fake_cdp)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    ready = launch_vm_browser_with_cdp(
        vm="vm-p", snapshot_dir=str(snap_dir), cdp_port=9222, cdp_proxy_url="http://127.0.0.1:19222", execute=True,
    )
    assert ready["status"] == "ready"
    assert ready["url_open"] is True
    assert ready["cdp_diagnostics"]["open_targets"] == ["about:blank"]
    assert ready["cdp_url"] == "http://127.0.0.1:19222"
    assert ready["cdp_diagnostics"]["fallback_uri"] == "browser://kvm/page/command/navigate"

    monkeypatch.setattr("cotutorial.twinerd_bridge.urllib.request.urlopen", lambda *a, **kw: (_ for _ in ()).throw(OSError("closed")))
    monkeypatch.setattr("time.time", lambda _seq=iter([0.0, 1.0, 6.0]): next(_seq, 6.0))
    pending = launch_vm_browser_with_cdp(vm="vm-p", snapshot_dir=str(snap_dir), cdp_port=9222, execute=True)
    assert pending["status"] == "launched_cdp_pending"
    assert "ssh -N -L 9222:127.0.0.1:9222" in pending["cdp_diagnostics"]["cdp_proxy_tunnel_cmd"]
    assert pending["cdp_diagnostics"]["probed_urls"] == ["http://127.0.0.1:9222"]


def test_dispatch_uri_action_shell_uses_command_timeout_fallback(monkeypatch) -> None:
    calls = []

    def _fake_run(cmd, capture_output, text, timeout):
        calls.append(timeout)

        class _Proc:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return _Proc()

    monkeypatch.setattr("cotutorial.uribus_runtime.subprocess.run", _fake_run)

    r_default = dispatch_uri_action({"uri": "shell://local/exec", "payload": {"command": "echo 1"}}, yes=True)
    r_override = dispatch_uri_action(
        {"uri": "shell://local/exec", "payload": {"command": "echo 2"}},
        yes=True,
        command_timeout=180,
    )
    r_payload_wins = dispatch_uri_action(
        {"uri": "shell://local/exec", "payload": {"command": "echo 3", "timeout_seconds": 42}},
        yes=True,
        command_timeout=180,
    )
    assert r_default["status"] == "passed"
    assert r_override["status"] == "passed"
    assert r_payload_wins["status"] == "passed"
    assert calls == [15.0, 180.0, 42.0]


def test_execute_tutorial_uribus_forwards_command_timeout(tmp_path: Path, monkeypatch) -> None:
    import cotutorial.uribus_runtime as ur_mod
    from cotutorial.models import Tutorial

    seen = {}

    def _fake_step_cmds(step, *, global_allowed, per_step, command_timeout=30):
        seen["cmd_timeout"] = command_timeout
        return {"status": "passed", "executor": "shell", "message": "ok", "commands": []}

    def _fake_dispatch(act, *, vm="default", cdp_port=9222, dry_run=False, yes=False, command_timeout=None):
        seen["uri_timeout"] = command_timeout
        return {"status": "passed", "uri": act.get("uri"), "message": "ok"}

    monkeypatch.setattr(ur_mod, "_execute_step_commands", _fake_step_cmds)
    monkeypatch.setattr(ur_mod, "dispatch_uri_action", _fake_dispatch)
    monkeypatch.setattr(ur_mod, "evaluate_urirun_acceptance", lambda _t: {"schema": "urirun.decision-loop.v1", "accepted": True, "violations": [], "execution": {"status": "ready"}})

    tut_cmd = Tutorial.from_dict({
        "id": "cmd-timeout-test",
        "title": "Cmd timeout forward",
        "steps": [{
            "id": "s1",
            "title": "Cmd",
            "actor": "machine",
            "kind": "write",
            "actions": [{"cmd": "echo hi"}],
        }],
    })
    execute_tutorial_uribus(
        tut_cmd,
        uribus_path=tmp_path / "cmd.uribus.jsonl",
        yes=True,
        allowed_commands=("echo hi",),
        command_timeout=240,
    )
    assert seen["cmd_timeout"] == 240

    tut_uri = Tutorial.from_dict({
        "id": "uri-timeout-test",
        "title": "URI timeout forward",
        "steps": [{
            "id": "s1",
            "title": "Shell URI",
            "actor": "machine",
            "kind": "write",
            "actions": [{"uri": "shell://local/exec", "payload": {"command": "echo hi"}}],
        }],
    })
    execute_tutorial_uribus(
        tut_uri,
        uribus_path=tmp_path / "uri.uribus.jsonl",
        yes=True,
        command_timeout=240,
    )
    assert seen["uri_timeout"] == 240


def test_emit_plan_mode_propagates_run_id_and_template_stays_unbound(tmp_path: Path) -> None:
    tut = Tutorial.from_dict({
        "id": "run-id-prop-test",
        "title": "Run ID propagation",
        "steps": [{
            "id": "s1",
            "title": "Step 1",
            "actor": "machine",
            "kind": "read",
            "actions": [{"uri": "proc://example/read/v1"}],
            "sensors": [{"uri": "sensor://example/s1", "description": "S1"}],
            "triggers": [{"uri": "trigger://example/t1", "on_uri_pattern": "*"}],
        }],
    })
    plan_path = tmp_path / "plan.uribus.jsonl"
    tpl_path = tmp_path / "tpl.uribus.jsonl"

    emit_tutorial_uribus_jsonl(tut, plan_path, mode="plan", run_id="run_test_123")
    emit_tutorial_uribus_jsonl(tut, tpl_path, mode="template", run_id="run_test_123")

    plan_rows = [json.loads(line) for line in plan_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert {"template", "intent", "sensor", "trigger"} == {r["kind"] for r in plan_rows}
    assert all(r["run_id"] == "run_test_123" for r in plan_rows)

    tpl_rows = [json.loads(line) for line in tpl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert all(r["run_id"] is None for r in tpl_rows)
