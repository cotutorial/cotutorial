"""Shared inert request parser for CLI, A2A and stdio MCP."""
from __future__ import annotations

from cotutorial import redact_secrets
from cotutorial.heyasa_publish import HOST, URI, inspect_release
from cotutorial.nl_plan import recommendation


def plan(query: str) -> dict:
    if not isinstance(query, str) or not query.strip() or len(query) > 4096:
        raise ValueError("Expected 1–4096 characters in query")
    from cotutorial.decision import decide_action_uri
    from cotutorial.oqllm_bridge import select_best_template

    result = decide_action_uri(query, use_remote=False)
    if "state" in result:
        return result
    tpl, score = select_best_template(redact_secrets(query))
    vote = result["decision"]
    if (score <= 0 or vote.get("selected_uri") == URI) and not result["negated"]:
        vote = recommendation(status="clarify", reason="no_match")
    proposed = vote["status"] == "proposed"
    return {
        "query": redact_secrets(query), "template_id": tpl["id"] if proposed else None,
        "matched_template": tpl["id"] if proposed else None, "title": tpl["title"] if proposed else "",
        "score": round(score, 3), "selected_uri": vote.get("selected_uri", ""),
        "negated": result["negated"], "slots": result["slots"] if proposed else {},
        "decision": vote, "execution_allowed": False, "state": "plan" if proposed else vote["status"],
    }


def run_cli(query: str, *, plan_only: bool) -> dict:
    result = plan(query)
    if (not plan_only and result["state"] == "plan"
            and result["selected_uri"] == URI and result.get("slots") == {"host": HOST}):
        observation = inspect_release()
        result = dict(result, state=observation["data"]["state"], observation=observation)
    return result
