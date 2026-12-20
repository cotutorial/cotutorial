"""Offline projection of the two bounded Heyasa Subactor chat intents."""
from __future__ import annotations

import re
import unicodedata

from cotutorial import detect_negation
from cotutorial.nl_plan import recommendation

_STATUS_URI = "subactor://shell/scope?kind=autonomy&node=current"
_CYCLE_URI = "subactor://control/execute-once?scope="
_TICKET = r"PLF-[0-9]{1,18}"
_CYCLE_TARGET = re.compile(re.escape(_CYCLE_URI) + f"({_TICKET})")
_STATUS = re.compile(
    r"(?:(?:pokaz|sprawdz|jaki jest|show|check) )?"
    r"(?:(?:stan|status)(?: autonomii)? subactora?|subactor autonomy status|"
    r"subactor status|autonomy status of subactor)[?.!]?"
)
_CYCLE = re.compile(
    r"(?:(?:wykonaj|uruchom) jeden (?:bezpieczny )?cykl subactora?|"
    r"(?:run )?subactor execute[- ]once|run one (?:safe )?subactor cycle)"
    rf" (?:dla |for |scope=)?({_TICKET.lower()})[.!]?"
)
_HINT = re.compile(r"\b(?:autonom\w*|status|stan|cykl\w*|cycles?|execute[- _]once|plf)\b")
_ACTION = re.compile(r"\bsubactor(?:://(?:control/execute|shell/scope)|\.control\.execute)")
_FOLD = str.maketrans("ąćęłńóśźż", "acelnoszz")


def subactor_plan(query: str, candidates: list[str] | None = None) -> dict | None:
    """Match the whole request. An ambiguous cycle must not enter generic scoring."""
    raw = query.strip()
    text = " ".join(unicodedata.normalize("NFC", raw).lower().split())
    text = re.sub(r"^(?:hey|hej) asa[, :]+", "", text)
    # Fold diacritics for read-only wording, never for a ticket identifier.
    folded = text.translate(_FOLD)
    if not _ACTION.search(folded) and not (re.search(r"\bsubactora?\b(?!\.\w)", folded) and _HINT.search(folded)):
        return None

    denied = detect_negation(raw) or bool(re.search(r"\b(?:nie|never|don['’]t|do not)\b", text))
    uri, title, action = "", "", ""
    slots: dict[str, str] = {}
    risk = 3
    state, reason = "plan", "plan_only"
    if denied:
        state, reason = "blocked", "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"
    elif _STATUS.fullmatch(folded) or raw in {
        _STATUS_URI, "subactor://shell/scope?node=current&kind=autonomy",
    }:
        uri, title, action = _STATUS_URI, "Stan autonomii Subactor", "subactor.shell.scope"
        slots, risk = {"node": "current", "kind": "autonomy"}, 1
    elif "\n" not in raw and "\r" not in raw and (match := _CYCLE.fullmatch(text) or _CYCLE_TARGET.fullmatch(raw)):
        ticket = match[1].upper()
        uri, title = _CYCLE_URI + ticket, f"Jeden cykl Subactor dla {ticket}"
        action, slots = "subactor.control.execute_once", {"scope": ticket}
    else:
        state, reason = "clarify", "subactor_single_intent_required"

    # Candidates include the exact query string. A bare operation or another
    # ticket is not a match. Never imply that a preview grants dispatch.
    if uri and candidates is not None and (not isinstance(candidates, list) or uri not in candidates):
        state, reason = "unsupported", "outside_catalog"
    proposed = state == "plan"
    return {
        "schema": "cotutorial.decision/v1", "state": state,
        "template_id": None, "matched_template": None,
        "title": title if proposed else "", "selected_uri": uri if proposed else "",
        "decision": recommendation(uri=uri, risk=risk, status="proposed" if proposed else state, reason=reason),
        "slots": slots if proposed else {}, "risk_score": risk if proposed else 3,
        "negated": denied, "execution_allowed": False, "executed": False,
        "blocked_by_constraint": reason, "decision_source": "local-deterministic",
        "probabilities": {}, "decision_model": None, "decide_receipt_id": None,
        "remote_decision_source": None,
        **({"handoff": {"engine": "heyasa", "action_id": action}} if proposed else {}),
    }
