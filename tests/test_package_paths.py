"""Verify operator hints as data. These tests never execute a hint."""

import json
import shlex
from importlib.resources import files


def _commands(resource: str, template: str, step: str) -> list[str]:
    path = files("cotutorial").joinpath("data", resource)
    doc = json.loads(path.read_text(encoding="utf-8"))
    selected = next(item for item in doc["templates"] if item["id"] == template)
    return next(s["bang_commands"] for s in selected["steps"] if s["id"] == step)


def test_oql_example_quotes_the_current_home_and_retains_dry_run() -> None:
    (command,) = _commands(
        "builtin-templates.json",
        "maskservice-oql-live-vm-test",
        "step-5-verify-pressure-control-run",
    )
    location = "/github/oqlos/oql-scenario/dragerfps7000-pelnytestmaski.oql"
    assert f'"$HOME{location}"' in command
    tokens = shlex.split(command.replace("$HOME", "/operator with spaces"))
    assert tokens[:3] == ["cotutorial", "from-oql", "/operator with spaces" + location]
    assert tokens[-2:] == ["--twinerd-demo", "--dry-run"]


def test_quarantine_inventory_quotes_home_but_preserves_the_directory_glob() -> None:
    loop, check = _commands(
        "uribus-scenarios.json", "quarantine-triage", "step-1-inventory-quarantine"
    )
    location = "/github/subactor/.worktrees/.quarantine"
    assert f'"$HOME{location}"/*/' in loop
    assert f'"$HOME{location}"' in check
    tokens = shlex.split(check.replace("$HOME", "/operator with spaces"))
    assert tokens == [
        "git",
        "-C",
        "/operator with spaces" + location,
        "rev-parse",
        "--is-inside-work-tree",
    ]
