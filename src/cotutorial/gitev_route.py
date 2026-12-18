"""Assign, verify and run the GitEv generator through the OQLLM gateway.

    python -m cotutorial.gitev_route assign
    python -m cotutorial.gitev_route check
    python -m cotutorial.gitev_route run --root SRC --bundle PLAN --pin SHA256 --replies NEW_DIR

Only assign writes account settings. Check sends a synthetic prompt when the
model is listed. Run requires GitEv and a pinned plan. GitEv previews replies
and writes them separately from the source tree. No publication is performed.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from .oqllm_bridge import DEFAULT_OQLLM_API as API, resolve_oqllm_token

MODEL = "deepseek-v4.1-flash-1214"
WIRE_MODEL = "deepseek/" + MODEL
PROVIDER = "openrouter"
PROJECTS = API + "/v1/mesh/?action=projects"
MODELS = API + "/v1/models/"
CHAT = API + "/v1/chat/completions"
POLICY = {"provider": PROVIDER, "wire_model": WIRE_MODEL, "allow_fallback": False}
PROJECT = {
    "project_slug": "gitev", "name": "GitEv", "llm_model": MODEL,
    "status": "active", "allowed_scopes": ["dsl"], "routing_policy": POLICY,
}


class RouteError(RuntimeError):
    """Fixed diagnostic codes only. Abort the entire batch on a routing failure."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _verify_chat(reply, headers):
    providers = [source[key] for source, key in (
        (headers, "X-Subactor-Provider"), (reply, "provider"),
    ) if key in source]
    if not providers or any(p != PROVIDER for p in providers):
        raise RouteError("provider_mismatch")
    for model in (reply.get("model"), headers.get("X-Subactor-Model", MODEL)):
        if model not in (MODEL, WIRE_MODEL):
            raise RouteError("model_mismatch")
    if reply.get("wire_model", WIRE_MODEL) != WIRE_MODEL:
        raise RouteError("model_mismatch")
    choices = reply.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise RouteError("invalid_completion")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if choices[0].get("finish_reason") != "stop" or not isinstance(content, str) or not content.strip():
        raise RouteError("invalid_completion")


