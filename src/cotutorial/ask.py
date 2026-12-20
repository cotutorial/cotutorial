"""Shared inert request parser for CLI, A2A and stdio MCP."""
from __future__ import annotations

from cotutorial import heyasa_worker, redact_secrets
from cotutorial.diagnostic_catalog import DiagnosticCatalog
from cotutorial.heyasa_publish import (
    HOST,
    LOCAL_TEMPLATE,
    PREFLIGHT,
    TEMPLATE,
    URI,
    inspect_release,
    preflight,
)


def plan(query: str, *, catalog: DiagnosticCatalog | None = None) -> dict:
    if not isinstance(query, str) or not query.strip() or len(query) > 4096:
        raise ValueError("Expected 1–4096 characters in query")
    from cotutorial.decision import decide_action_uri

    result = decide_action_uri(query, use_remote=False, catalog=catalog)
    if "state" in result:
        return result
    vote = result["decision"]
    proposed = vote["status"] == "proposed"
    uri = vote.get("selected_uri", "")
    score = result["probabilities"].get("action_uri", {}).get(uri, 0)
    return {
        "query": redact_secrets(query), "template_id": None, "matched_template": None,
        "title": result["title"] if proposed else "", "score": round(score, 3), "selected_uri": uri,
        "negated": result["negated"], "slots": result["slots"] if proposed else {},
        "decision": vote, "execution_allowed": False, "state": "plan" if proposed else vote["status"],
        "blocked_by_constraint": result["blocked_by_constraint"],
    }


def run_cli(query: str, *, plan_only: bool, catalog: DiagnosticCatalog | None = None) -> dict:
    if catalog is None:
        from cotutorial.repo_registry import diagnostic_catalog_from_env

        try:
            catalog = diagnostic_catalog_from_env()
        except (OSError, ValueError, KeyError) as exc:
            return {
                "query": redact_secrets(query),
                "state": "blocked",
                "selected_uri": "",
                "execution_allowed": False,
                "blocked_by_constraint": "invalid_repo_registry",
                "error": str(exc),
            }
    result = plan(query, catalog=catalog)
    if (plan_only or result["state"] != "plan" or result.get("template_id") not in (TEMPLATE, LOCAL_TEMPLATE)
            or result.get("slots", {}).get("host") != HOST):
        return result
    if result["selected_uri"] == PREFLIGHT:
        observation = preflight(scope=result["slots"]["scope"])
    elif result["selected_uri"] == URI:
        observation = inspect_release(require_version=bool(heyasa_worker.VERSION.search(query)))
        result["title"] += "\n" + heyasa_worker.summary(observation["data"]["worker"])
    else:
        return result
    result.pop("next_tool", None)
    return dict(result, state=observation["data"]["state"], observation=observation)
