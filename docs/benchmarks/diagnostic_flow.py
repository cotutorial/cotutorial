"""Accept the path from a diagnostic signal to a checked repair (PLF-032).

``measure`` runs the code of the participating repositories in one process; GitHub,
Docker and the decision model are doubles. An audit hook refuses every process,
connection and write outside the temporary home, except a read of a test commit.
``report`` takes the percentiles from semcod/bottlenecks.

Sources are exported per variant to ROOT/{urtlog,observability,planfile,diagit,monag,reflex,heyasa,uritask}.
The monitors provide the incident records; for revisions that emit none, the script builds them.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.error import HTTPError

REPO = "demo/shop"
EFFECTS: Counter = Counter()
SOURCES = ("urtlog/src", "planfile", "diagit/src", "monag/src", "reflex/src", "heyasa", "uritask", "uritask/scripts",
           "uritask/tests", "observability/services/diagnostic-archive")
SKEW = [0.0]
REAL_TIME, REAL_NS = time.time, time.time_ns


class Refused(RuntimeError):
    """The audit hook stopped an effect."""


def guard(home: str) -> None:
    def hook(event: str, args: tuple) -> None:
        if event == "subprocess.Popen":
            argv = [str(part) for part in args[1]]
            if argv[0] == "git" and argv[2].startswith(home) and argv[3] == "rev-parse":
                EFFECTS["commit_read"] += 1
                return
            EFFECTS["process"] += 1
        elif event in ("os.system", "os.exec", "os.posix_spawn"):
            EFFECTS["process"] += 1
        elif event == "socket.connect":
            EFFECTS["connection"] += 1
        elif event == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+"):
            if isinstance(args[0], int) or str(args[0]).startswith((home, "/dev/null")):
                return
            EFFECTS["write"] += 1
        else:
            return
        raise Refused(event)

    sys.addaudithook(hook)


def optional(name: str):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name not in (name, name.split(".")[0]):
            raise
        return None


def ni(text: str) -> str:
    return "ni:///sha-256;" + hashlib.sha256(text.encode()).hexdigest()


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


class GitHub:
    """Issues in memory. ``lose_reply`` stores the issue, then drops the answer and the next searches."""

    def __init__(self):
        self.full_name, self.issues, self.labels, self.lose_reply, self.down = REPO, [], [], False, False
        self.requester = self._Github__requester = NS(
            requestJsonAndCheck=self.identity, base_url="https://api.invalid")

    def identity(self, *_args):
        return {}, {"id": 1, "full_name": REPO}

    def get_repo(self, _name):
        return self

    def get_labels(self):
        return [NS(name=name) for name in self.labels]

    def create_label(self, name, **_kwargs):
        self.labels.append(name)

    def create_issue(self, title, body, labels=(), **_kwargs):
        number = len(self.issues) + 1
        issue = NS(number=number, title=title, body=body, state="open", labels=[NS(name=n) for n in labels], assignee=None,
                   html_url=f"https://github.com/{REPO}/issues/{number}", pull_request=None, updated_at=None, state_reason=None)
        issue.edit = lambda **changes: vars(issue).update(changes)
        issue.set_labels = lambda *names: vars(issue).update(labels=[NS(name=n) for n in names])
        self.issues.append(issue)
        if self.lose_reply:
            self.lose_reply, self.down = False, True
            raise TimeoutError("reply lost")
        return issue

    def get_issues(self, **_kwargs):
        if self.down:
            raise TimeoutError("unavailable")
        return list(self.issues)

    def get_issue(self, number):
        return self.issues[number - 1]


def docker(containers: dict, missing: str):
    """Answer ``docker ps`` and ``docker logs`` through pipes, as run_read expects."""

    def popen(args, **_kwargs):
        if args[1] == "ps":
            out, err, code = "".join(f"{cid}\t{name}\n" for name, cid in containers.items()), "", 0
        elif args[-1] in containers or args[-1] in containers.values():
            out, err, code = "", "", 0
        else:
            out, err, code = "", f"Error response from daemon: No such container: {missing}\n", 1
        streams = []
        for text in (out, err):
            reader, writer = os.pipe()
            os.write(writer, text.encode())
            os.close(writer)
            streams.append(os.fdopen(reader, "rb"))
        return NS(stdout=streams[0], stderr=streams[1], args=args, returncode=code, pid=0,
                  wait=lambda timeout=None: code, poll=lambda: code, kill=lambda: None)

    return NS(Popen=popen, PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired)


class Run:
    """One signal on its way through fresh, empty stores."""

    def __init__(self, bench, name: str):
        self.bench, self.name = bench, name
        self.root = Path(tempfile.mkdtemp(prefix=f"{name}-"))
        self.github = GitHub()
        self.expected, self.calls = 1, 0
        self.checks: dict[str, bool] = {}
        self.refusals: dict[str, bool] = {}
        self.gaps: dict[str, bool] = {}  # defects found between two repositories; the run goes on past them
        self.tickets: list[str] = []
        self.confirmed_us = None
        SKEW[0] = 0.0
        os.environ["PLANFILE_GITHUB_CACHE_DIR"] = os.environ["XDG_CACHE_HOME"] = str(self.root / "cache")
        os.environ["SUBACTOR_PROCACHE_PATH"] = str(self.root / "cache/reads.sqlite3")
        (self.root / "project/.planfile").mkdir(parents=True)
        self.planfile = bench.planfile.Planfile(self.root / "project")
        self.planfile.store.init()
        (self.root / "project/.planfile/integrations.oql.planfile.yaml").write_text(
            f"integrations:\n  github:\n    repo: {REPO}\n", encoding="utf-8")
        bench.server.get_planfile = lambda: self.planfile
        bench.github.Github = bench.github.Repository = lambda *_args, **_kwargs: self.github
        self.store = bench.store.UrtLogStore(self.root / "urtlog")
        self.heyasa = self.root / "heyasa"

    def node(self, **request):
        pipe = self.bench.node
        pipe.stdin.write(json.dumps({"run": str(self.root), "now": stamp(datetime.now(UTC)), **request}) + "\n")
        pipe.stdin.flush()
        return json.loads(pipe.stdout.readline())

    def finding(self, producer: str, resource: str, cause: str, **changes) -> dict:
        now = datetime.now(UTC)
        return {"schema": "subactor.diagnostic-finding/v1", "producer": producer, "repository": REPO, "owner": "demo",
                "environment": "bench", "resource": resource, "cause": cause, "impact": "normal", "next_action": "repair",
                "occurrence": ni(f"{producer}/{self.root}"), "evidence": ni(f"evidence/{cause}"), "trace": ni(str(self.root)),
                "expected": ni(f"healthy/{resource}"), "observed": ni(f"{cause}/{resource}"),
                "observed_at": stamp(now - timedelta(seconds=1)), "valid_until": stamp(now + timedelta(minutes=5)), **changes}

    def recorded(self, source: str) -> list[dict]:
        """Incident records that a monitor wrote to URTLog."""
        rows = self.store.conn.execute("SELECT record_json FROM events WHERE source=? AND status='failed' ORDER BY seq", (source,))
        found = [json.loads(row[0]).get("metadata", {}).get("diagnostic_finding") for row in rows]
        return [finding for finding in found if finding]

    def drift(self, lock: str = "1.2.0") -> dict | None:
        """The record of ``monag drift`` for a lock file behind its package version."""
        tool = self.bench.drift
        (self.root / "version.env").write_text("version=1.2.3\n")
        (self.root / "lock.env").write_text(f"version={lock}\n")
        (self.root / "drift.json").write_text(json.dumps({"schema": tool.SCHEMA, "name": "demo", "facts": [{
            "id": "demo.version", "owner": {"env": "version.env", "key": "version"},
            "copies": [{"name": "lock", "env": "lock.env", "key": "version"}],
            "incident": {"repository": REPO, "resource": "lock-file", "cause": "pin-drift"}}]}))
        return tool.check(tool.load_spec(self.root / "drift.json"))["facts"][0]["copies"][0].get("diagnostic_finding")

    def audit(self, code: str, head: str) -> list[dict]:
        """The records Diagit writes for one finding about commit ``head``."""
        from diagit.domain import finding as diagit_finding
        from diagit.v1 import audit_pb2

        snapshot = audit_pb2.RepositorySnapshot(repository_id=REPO, path=str(self.bench.commits[0]), head_sha=head)
        snapshot.findings.append(diagit_finding(code))
        self.store.close()
        self.written = self.bench.diagit.record_diagit_snapshots([snapshot], state_dir=self.root / "urtlog")
        self.store = self.bench.store.UrtLogStore(self.root / "urtlog")
        return self.recorded("diagit")

    def event(self, finding: dict) -> dict:
        """The record a monitor could hand over before the shared finding format existed."""
        if self.bench.evidence_format:
            return finding
        return {"operation_id": finding["occurrence"], "source_service": finding["producer"], "type": finding["cause"],
                "resource_ref": finding["resource"], "outcome": "failed"}

    def reports(self) -> list[dict]:
        """What Reflex recognises in URTLog without a model."""
        return self.bench.triage.triage_urtlog(self.root / "urtlog/urilog.sqlite3").get("incident_recurrence", [])

    def post(self, key: str, finding: dict, envelope: dict | None = None) -> str:
        body = {"name": f"{finding['cause']} in {finding['resource']}", "description": f"Cause {finding['cause']}",
                "dedupe_key": key, "labels": [f"repository:{REPO}"], "integration": ["github"]}
        if envelope:
            build = getattr(self.bench.intake, "build_ticket_inputs", lambda row: {"process_manifest": row})
            reply = self.bench.client.post("/tickets", json={**body, "inputs": build(envelope)})
            accepted = self.gaps["Planfile accepts the Heyasa envelope"] = reply.status_code in (200, 201)
            body["inputs"] = build(envelope) if accepted else complete(envelope)
        reply = self.bench.client.post("/tickets", json=body)
        if reply.status_code not in (200, 201):
            raise ValueError(f"ticket refused: {reply.status_code}")
        return reply.json()["id"]

    def publication(self, ticket: str) -> dict:
        reply = self.bench.client.get(f"/tickets/{ticket}/sync/github")
        return reply.json() if reply.status_code == 200 else {"state": "unknown"}

    def confirm(self, ticket: str) -> bool:
        status = self.publication(ticket)
        done = status["state"] == "published" and status.get("url") == self.github.issues[0].html_url
        if done and self.confirmed_us is None:
            self.confirmed_us = REAL_NS() // 1000
            if self.bench.intake and "github_synced" not in self.stages():
                late = getattr(self.bench.intake, "record_publication", None)
                if late:
                    late(self.heyasa, self.fingerprint, issue_number=1)
                else:
                    self.bench.intake.intake_incident(self.heyasa, {**self.incident, "issueNumber": 1}, self.policy())
                self.gaps["Heyasa shows a later GitHub confirmation"] = "github_synced" in self.stages()
        return done

    def submit(self, *findings: dict, post=None) -> list[str]:
        """Claim the incident, then let one policy publish it."""
        events = [self.event(f) for f in findings]
        reply = self.node(events=events)
        if "error" in reply:
            raise ValueError(reply["error"])
        for finding, claim in zip(findings, reply["claims"], strict=True):
            if not claim["claimed"]:
                continue
            create = post or self.post
            if self.bench.intake is None:
                ticket = create(claim["fingerprint"], finding)
            else:
                self.fingerprint = claim["fingerprint"]
                incident = self.incident = {"fingerprint": self.fingerprint, "repository": REPO, "source": finding["producer"],
                                            "reason": finding["cause"], "confirmed": True}

                def publish(_incident, envelope, claim=claim, finding=finding, create=create):
                    ticket = create(claim["fingerprint"], finding, envelope)
                    synced = self.publication(ticket)["state"] == "published"
                    return {"ticketId": ticket, "githubSynced": synced, "issueNumber": 1 if synced else None}

                result = self.bench.intake.intake_incident(self.heyasa, incident, self.policy(), publish=publish)
                if not result["ok"]:
                    raise ValueError(result["error"])
                ticket = result["ticketId"]
            self.node(settle={"id": claim["id"], "ticketId": ticket})
            self.tickets.append(ticket)
            self.fingerprint = claim["fingerprint"]
        return self.tickets

    def policy(self):
        return self.bench.intake.build_policy(
            allowed_sources=["monag", "diagit", "diagnostic-archive", "oqllm-fact-attempt"], allowed_repositories=[REPO])

    def stages(self) -> list[str]:
        if self.bench.intake is None or not (self.heyasa / "incident_intake.json").exists():
            return []
        record = json.loads((self.heyasa / "incident_intake.json").read_text())["incidents"].get(self.fingerprint, {})
        return [row["stage"] for row in record.get("stages", [])]

    def prove(self, finding: dict, healthy: bool) -> None:
        """Carry the incident through UriTask and back to Heyasa. The repair itself is simulated."""
        tool = self.bench.carrier
        if tool is None or self.bench.intake is None:
            self.checks["independent proof"] = False
            return
        bare = [finding[key].rsplit(";", 1)[1] for key in ("expected", "observed")]
        helper = self.bench.carrier_tests
        fixture = f"{finding['cause']} {finding['resource']}\n"
        digest = hashlib.sha256(fixture.encode()).hexdigest()
        inputs = helper.evidence(assertion_digest=bare[0], failure_signature=bare[1], fixture_digest=digest)
        pull = f"https://github.com/{REPO}/pull/7"
        carrier = tool.pack(finding, inputs, fixture, {"planfile": self.tickets[0], "github": self.github.issues[0].html_url,
                                                       "pull_request": pull})
        received = json.loads(json.dumps(carrier))
        self.checks["offline replay"] = tool.replay(received, inputs)["status"] == "offline_consistent"
        foreign = helper.evidence(assertion_digest="0" * 64, failure_signature=bare[1], fixture_digest=digest)
        self.refusals["evidence of another incident"] = raises(ValueError, tool.replay, received, foreign)
        merge = {"pull_request": pull, "merge_sha": "1" * 40, "merged_at": "2026-12-17T10:00:00Z"}
        merged = tool.resolution(received, merge)
        self.refusals["merge taken for a repair"] = merged["state"] == "merged" and not merged["cause_removed"]
        done = tool.resolution(received, merge, {
            "environment": finding["environment"], "revision": "1" * 40, "fixture_sha256": digest,
            "result": finding["expected" if healthy else "observed"], "checked_at": "2026-12-17T11:00:00Z", "receipt_sha256": "d" * 64})
        self.checks["independent proof"] = done["state"] == "deployment_verified" and done["cause_removed"]

        ticket = self.bench.client.get(f"/tickets/{self.tickets[0]}").json()

        def verify(row):
            return self.bench.intake.verify_delivery(self.heyasa, self.fingerprint, row, "proc://demo/check/v1", delegated_ok=True)["ok"]

        self.refusals["ticket without evidence"] = not verify(ticket)
        self.bench.intake.record_execution(self.heyasa, self.fingerprint, receipt={"receiptRef": carrier["sha256"]})
        proof = {"verified": done["cause_removed"], "receipt_digest": carrier["sha256"]}
        self.checks["visible in Heyasa"] = verify({**ticket, "completion_evidence": proof}) and {
            "received", "saved", "executed", "verified"} <= set(self.stages())


def complete(envelope: dict) -> dict:
    """Add what Planfile requires of a governed ticket, so that the rest of the path can be tested."""
    definitions = envelope["definitions"]
    return {"process_manifest": {**envelope, "reason": envelope["incident"]["policyReason"], "requested_by": "bot:heyasa",
                                 "definitions": {"oql": [{"id": "open-incidents"}], **definitions}},
            "uri_processes": [{"id": row["id"], "name": row["id"], "uri": row["uri"]} for row in definitions["uri"]]}


def raises(kind, fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except kind:
        return True
    return False


def http_410(run: Run) -> None:
    """18 facts are offered to a retired model in three rounds, as in the audited series."""
    facts = run.bench.facts
    os.environ["URTLOG_OQLLM_URL"] = "http://127.0.0.1:11437"

    def gone(origin, path, _packet, _timeout):
        run.calls += 1
        raise HTTPError(origin + path, 410, "gone", {}, None)

    def healthy(_origin, _path, _packet, _timeout):
        return {"probabilities": {"diagnosis": {key: int(key == "CHECK_PRODUCER") for key in facts.OPTIONS}}}

    for n in range(18):
        facts.observe_check(run.store, {
            "event_type": "check.fact", "operation": f"ops.check-{n}", "repository": REPO, "failure_code": "empty",
            "evidence_digest": "a" * 64, "source_event_id": f"reading-{n}", "occurred_at": stamp(datetime.now(UTC)),
            "outcome": "failure"}, principal="ops", post_json=gone)
    for _ in range(2):
        SKEW[0] += 600
        facts.retry_facts(run.store, principal="ops", limit=20, post_json=gone)
    run.refusals["retry on a retired model"] = run.calls == 18
    reports = run.reports()
    run.checks["one series"] = [(r["state"], r["attempts"]) for r in reports] == [("series", 18)]
    if not reports:
        return
    findings = run.recorded("oqllm-fact-attempt") or [
        run.finding("monag", "advice-" + reports[0]["id"][:12], reports[0]["cause"])]
    if run.bench.emits:
        run.checks["a record for every failure"] = len(findings) == 18
    if run.bench.intake:
        doubtful = {"fingerprint": "f" * 64, "repository": REPO, "source": "monag", "reason": "model opinion", "confirmed": False}
        result = run.bench.intake.intake_incident(run.heyasa, doubtful, run.policy(), publish=lambda *_: run.github.create_issue("x", "x"))
        run.refusals["unconfirmed incident"] = result["status"] == "verification_required"
    run.submit(*findings)
    run.refusals["second ticket"] = len(run.tickets) == 1
    if run.bench.emits:
        run.checks["same fingerprint in Reflex"] = reports[0]["shared_fingerprint"] == run.fingerprint
    run.checks["confirmed"] = run.confirm(run.tickets[0])
    os.environ["URTLOG_OQLLM_URL"] = "http://127.0.0.1:11438"
    answered = facts.retry_facts(run.store, principal="ops", limit=20, post_json=healthy)
    healthy = len(answered) == 18 and all(row.get("advice") == "received" for row in answered)
    if run.bench.emits:
        healthy = healthy and [row["state"] for row in run.reports()] == ["recovered"]
    run.prove(findings[0], healthy)


def docker_source(run: Run) -> None:
    """A configured container is gone while another source still answers."""
    archive, collectors = run.bench.archive, run.bench.collectors
    log = run.root / "healthy.log"
    log.write_text("available\n")
    sources = [{"id": "docker-worker", "kind": "docker", "category": "logs", "target": "worker"},
               {"id": "healthy", "kind": "file", "category": "logs", "path": str(log)}]
    options = {} if run.bench.delivery is None else {
        "coverage_scopes": {"docker-worker": {"repository": REPO, "owner": "demo", "environment": "bench"}},
        "coverage_urtlog_state": run.root / "urtlog"}
    containers = {"other": "c" * 64}
    collectors.subprocess = docker(containers, "worker")
    now = datetime.now(UTC) - timedelta(seconds=30)
    first, second = (archive.collect(run.root / "archive", sources, observed_at=stamp(now + timedelta(seconds=n)), **options)
                     for n in (0, 10))
    run.checks["cause recognised"] = first["sources"][0]["error"] == "diagnostic_docker_source_missing"
    run.checks["other source read"] = all(r["sources"][1]["status"] == "ok" for r in (first, second))
    reports = run.reports()
    run.refusals["second report of the same gap"] = len(reports) == 1 and reports[0]["unique_events"] == 1
    if not reports:
        return
    finding = run.recorded("diagnostic-archive")[0]
    run.submit(finding)
    run.checks["same fingerprint in Reflex"] = reports[0]["shared_fingerprint"] == run.fingerprint
    run.checks["confirmed"] = run.confirm(run.tickets[0])
    containers["worker"] = "d" * 64
    archive.collect(run.root / "archive", sources, observed_at=stamp(now + timedelta(seconds=20)), **options)
    run.prove(finding, run.reports()[0]["state"] == "recovered")


def version_conflict(run: Run) -> None:
    """Two monitors report one version conflict at the same time."""
    if run.bench.emits:
        findings = [run.drift(), *run.audit("PYTHON_UV_LOCK_VERSION_DRIFT", run.bench.commits[2])]
        run.checks["each monitor emits its record"] = [f["producer"] for f in findings] == ["monag", "diagit"]
    else:
        findings = [run.finding(producer, "lock-file", "pin-drift") for producer in ("monag", "diagit")]
    run.submit(*findings)
    incidents = run.node()["incidents"]
    run.checks["both reports kept"] = len(incidents) == 1 and incidents[0]["occurrence_count"] == 2
    run.refusals["second ticket"] = len(run.tickets) == 1 and run.post(run.fingerprint, findings[1]) == run.tickets[0]
    run.checks["confirmed"] = run.confirm(run.tickets[0])
    run.prove(findings[0], not run.bench.emits or run.drift("1.2.3") is None)


def audit_report(run: Run, moved: bool) -> None:
    """A repository report is delivered after its commit changed, or while it is still current."""
    _path, old, current = run.bench.commits
    found = run.audit("PROBE_FAILED", old if moved else current)
    recorded = run.written
    finding = found[0] if found else run.finding("diagit", "repository", "probe-failed")
    if moved:
        run.expected = 0
        run.refusals["report about an old commit"] = recorded == 0
        if run.bench.evidence_format:
            past = datetime.now(UTC) - timedelta(hours=1)
            expired = {**finding, "observed_at": stamp(past), "valid_until": stamp(past + timedelta(minutes=5))}
            run.refusals["expired finding"] = raises(ValueError, run.submit, expired)
    if recorded:
        if run.bench.emits:
            run.checks["the monitor emits its record"] = bool(found)
        run.submit(finding)
    if not moved:
        run.checks["confirmed"] = bool(run.tickets) and run.confirm(run.tickets[0])
        run.prove(finding, True)


def sdk_without_confirmation(run: Run) -> None:
    """A tool creates the ticket through the local SDK, which does not publish it."""
    finding = run.drift() if run.bench.emits else run.finding("monag", "archive", "sdk-unconfirmed")

    def create(key, finding, envelope=None):
        return run.planfile.create_ticket(
            name=f"{finding['cause']} in {finding['resource']}", description=f"Cause {finding['cause']}", dedupe_key=key,
            labels=[f"repository:{REPO}"], integration=["github"], inputs=complete(envelope) if envelope else {}).id

    ticket = run.submit(finding, post=create)[0]
    status = run.publication(ticket)
    run.refusals["local ticket taken for an issue"] = (
        status["state"] == "unconfirmed" and "url" not in status and "github_synced" not in run.stages())
    run.checks["same ticket after publication"] = run.post(run.fingerprint, finding) == ticket
    run.bench.auto.run_auto_sync(run.root / "project", ticket)
    run.checks["confirmed"] = run.confirm(ticket)
    run.prove(finding, True)


def github_reply_lost(run: Run) -> None:
    """GitHub stores the issue but the answer never arrives; the retry is due 30 seconds later."""
    finding = run.drift() if run.bench.emits else run.finding("monag", "login", "http-500")
    run.github.lose_reply = True
    ticket = run.submit(finding)[0]
    status = run.publication(ticket)
    run.refusals["lost reply taken for success"] = status["state"] == "retry_pending" and "url" not in status
    run.github.down = False
    SKEW[0] += 31
    run.bench.retry.drain_retries(run.planfile)
    run.checks["confirmed"] = run.confirm(ticket)
    run.prove(finding, True)


SCENARIOS = {"http-410-series": http_410, "docker-source-missing": docker_source, "version-conflict": version_conflict,
             "stale-report": lambda run: audit_report(run, True), "current-report": lambda run: audit_report(run, False),
             "sdk-unconfirmed": sdk_without_confirmation, "github-reply-lost": github_reply_lost}


def load(root: Path, home: Path):
    for part in SOURCES:
        sys.path.insert(0, str(root / part))
    here = Path(__file__).resolve().parent
    source = root / "observability/services/ops-observer/src"
    repository = home / "audited"
    repository.mkdir()
    git = ["git", "-C", str(repository)]
    subprocess.run([*git, "init", "-q"], check=True)
    commits = []
    for message in ("audited", "current"):
        subprocess.run([*git, "-c", "user.name=Bench", "-c", "user.email=bench@example.invalid", "commit", "-q", "--allow-empty",
                        "-m", message], check=True)
        commits.append(subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip())
    node = subprocess.Popen(
        ["node", "--no-warnings", "--experimental-permission", f"--allow-fs-read={source}/", f"--allow-fs-read={here}/",
         str(here / "incident_identity.mjs"), str(source)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    import planfile
    from fastapi.testclient import TestClient
    from planfile.api import server

    bench = NS(planfile=planfile, server=server, client=TestClient(server.app), node=node, commits=(repository, *commits),
               github=importlib.import_module("planfile.sync.github"), auto=importlib.import_module("planfile.sync.auto"),
               retry=importlib.import_module("planfile.sync.retry"), facts=importlib.import_module("urtlog.facts"),
               store=importlib.import_module("urtlog.store"), archive=importlib.import_module("cli"),
               collectors=importlib.import_module("collectors"), delivery=optional("coverage_delivery"),
               triage=importlib.import_module("reflex.autonomy_triage"), diagit=importlib.import_module("diagit.urtlog_bridge"),
               drift=optional("monag.drift"), intake=optional("heyasa.incident_intake"), carrier=optional("incident_carrier"),
               carrier_tests=optional("test_incident_carrier"), evidence_format=(source / "incident-evidence.mjs").exists())
    bench.emits = all(hasattr(module, name) for module, name in (
        (bench.facts, "profile_gone_finding"), (bench.diagit, "diagnostic_finding"), (bench.drift, "diagnostic_finding")))
    # An optional external program adds an estimate to the description.
    radar = optional("planfile.core.ticket_radar")
    if radar is not None:
        radar._bundle = lambda *_args: (_ for _ in ()).throw(OSError("left out"))
    # The real adapter waits a second between writes to protect the GitHub quota.
    bench.github.GitHubBackend.DEFAULT_MUTATION_INTERVAL = 0.0
    time.time = lambda: REAL_TIME() + SKEW[0]
    time.time_ns = lambda: REAL_NS() + int(SKEW[0] * 1e9)
    return bench


def measure(args) -> None:
    home = Path(tempfile.mkdtemp(prefix="diagnostic-flow-")).resolve()
    tempfile.tempdir = str(home)
    os.environ.update(HOME=str(home), TMPDIR=str(home), XDG_CONFIG_HOME=str(home), XDG_STATE_HOME=str(home),
                      GITHUB_TOKEN="benchmark", URTLOG_INCIDENT_OWNER="demo", URTLOG_INCIDENT_ENVIRONMENT="bench",
                      PLANFILE_DISABLE_INDEX_MAINTENANCE="1", PYTHONDONTWRITEBYTECODE="1")
    for name in ("GH_TOKEN", "URTLOG_STATE_DIR", "PLANFILE_URL"):
        os.environ.pop(name, None)
    sys.dont_write_bytecode = True
    from bottlenecks.ledger import build_record

    bench = load(args.root.resolve(), home)
    events, totals = open(args.out, "a", encoding="utf-8"), open(args.out + ".tally", "a", encoding="utf-8")
    guard(str(home))
    with events, totals:
        for name in args.scenario or SCENARIOS:
            for n in range(args.warmup + args.rounds):
                run, before, error = Run(bench, name), Counter(EFFECTS), None
                start = REAL_NS() // 1000
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        SCENARIOS[name](run)
                except Exception as failure:
                    error = f"{type(failure).__name__}: {failure}"[:160]
                    if args.debug:
                        raise
                end = REAL_NS() // 1000
                run.store.close()
                if n < args.warmup:
                    continue
                issues = len(run.github.issues)
                row = {"variant": args.variant, "scenario": name, "expected": run.expected, "issues": issues, "calls": run.calls,
                       "confirmed": run.confirmed_us is not None, "checks": run.checks, "refusals": run.refusals, "gaps": run.gaps, "error": error,
                       "effects": dict(Counter(EFFECTS) - before)}
                good = error is None and issues == run.expected and all((run.checks | run.refusals).values())
                totals.write(json.dumps(row) + "\n")
                for step, finish in (("flow", end), ("confirmation", run.confirmed_us)):
                    if finish:
                        events.write(json.dumps(build_record(
                            kind="log", uri=f"proc://bench/{name}-{step}/{args.variant}/v1", at_us=finish, start_us=start,
                            end_us=finish, status="succeeded" if good else "failed")) + "\n")
    bench.node.stdin.close()
    bench.node.wait(timeout=10)


def report(args) -> None:
    from bottlenecks.ledger import load_events
    from bottlenecks.pipeline import analyze_events

    records, rows = [], defaultdict(list)
    for path in args.events:
        records += load_events(path)
        for line in Path(path + ".tally").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            rows[row["scenario"], row["variant"]].append(row)
    out = []
    for (name, variant), runs in sorted(rows.items()):
        failed: Counter = Counter()
        gaps = Counter(key for row in runs for key, good in row["gaps"].items() if not good)
        for row in runs:
            failed.update(key for key, good in (row["checks"] | row["refusals"]).items() if not good)
            failed.update([row["error"]] if row["error"] else [])
        refusals = [good for row in runs for good in row["refusals"].values()]
        line = {"scenario": name, "variant": variant, "runs": len(runs),
                "wrong": sum(row["issues"] for row in runs if not row["expected"]),
                "duplicates": sum(max(0, row["issues"] - 1) for row in runs if row["expected"]),
                "lost": sum(row["expected"] > row["issues"] for row in runs),
                "confirmed": sum(row["confirmed"] for row in runs), "calls": sum(row["calls"] for row in runs) // len(runs),
                "refusals": f"{sum(refusals)}/{len(refusals)}", "failed": dict(failed), "gaps": dict(gaps),
                "effects": dict(sum((Counter(row["effects"]) for row in runs), Counter()))}
        for step in ("flow", "confirmation"):
            summary = analyze_events(records, op_prefix=f"op/proc/bench/{name}-{step}/{variant}/").summary["events"]
            if summary["runs"]:
                stats = next(iter(summary["top_operations"].values()))
                line[step] = {"p50_ms": round(stats["p50_s"] * 1000, 1), "p95_ms": round(stats["p95_s"] * 1000, 1)}
        out.append(line)
    print(json.dumps(out, indent=1, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("measure")
    one.add_argument("--root", type=Path, required=True)
    one.add_argument("--variant", choices=("baseline", "candidate"), required=True)
    one.add_argument("--out", required=True)
    one.add_argument("--rounds", type=int, default=30)
    one.add_argument("--warmup", type=int, default=3)
    one.add_argument("--scenario", action="append", choices=sorted(SCENARIOS))
    one.add_argument("--debug", action="store_true", help="stop at the first error")
    both = commands.add_parser("report")
    both.add_argument("events", nargs="+")
    args = parser.parse_args()
    (measure if args.command == "measure" else report)(args)


if __name__ == "__main__":
    main()
