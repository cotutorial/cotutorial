"""Unit tests and AST complexity guards for cotutorial.oql_bridge helpers."""

from __future__ import annotations

import ast
from pathlib import Path

from cotutorial.oql_bridge import (
    _build_block_summary_dict,
    _build_final_safety_step,
    _build_single_block_step,
    _cmd_arg_or_token,
    _collect_required_commands,
    _format_actuation_cmd_note,
    _format_delta_note,
    _format_expect_cmd,
    _format_pressure_note,
    _format_probe_cmd,
    _format_simple_cmd_note,
    _has_safe_pump_off,
    _resolve_llm_steps_and_summary,
)


def _ast_cc(node: ast.FunctionDef) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension),
        ):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.Match):
            score += len(child.cases)
    return score


def test_oql_bridge_helpers_keep_low_complexity() -> None:
    path = Path(__file__).resolve().parents[1] / "src" / "cotutorial" / "oql_bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    funcs = {n.name: _ast_cc(n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert funcs["_describe_block_human"] <= 6
    assert funcs["oql_to_tutorial"] <= 8
    helper_names = [
        "_pick_lang",
        "_append_if_note",
        "_cmd_arg_or_token",
        "_format_probe_cmd",
        "_format_expect_cmd",
        "_format_pressure_note",
        "_format_delta_note",
        "_format_simple_cmd_note",
        "_format_actuation_cmd_note",
        "_process_block_command",
        "_build_block_summary_dict",
        "_collect_required_commands",
        "_resolve_api_url",
        "_extract_runnable_blocks",
        "_build_oql_store_probe_step",
        "_build_twinerd_vm_probe_step",
        "_build_initial_probe_steps",
        "_enrich_if_requested",
        "_resolve_llm_steps_and_summary",
        "_build_single_block_step",
        "_build_block_tutorial_steps",
        "_has_safe_pump_off",
        "_build_final_safety_step",
    ]
    for name in helper_names:
        assert funcs[name] <= 10, f"{name} exceeded CC budget: {funcs[name]}"


def test_cmd_arg_or_token_and_probe_expect_formatting() -> None:
    assert _cmd_arg_or_token({"sensor": "PI2"}, ["PI1"], "sensor", 0, "X") == "PI2"
    assert _cmd_arg_or_token({}, ["PI9"], "sensor", 0, "PI1") == "PI9"
    assert _cmd_arg_or_token({}, [], "sensor", 0, "PI1") == "PI1"

    probe_decl: dict = {}
    assert "PROBE shell" in (_format_probe_cmd({"raw": "PROBE shell ls"}, ["shell", "ls"], True, probe_decl) or "")
    assert "Machine verification" in (_format_probe_cmd({"raw": "PROBE shell ls"}, ["shell", "ls"], False, {}) or "")
    assert _format_probe_cmd({"raw": "PROBE"}, [], True, {}) is None

    expect_decl: dict = {}
    assert _format_expect_cmd(["exit", "0"], True, expect_decl) == "Oczekiwanie exit = 0"
    assert _format_expect_cmd(["exit", "0"], False, {}) == "Expectation exit = 0"
    assert _format_expect_cmd([], True, {}) is None


def test_pressure_delta_actuation_and_simple_notes() -> None:
    assert "±0.5" in _format_pressure_note({"tolerance": "0.5"}, ["PI1", "200"], True)
    assert "Closed-loop" in _format_pressure_note({}, ["PI1", "200"], False)
    assert "Monitor |ΔPI1|" in _format_delta_note({}, ["PI1", "<", "2", "10"], False)

    prompts: list[str] = []
    prompt_note = _format_actuation_cmd_note("PROMPT", {"raw": "PROMPT check"}, {"message": "Check seal"}, [], False, prompts)
    assert prompts == ["Check seal"]
    assert prompt_note == "Operator prompt: Check seal"
    assert "Calibrate" in (_format_actuation_cmd_note("CALIBRATE_PRESSURE", {"raw": "CALIBRATE_PRESSURE"}, {}, [], False, prompts) or "")
    assert _format_simple_cmd_note("SET", {"raw": "SET pump on"}, ["pump", "on"], True) == "SET pump = on"
    assert _format_simple_cmd_note("TIMER", {"raw": "TIMER 5s"}, ["5s"], False) == "Wait 5s"
    assert _format_simple_cmd_note("PASS", {"raw": "PASS ok"}, ["ok"], True) == "PASS: ok"
    assert _format_simple_cmd_note("UNKNOWN", {"raw": "UNKNOWN"}, [], True) is None


def test_block_summary_dict_and_tutorial_step_helpers() -> None:
    summary = _build_block_summary_dict(
        "TASK", "T1", ["SET", "PRESSURE"], [], False, True, {"type": "shell"}, {"exit": 0}, False,
    )
    assert summary["actor"] == "machine"
    assert summary["kind"] == "write"
    assert summary["requires_grant"] is True
    assert summary["description"] == "Run TASK: T1."
    assert summary["probe"] == {"type": "shell", "expect": {"exit": 0}}

    runnable = [{"cmds": [{"cmd": "PRESSURE", "raw": "PRESSURE PI1 100"}, {"cmd": "SET", "raw": "SET PUMP off"}]}]
    assert _collect_required_commands(runnable) == ["PRESSURE"]
    assert _has_safe_pump_off(runnable) is True
    assert _has_safe_pump_off([{"cmds": [{"cmd": "SET", "raw": "SET valve open"}]}]) is False

    llm_steps, text = _resolve_llm_steps_and_summary(None, 6, "s1", 1, False)
    assert llm_steps == {}
    assert "Interactive Co-Tutorial" in text
    llm_steps2, text2 = _resolve_llm_steps_and_summary(
        {"summary": "Custom summary", "step_explanations": {"T1": "Explained"}}, 6, "s1", 1, True,
    )
    assert text2 == "Custom summary"

    used = {"step-1-t1"}
    step = _build_single_block_step(
        1,
        {"name": "T1", "type": "TASK", "actor": "machine", "kind": "write", "requires_grant": True, "boundary_code": None, "description": "Fallback"},
        llm_steps2,
        ["step-0"],
        used,
        "s1",
        "https://connect.example",
        True,
    )
    assert step.id == "step-1-t1-1"
    assert step.description == "Explained"
    assert step.bang_commands == ["cotutorial twinerd demo oql-s1 --dry-run"]

    final_step = _build_final_safety_step(runnable, 6, [step.id], None, False)
    assert "Pump switch-off observed" in final_step.description