class GitEvRoute:
    def __init__(self):
        self._key = resolve_oqllm_token()
        if not self._key:
            raise RouteError("missing_credential")
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self.verified_jobs = 0
        self.verified_model: str | None = None

    def _request(self, url, body=None, timeout=30):
        headers = {"Authorization": "Bearer " + self._key, "Content-Type": "application/json"}
        if url == CHAT:
            headers.update({"X-Subllm-Provider-Order": PROVIDER,
                            "X-Subactor-Application": "gitev", "X-Subactor-Function": "slm"})
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self._http.open(request, timeout=timeout) as response:
                if response.status not in (200, 201):
                    raise RouteError(f"http_{response.status}")
                raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise RouteError("oversized_response")
                reply = json.loads(raw)
                metadata = response.headers
        except urllib.error.HTTPError as error:
            error.close()
            raise RouteError(f"http_{error.code}") from None
        except OSError:
            raise RouteError("network_error") from None
        except (ValueError, RecursionError):
            raise RouteError("invalid_response") from None
        if not isinstance(reply, dict) or reply.get("error") or reply.get("ok") is False:
            raise RouteError("gateway_error")
        if url == CHAT:
            _verify_chat(reply, metadata)
        return reply

    def _bound(self):
        listing = self._request(PROJECTS)
        rows = listing.get("projects")
        if (listing.get("ok") is not True or not isinstance(rows, list)
                or type(listing.get("count")) is not int or listing["count"] != len(rows)
                or any(not isinstance(p, dict) or not isinstance(p.get("project_slug"), str)
                       or not p["project_slug"] for p in rows)):
            raise RouteError("invalid_projects")
        matches = [p for p in rows if p["project_slug"] == PROJECT["project_slug"]]
        if not matches:
            return False
        project = matches[0]
        if (len(matches) != 1 or project.get("status") != "active"
                or project.get("llm_model") != MODEL or project.get("allowed_scopes") != ["dsl"]
                or project.get("routing_policy") != POLICY
                or project["routing_policy"]["allow_fallback"] is not False):
            raise RouteError("binding_conflict")
        return True

    def assign(self):
        # The gateway exposes an upsert. Never resubmit existing settings.
        if not self._bound():
            if self._request(PROJECTS, PROJECT).get("ok") is not True or not self._bound():
                raise RouteError("assignment_unconfirmed")

    def _catalog(self):
        catalog = self._request(MODELS)
        rows = catalog.get("data")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise RouteError("invalid_catalog")
        # Pin the spelling used for the canary through GitEv's digest lookup and jobs.
        ids = [row.get("id") for row in rows]
        if self.verified_model and self.verified_model not in ids:
            self.verified_model = None
            raise RouteError("catalog_changed")
        selected = self.verified_model or next((m for m in (MODEL, WIRE_MODEL) if m in ids), None)
        if not selected:
            raise RouteError("model_not_listed")
        return catalog, selected

    def check(self):
        self.verified_model = None
        self.verified_jobs = 0
        if not self._bound():
            raise RouteError("unassigned")
        _, selected = self._catalog()
        reply = self._request(CHAT, {
            "model": selected, "messages": [{"role": "user", "content": "Reply OK only."}],
            "stream": False, "temperature": 0, "max_tokens": 16, "reasoning_effort": "none",
        }, timeout=90)
        if reply["choices"][0]["message"]["content"].strip() != "OK":
            raise RouteError("canary_failed")
        self.verified_model = selected

    def open(self, request, timeout):
        """GitEv opener. Rebuild requests for the two allowed endpoints only."""
        if request.full_url == MODELS and request.get_method() == "GET":
            reply, _ = self._catalog()
        elif request.full_url == CHAT and request.get_method() == "POST":
            body = json.loads(request.data)
            if (not self.verified_model or not isinstance(body, dict)
                    or body.get("model") != self.verified_model or body.get("stream") is not False
                    or body.keys() - {"model", "stream", "messages", "temperature", "max_tokens",
                                      "seed", "reasoning_effort"}):
                raise RouteError("unexpected_request")
            reply = self._request(CHAT, body, timeout)
            # GitEv checks the exact requested ID after we verify both names and provider.
            reply["model"] = self.verified_model
            self.verified_jobs += 1
        else:
            raise RouteError("unexpected_request")
        return io.BytesIO(json.dumps(reply).encode())

    def run(self, args):
        try:
            from gitev import slm
        except ImportError:
            raise RouteError("gitev_unavailable") from None
        if not re.fullmatch("[0-9a-f]{64}", args.pin):
            raise RouteError("invalid_pin")
        if args.replies.is_symlink() or (args.replies.exists() and any(args.replies.iterdir())):
            raise RouteError("replies_not_empty")
        self.check()
        receipt = slm.run(args.root, args.bundle, args.pin, args.replies, model=self.verified_model,
                          url=API, only=args.only, opener=self)
        jobs = receipt["jobs"]
        if not jobs or len(jobs) != self.verified_jobs or any(
            job.get("status") != "written" or job.get("model") != self.verified_model for job in jobs
        ):
            raise RouteError("jobs_incomplete")
        return len(jobs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("assign", help="Create or verify the GitEv project")
    commands.add_parser("check", help="Check assignment, catalog and provider with a synthetic prompt")
    run = commands.add_parser("run", help="Generate GitEv replies for a pinned plan")
    for path in ("root", "bundle", "replies"):
        run.add_argument("--" + path, required=True, type=Path)
    run.add_argument("--pin", required=True)
    run.add_argument("--only", help="Single slice URN")
    args = parser.parse_args(argv)
    result = {"project": "gitev", "api": API, "requested_model": MODEL,
              "requested_provider": PROVIDER, "wire_model": WIRE_MODEL}
    try:
        route = GitEvRoute()
        if args.action == "assign":
            route.assign()
            result["state"] = "assigned"
        elif args.action == "check":
            route.check()
            result["state"] = "ready"
        else:
            result["written"] = route.run(args)
            result["state"] = "generated"
        if route.verified_model:
            result["verified_model"] = route.verified_model
    except RouteError as exc:
        result["state"] = str(exc)
        if result["state"] == "model_not_listed":
            result["reason"] = "OQLLM /v1/models/ lists neither requested_model nor wire_model."
            result["chat_sent"] = False
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        # GitEv and HTTP errors may carry private paths, headers or source.
        result["state"] = "execution_error"
    print(json.dumps(result, sort_keys=True))
    return 0 if result["state"] in ("assigned", "ready", "generated") else 2


if __name__ == "__main__":
    raise SystemExit(main())
