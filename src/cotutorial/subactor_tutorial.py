"""Preserve local Subactor decisions in plans without granting dispatch."""
from __future__ import annotations

import re
from typing import Any

from cotutorial.models import Tutorial
from cotutorial.nl_plan import recommendation

_TOPIC = re.compile(r"\bsubactor\b", re.I)
_OPERATION = re.compile(
    r"\b(?:autonom\w*|status|stan|cykl\w*|cycles?|execute[- _]once)\b|subactor://(?:control|shell)/", re.I
)
_TITLE = re.compile(r"(PLF-[1-9][0-9]*) \[[a-zA-Z0-9._-]{1,64}\] ([^\r\n]+)")
_STATUS = "subactor://shell/scope?kind=autonomy&node=current"
_CYCLE = "subactor://control/execute-once?scope="


def _proposal(decision: dict[str, Any]) -> tuple[str, str] | None:
    """Accept an exact match between the decision, handoff, arguments and URI."""
    if (decision.get("schema") != "cotutorial.decision/v1"
            or decision.get("decision_source") != "local-deterministic"
            or decision.get("state") != "plan" or decision.get("negated") is not False
            or decision.get("execution_allowed") is not False or decision.get("executed") is not False):
        return None
    slots = decision.get("slots")
    if not isinstance(slots, dict):
        return None
    scope = slots.get("scope")
    if slots == {"node": "current", "kind": "autonomy"}:
        action, uri, risk, name = "subactor.shell.scope", _STATUS, 1, "status-preview"
    elif isinstance(scope, str) and re.fullmatch(r"PLF-[0-9]{1,64}", scope) and slots == {"scope": scope}:
        action, uri, risk, name = "subactor.control.execute_once", _CYCLE + scope, 3, "cycle-" + scope
    else:
        return None
    if (decision.get("handoff") != {"engine": "heyasa", "action_id": action}
            or decision.get("selected_uri") != uri or type(decision.get("risk_score")) is not int
            or decision["risk_score"] != risk or decision.get("decision") != recommendation(uri=uri, risk=risk)):
        return None
    return name, uri


def _review(name: str, uri: str = "") -> Tutorial:
    if name == "blocked":
        title = "Subactor request blocked"
        text = "Keep the refusal in effect. No action was selected."
    elif name == "clarify":
        title = "Clarify the Subactor request"
        text = "Specify an autonomy status request or one cycle for one exact PLF ticket."
    else:
        title = "Review Subactor autonomy status" if uri == _STATUS else f"Review one Subactor cycle for {name[6:]}"
        text = f"Heyasa proposal {uri}. Check authorization and the result separately in Heyasa."
    # A human_input object would start the credential prompt. The proposed URI
    # belongs in review text only. Both the ID and title bind the exact scope.
    identifier = "subactor-" + name
    return Tutorial.from_dict({
        "id": identifier, "title": title, "summary": text, "generator": "subactor-preview",
        "tags": ["subactor", "heyasa", "preview"],
        "steps": [{"id": identifier, "actor": "human", "kind": "manual",
                   "title": title, "description": text, "boundary_code": "owner_action_required"}],
    })


def subactor_tutorial(problem: str, decision: dict[str, Any], *,
                       source_ticket_id: str | None, transcript: str) -> Tutorial | None:
    """Keep ambiguous control text out of generic scenario and model selection."""
    if decision.get("decision_source") == "diagnostic-catalog":
        return None
    if not (_TOPIC.search(problem) and _OPERATION.search(problem)):
        return None
    if decision.get("negated") or decision.get("state") == "blocked":
        return _review("blocked")
    if transcript:
        return _review("clarify")

    if source_ticket_id is not None:
        # The producer prefixes a separate source ID and queue. Neither of
        # them can provide the target of an execute-once operation.
        matched = _TITLE.fullmatch(problem)
        if not matched or matched[1] != source_ticket_id:
            return _review("clarify")
        from cotutorial.decision import decide_action_uri

        decision = decide_action_uri(matched[2], use_remote=False)
        if decision.get("negated") or decision.get("state") == "blocked":
            return _review("blocked")
    proposal = _proposal(decision)
    return _review(*proposal) if proposal else _review("clarify")
