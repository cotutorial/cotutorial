"""Private, read-only projections of Google scans into local CoTutorial runs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from .google_pay_dom import URLS
from .models import Tutorial, TutorialRun, TutorialStep
from .runner import runs_directory

PREFIX = "google_scan_"
STALE_SECONDS = 300
COUNTERS = ("pages", "records", "repeated", "rejected")
DESCRIPTIONS = {
    "payments": "Płatności, zwroty i operacje oczekujące z wybranego roku.",
    "subscriptions": "Usługi widoczne w chwili odczytu.",
    "methods": "Aktualne formy płatności z zamaskowanymi numerami.",
    "wallet": "Operacje widoczne w historii portfela w wybranym roku.",
    "gmail": "Wątki z możliwymi potwierdzeniami. Wiadomości pozostają zamknięte.",
}
TITLES = {
    "payments": "Google Payments",
    "subscriptions": "Subskrypcje",
    "methods": "Metody płatności",
    "wallet": "Google Wallet",
    "gmail": "Gmail · potwierdzenia",
}
HUMAN = {
    "login_required",
    "enrollment_required",
    "close_twinerd_browser",
    "sign_in_then_close_twinerd_chrome",
}
REASONS = HUMAN | {
    "running",
    "complete",
    "pending",
    "not_scanned",
    "account_unverified",
    "account_mismatch",
    "ambiguous_list",
    "browser_required",
    "browser_runtime_path_too_long",
    "invalid_target",
    "launch_failed",
    "page_limit",
    "pagination_stalled",
    "pagination_unverified",
    "playwright_required",
    "target_busy",
    "target_unavailable",
    "unexpected_empty",
    "unexpected_search",
    "unexpected_view",
    "unsafe_display",
    "unsafe_output",
    "unsafe_profile",
    "visible_only",
    "provider_error",
    "rate_limited",
    "unverified_empty",
    "parse_incomplete",
    "conflicting_reference",
    "identity_unverified",
    "scan_interrupted",
    "browser_or_storage_unavailable",
}


def _private_write(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        path.parent.is_symlink()
        or path.parent.stat().st_uid != os.getuid()
        or path.parent.stat().st_mode & 0o077
    ):
        raise OSError("unsafe run directory")
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete=False
    ) as f:
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def _plan(year, source, vm):
    names = list(URLS) if source == "all" else [source]
    steps = [
        TutorialStep(
            name,
            TITLES[name],
            "machine",
            "read",
            DESCRIPTIONS[name],
        )
        for name in names
    ]
    tutorial = Tutorial(
        "google-scan",
        f"Google · {year} · {vm}",
        "Powtórzenia oznaczają wpisy napotkane ponownie w tym samym źródle. Potwierdzenia z Gmaila mogą dotyczyć tych samych płatności.",
        steps,
        generator="google-scan/v1",
    )
    tutorial.compute_plan_hash()
    return tutorial


def _step(reason, report=None):
    if reason not in REASONS:
        reason = "scan_interrupted"
    values = {k: (report or {}).get(k, 0) for k in COUNTERS}
    if any(type(n) is not int or n < 0 for n in values.values()):
        raise ValueError("invalid counters")
    if reason == "complete" and (not values["pages"] or values["rejected"]):
        raise ValueError("unverified completion")
    state = {
        "complete": "completed",
        "pending": "pending",
        "running": "running",
        "not_scanned": "not_scanned",
    }.get(reason, "awaiting_human" if reason in HUMAN else "partial")
    return {"status": state, "reason": reason, **values}


def _digest(doc):
    # Local integrity check, never an identity signature or approval.
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


class ScanProgress:
    def __init__(self, args):
        vm = (
            args.vm
            if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", args.vm)
            else "unknown"
        )
        self.tutorial = _plan(args.year, args.source, vm)
        self.scope = {"year": args.year, "source": args.source, "vm": vm}
        self.run_id = PREFIX + secrets.token_hex(12)
        self.directory = runs_directory() / "google-scans"
        self.guide = self.directory / "guides" / (self.run_id + ".html")
        self.results = {s.id: _step("pending") for s in self.tutorial.steps}
        self.reason = "running"
        self.publish("running")

    def page(self, name, report):
        self.results[name] = _step("running", report)
        self.publish("running")

    def source(self, name, report):
        self.results[name] = _step(report["status"], report)
        self.publish("running")

    def finish(self, result):
        self.reason = result.get("reason") or result.get("action") or ""
        if self.reason and self.reason not in REASONS:
            self.reason = "scan_interrupted"
        for name in self.results:
            report = result.get("sources", {}).get(name)
            if report:
                self.results[name] = _step(report["status"], report)
            elif self.results[name]["status"] == "running":
                self.results[name] = _step("scan_interrupted", self.results[name])
            elif self.results[name]["status"] == "pending":
                self.results[name] = _step("not_scanned")
        status = result["status"]
        if self.reason in HUMAN or any(
            r["status"] == "awaiting_human" for r in self.results.values()
        ):
            status = "awaiting_human"
        if status == "complete":
            if not all(r["status"] == "completed" for r in self.results.values()):
                raise ValueError("missing final evidence")
            status = "completed"
        self.publish(status)

    def publish(self, status):
        from .twinerd_bridge import render_browser_guide_html

        run = TutorialRun(
            self.run_id,
            self.tutorial.id,
            self.tutorial.plan_hash,
            status,
            self.results,
            [],
        )
        now = int(time.time())
        doc = {
            "schema": "cotutorial.run-state/v1",
            "saved_at": now,
            "tutorial": self.tutorial.to_dict(),
            "run": run.to_dict(),
            "scan": {**self.scope, "reason": self.reason},
        }
        doc["snapshot_sha256"] = _digest(doc)
        page = render_browser_guide_html(
            self.tutorial, run, saved_at=now, scan_reason=self.reason
        )
        _private_write(self.directory / (self.run_id + ".json"), json.dumps(doc))
        _private_write(self.guide, page)


def read_status(run_id: str, directory: Path | None = None):
    """Read exactly one snapshot. Never recover a run by title or latest modification."""
    unknown = {"overall_status": "UNKNOWN"}
    if not re.fullmatch(PREFIX + "[a-f0-9]{24}", run_id):
        return unknown
    path = (directory or runs_directory() / "google-scans") / (run_id + ".json")
    try:
        if (
            path.parent.is_symlink()
            or path.parent.stat().st_mode & 0o077
            or path.parent.stat().st_uid != os.getuid()
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > 100_000
            or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077
        ):
            return unknown
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return unknown
        proof = doc.pop("snapshot_sha256")
        if proof != _digest(doc) or doc["schema"] != "cotutorial.run-state/v1":
            return unknown
        meta, run, saved = doc["scan"], doc["run"], doc["saved_at"]
        now = int(time.time())
        if type(saved) is not int or not 0 < saved <= now or run["run_id"] != run_id:
            return unknown
        if (
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", meta["vm"])
            or type(meta["year"]) is not int
            or not 2000 <= meta["year"] <= 2099
        ):
            return unknown
        plan = _plan(meta["year"], meta["source"], meta["vm"])
        if (
            plan.to_dict() != doc["tutorial"]
            or run["plan_hash"] != plan.plan_hash
            or run["tutorial_id"] != plan.id
            or run["schema"] != "cotutorial.run/v1"
        ):
            return unknown
        steps = run["step_results"]
        if set(steps) != {s.id for s in plan.steps} or any(
            _step(v["reason"], v) != v for v in steps.values()
        ):
            return unknown
        status = run["overall_status"]
        if status not in {
            "running",
            "completed",
            "partial",
            "awaiting_human",
            "blocked",
        }:
            return unknown
        if status != "running" and any(
            step["status"] in {"running", "pending"} for step in steps.values()
        ):
            return unknown
        if status == "completed" and (
            meta["reason"]
            or not all(s["status"] == "completed" for s in steps.values())
        ):
            return unknown
        if meta["reason"] not in (REASONS | {""}):
            return unknown
        if status == "running" and now - saved > STALE_SECONDS:
            status = "STALE"
            steps = {
                k: {**v, "status": "STALE", "reason": "stale"}
                if v["status"] == "running"
                else v
                for k, v in steps.items()
            }
        return {
            "run_id": run_id,
            "overall_status": status,
            "step_results": steps,
            "saved_at": saved,
            "plan_hash": plan.plan_hash,
            "snapshot_sha256": proof,
            "reason": "stale" if status == "STALE" else meta["reason"],
            "title": plan.title,
            "scenario_id": plan.id,
            "template_id": plan.id,
            "goal_text": plan.summary,
            "tutorial": plan.to_dict(),
        }
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return unknown
