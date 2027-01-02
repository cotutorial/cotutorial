"""Collect an explicit local OWNER_READBACK for Atlas r6.103 (CoTutorial 0.14.0).

Run with Python 3.11+ and --input pointing at a sanitized observation export.
Pass --runtime REPO CHECKOUT INSTALLED_PACKAGE for each independently located
package directory. Only operator arguments select local roots. The export can
supply an exact revision, CLI and distribution versions and their environment
binding. Its claim of a byte match alone is insufficient.

Pipe stdout to a private file and use the unchanged integration-qualification-0.1
start.sh --input with that file. Keep the two stages separate. The standard
CoTutorial tutorial runs the synthetic example by default. A match here concerns
package files only. It cannot certify a loaded process, a signed build or
production acceptance. Python bytecode caches are excluded.

The CoTutorial 0.14.0 reference source is
ed26d317dfba3077f591984f7eaf4692696dc17b. Its tutorial loader expects
the JSON block from integration-qualification.cotutorial.md as a standalone
file. Only run the independently reviewed fixture probe in isolation.
Even --dry-run can execute a read step. An unsigned tutorial receipt cannot
supply owner evidence. Use the original start.sh for owner data instead.
The reference SHA alone cannot establish the installed wheel's provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
from collections import Counter
from pathlib import Path


SCHEMA = "atlas.integration-observation/v1"
LIMIT = 2_000_000
PACKAGES = {
    "cotutorial/cotutorial": "src/cotutorial",
    "semcod/planfile": "planfile",
    "tellmesh/uri2flow": "uri2flow",
    "uritime/uribus": "src/uribus",
    "uritime/urtlog": "src/urtlog",
    "uritime/urireactor": "src/urireactor",
    "wellmanifest/registry": "src/wellmanifest_registry",
    "wellmanifest/wellman": "src/wellman",
}
REPOS = set(PACKAGES) | {"cotutorial/tutops", "wellmanifest/policy-dsl"}
CONTEXTS = {
    "governance / remote lifecycle", "governance / enforce", "onedev/local-verify",
    "test", "windows-governance", "ci-loop", "notify", "freshness", "test (3.10)", "test (3.13)",
}
STAGES = ("event", "decision", "ticket", "procedure", "receipt")


def read_file(path: Path, limit: int) -> bytes:
    # Never block on an injected pipe or follow a replaced final symlink.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("file boundary")
        data = stream.read(limit + 1)
        if len(data) != info.st_size or os.fstat(fd).st_mtime_ns != info.st_mtime_ns:
            raise ValueError("changed file")
        return data


def read_input(path: Path) -> dict:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("ambiguous key")
        return result

    def finite(text):
        number = float(text)
        if not math.isfinite(number):
            raise ValueError("invalid number")
        return number

    return json.loads(read_file(path, LIMIT).decode("utf-8"), object_pairs_hook=unique,
                      parse_float=finite, parse_constant=finite)


def source_tree(repo: str, root: Path, revision: str) -> bytes:
    """Read the explicit commit from a local checkout only. Never fetch."""
    if not (root / ".git").exists() or root.is_symlink():
        raise ValueError("checkout required")
    environment = {
        "PATH": os.defpath, "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "",
        "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
    }

    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=root, env=environment, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=15,
        ).stdout

    origin = git("config", "--local", "--get-all", "remote.origin.url").decode().splitlines()
    if len(origin) != 1 or origin[0].removesuffix(".git") not in (
        f"git@github.com:{repo}", f"https://github.com/{repo}",
    ):
        raise ValueError("repository mismatch")
    if git("cat-file", "-t", revision) != b"commit\n":
        raise ValueError("commit required")
    return git("ls-tree", "-rz", "--full-tree", revision, "--", PACKAGES[repo])


def matches_package(repo: str, revision: str, checkout: Path, package: Path) -> bool:
    """Compare every regular tracked blob, including package data and extra files."""
    try:
        tree = source_tree(repo, checkout, revision)
        prefix = PACKAGES[repo].encode() + b"/"
        if not tree or not tree.endswith(b"\0") or len(tree) > LIMIT or package.is_symlink():
            return False
        expected = {}
        for entry in tree[:-1].split(b"\0"):
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.split()
            if mode not in (b"100644", b"100755") or kind != b"blob" or not name.startswith(prefix):
                return False
            rel = name[len(prefix):].decode()
            if not rel or rel in expected:
                return False
            expected[rel] = oid.decode()
        pending = [package]
        remaining = 128 * 1024 * 1024
        entries = 0
        while pending:
            directory = pending.pop()
            for path in directory.iterdir():
                entries += 1
                if entries > 20_000 or path.is_symlink():
                    return False
                if directory.name == "__pycache__":
                    if path.suffix != ".pyc" or not path.is_file():
                        return False
                    continue
                if path.is_dir():
                    pending.append(path)
                    continue
                oid = expected.pop(path.relative_to(package).as_posix(), None)
                if oid is None:
                    return False
                data = read_file(path, min(remaining, 16 * 1024 * 1024))
                remaining -= len(data)
                blob = b"blob %d\0" % len(data) + data
                if hashlib.new("sha1" if len(oid) == 40 else "sha256", blob,
                               usedforsecurity=False).hexdigest() != oid:
                    return False
        return not expected
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def rows(obj, key, bound=500):
    values = obj.get(key, [])
    if not isinstance(values, list) or len(values) > bound or not all(isinstance(v, dict) for v in values):
        raise ValueError("row boundary")
    return values


def matching(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def revision(value):
    return matching(value, r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def opaque(value):
    """Preserve equality of identifiers without publishing their source text."""
    if isinstance(value, str) and value.strip() and len(value) <= 160:
        return "id-" + hashlib.sha256(value.encode()).hexdigest()
    return None


def identity(row, runtimes, gaps):
    repo = row.get("repo")
    if not isinstance(repo, str) or repo not in REPOS:
        raise ValueError("unknown tool")
    source = revision(row.get("source_sha"))
    declared = revision(row.get("runtime_source_sha"))
    runtime = None
    if declared and declared != source:
        runtime = declared
        gaps.add("SOURCE_RUNTIME_DISAGREEMENT")
    elif source and repo in runtimes and matches_package(repo, source, *runtimes[repo]):
        runtime = source
    else:
        gaps.add("RUNTIME_UNVERIFIED")
    version = r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}(?:\.?(?:dev|rc|a|b)[0-9]{1,6})?"
    cli = matching(row.get("cli_version"), version)
    dist = matching(row.get("distribution_version"), version)
    same = row.get("same_environment") is True
    if not (cli and dist and same):
        gaps.add("INCOMPLETE_PROVENANCE")
    return dict(repo=repo, source_sha=source, runtime_source_sha=runtime,
                cli_version=cli, distribution_version=dist, same_environment=same)


def record(row):
    stage, outcome, repo = row.get("stage"), row.get("outcome"), row.get("repo")
    ticket = row.get("ticket_id")
    return dict(
        stage=stage if stage in STAGES else None, event_id=opaque(row.get("event_id")),
        causation_id=opaque(row.get("causation_id")), correlation_id=opaque(row.get("correlation_id")),
        repo=repo if isinstance(repo, str) and repo in REPOS else opaque(repo),
        ticket_id=matching(ticket, r"PLF-[0-9]{1,12}") or opaque(ticket),
        head=revision(row.get("head")), artifact_sha=matching(row.get("artifact_sha"), r"[0-9a-f]{64}"),
        store_id=opaque(row.get("store_id")), contract_id=opaque(row.get("contract_id")),
        outcome=outcome if outcome in ("PASS", "HOLD", "FAIL", "UNKNOWN") else None,
    )


def trace(row, gaps):
    correlation = opaque(row.get("correlation_id"))
    records = [record(r) for r in rows(row, "records", 100)]
    ids = {r["event_id"] for r in records}
    # Each stage must describe its own event. The first cannot depend on the last.
    if (None in ids or len(ids) != len(records)
            or any(r["stage"] == "event" and r["causation_id"] in ids for r in records)):
        gaps.add("AMBIGUOUS_TRACE")
        correlation = None
    return dict(correlation_id=correlation, records=records)


def ci_pair(pair):
    def context(name):
        return name if isinstance(name, str) and name in CONTEXTS else opaque(name)

    expected = pair.get("expected_contexts", [])
    if not isinstance(expected, list) or len(expected) > 100:
        raise ValueError("context boundary")
    names = [context(name) for name in expected]
    result = {k: revision(pair.get(k)) for k in ("head", "base", "merge")}
    result["expected_contexts"] = names if all(names) else []
    result["observed"] = [
        dict(context=context(row.get("context")), head=revision(row.get("head")),
             base=revision(row.get("base")),
             conclusion="success" if row.get("conclusion") == "success" else "unknown")
        for row in rows(pair, "observed", 100)
    ]
    for key in ("test_seconds", "queue_seconds"):
        value = pair.get(key)
        result[key] = value if type(value) in (float, int) and value >= 0 else None
    return result


def collect(value: dict, runtimes: dict) -> dict:
    if (not isinstance(value, dict) or value.get("schema") != SCHEMA
            or value.get("input_kind") != "OWNER_READBACK"):
        raise ValueError("owner observation required")
    gaps = set()
    items = rows(value, "tools")
    counts = Counter(r["repo"] for r in items if isinstance(r.get("repo"), str))
    if any(n > 1 for n in counts.values()):
        gaps.add("AMBIGUOUS_TOOL")
    unique = {repo: paths for repo, paths in runtimes.items() if counts[repo] == 1}
    tools = [identity(row, unique, gaps) for row in items]
    traces = [trace(t, gaps) for t in rows(value, "traces")]
    ci = [ci_pair(pair) for pair in rows(value, "ci")]
    for data, reason in ((tools, "NO_TOOL_EVIDENCE"), (traces, "NO_CAUSAL_TRACE"), (ci, "NO_CI")):
        if not data:
            gaps.add(reason)
    return dict(schema=SCHEMA, input_kind="OWNER_READBACK", tools=tools, traces=traces, ci=ci,
                authority=False, production="HOLD", gaps=sorted(gaps))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--runtime", nargs=3, action="append", default=[],
                        metavar=("REPO", "CHECKOUT", "INSTALLED_PACKAGE"))
    args = parser.parse_args(argv)
    try:
        runtime = {}
        for repo, root, package in args.runtime:
            if repo not in PACKAGES or repo in runtime:
                raise ValueError("ambiguous runtime")
            runtime[repo] = (Path(root), Path(package))
        output = json.dumps(collect(read_input(args.input), runtime), sort_keys=True, allow_nan=False)
        if len(output) + 1 > LIMIT:
            raise ValueError("output exceeds probe limit")
    except (OSError, ValueError, RecursionError):
        print("Invalid or oversized local owner observation", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
