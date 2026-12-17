"""Plesk deployment plan/apply templates using the urirun Plesk connector."""

from __future__ import annotations

import json

from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import get_template, select_best_template
from cotutorial.ops_bridge import render_tutorial_vars

VARS = {
    "plesk_host": "panel.example.com",
    "domain": "example.com",
    "source_dir": "www",
    "plan_hash": "sha256:plan",
    "apply_grant": "signed-grant",
}


def _rendered(template_id: str) -> Tutorial:
    template = get_template(template_id)
    assert template is not None
    return render_tutorial_vars(Tutorial.from_dict(template), VARS)


def test_plan_template_is_read_only_dry_run_followed_by_human_gate():
    tut = _rendered("plesk-site-deploy-plan")
    assert tut.validate()
    assert "{{" not in json.dumps(tut.to_dict(), ensure_ascii=False)
    by_id = {step.id: step for step in tut.steps}
    sync = by_id["step-4-plan-tree-sync"].actions[0]
    assert sync["uri"] == "plesk://panel.example.com/site/command/sync"
    assert sync["payload"] == {
        "source_dir": "www",
        "host": "example.com",
        "domain": "example.com",
        "apply": False,
    }
    assert by_id["step-5-owner-reviews-deployment-plan"].actor == "human"
    assert by_id["step-5-owner-reviews-deployment-plan"].boundary_code == "plesk_deploy_apply_approval"


def test_apply_template_carries_exact_plan_hash_and_grant():
    tut = _rendered("plesk-site-deploy-apply")
    assert tut.validate()
    by_id = {step.id: step for step in tut.steps}
    assert by_id["step-1-owner-confirms-parameters"].actor == "human"
    apply_action = by_id["step-2-apply-tree-sync"].actions[0]
    assert apply_action["uri"] == "plesk://panel.example.com/site/command/sync"
    assert apply_action["payload"] == {
        "source_dir": "www",
        "host": "example.com",
        "domain": "example.com",
        "apply": True,
        "plan_hash": "sha256:plan",
        "apply_grant": "signed-grant",
    }
    assert by_id["step-3-verify-docroot"].actions[0]["uri"] == "plesk://panel.example.com/site/query/docroot"


def test_deploy_queries_select_plan_before_apply():
    for query in ("wdroż stronę na plesk", "deploy the application to Plesk"):
        chosen, score = select_best_template(query)
        assert chosen["id"] == "plesk-site-deploy-plan"
        assert score > 0
    chosen, score = select_best_template("apply approved plesk plan_hash grant")
    assert chosen["id"] == "plesk-site-deploy-apply"
    assert score > 0
