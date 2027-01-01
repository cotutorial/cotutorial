"""Only the independent Validator merges; the built-in tutorials read its result."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "src/cotutorial/data"
TEMPLATES = [
    template
    for name in ("builtin-templates", "uribus-scenarios")
    for template in json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))["templates"]
]
DIAGNOSIS = next(item for item in TEMPLATES if item["id"] == "pr-autonomous-merge-diagnosis")
HEAD = "a" * 40


def test_no_machine_step_merges_or_approves_a_pull_request() -> None:
    forbidden = re.compile(r"\bgh\s+pr\s+(merge|review)\b|/pulls/[^ ]+/(merge|reviews)\b|mergePullRequest")
    found = [
        f"{template['id']}/{step['id']}"
        for template in TEMPLATES
        for step in template["steps"]
        if step.get("actor") != "human" and forbidden.search(json.dumps(step))
    ]
    assert found == []


def test_diagnosis_reads_in_one_order_and_changes_nothing() -> None:
    steps = DIAGNOSIS["steps"]
    for previous, step in zip([None, *steps], steps, strict=False):
        assert (step["actor"], step["kind"], step["requires_grant"]) == ("machine", "read", False)
        assert step["depends_on"] == ([previous["id"]] if previous else [])
        assert step["probe"]["command"].startswith("gh pr view {{pr}} --repo {{repo}} --json ")
        assert step["probe"]["expect"]["stdout_contains"]
        assert not step.get("bang_commands")


def _pull_request(**changes: object) -> dict:
    return {
        "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "headRefOid": HEAD,
        "reviews": [], "statusCheckRollup": [{"context": "onedev/local-verify", "state": "SUCCESS"}], **changes,
    }


def _review(state: str, head: str = HEAD) -> dict:
    return {"author": {"login": "validator"}, "commit": {"oid": head}, "state": state}


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq evaluates the filters that gh runs")
@pytest.mark.parametrize("pull_request, blocker", [
    (_pull_request(), None),
    (_pull_request(state="MERGED"), "step-1-open"),
    (_pull_request(isDraft=True), "step-1-open"),
    (_pull_request(mergeable="CONFLICTING"), "step-2-no-conflict"),
    (_pull_request(mergeable="UNKNOWN"), "step-2-no-conflict"),
    (_pull_request(reviews=[_review("CHANGES_REQUESTED")]), "step-3-no-change-request"),
    (_pull_request(reviews=[_review("CHANGES_REQUESTED"), _review("APPROVED")]), None),
    (_pull_request(reviews=[_review("CHANGES_REQUESTED", "b" * 40)]), None),
    (_pull_request(statusCheckRollup=[{"name": "test", "conclusion": "FAILURE"}]), "step-4-no-failed-check"),
    (_pull_request(statusCheckRollup=[{"context": "onedev/local-verify", "state": "PENDING"}]), "step-5-onedev-verified"),
    (_pull_request(statusCheckRollup=[]), "step-5-onedev-verified"),
])
def test_diagnosis_names_the_first_blocker(pull_request: dict, blocker: str | None) -> None:
    first = None
    for step in DIAGNOSIS["steps"]:
        query = step["probe"]["command"].split(" --jq ", 1)[1].strip("'")
        shown = subprocess.run(
            ["jq", "-r", query], input=json.dumps(pull_request), capture_output=True, text=True, check=True
        ).stdout
        if step["probe"]["expect"]["stdout_contains"] not in shown:
            first = step["id"]
            break
    assert first == blocker
