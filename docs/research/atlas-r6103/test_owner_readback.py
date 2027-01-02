"""Offline checks for the Atlas owner projection. No service or CI access."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import owner_readback as adapter


REPO = "semcod/planfile"
BASE, HEAD, MERGE = (c * 40 for c in "abc")
PRIVATE = "private content outside the evidence contract"


def observation():
    identities = dict(store_id="store-A", ticket_id="PLF-11", repo=REPO, head=HEAD,
                      artifact_sha="4" * 64, contract_id="contract-04")
    chain = []
    for n, stage in enumerate(("event", "decision", "ticket", "procedure", "receipt")):
        row = dict(stage=stage, event_id=f"id-{n}", correlation_id="shared",
                   causation_id=f"id-{n - 1}" if n else None, details=PRIVATE)
        if n >= 2:
            row.update(identities)
        chain.append(row)
    chain[-1]["outcome"] = "PASS"
    name = "onedev/local-verify"
    return {
        "schema": "atlas.integration-observation/v1", "input_kind": "OWNER_READBACK",
        "tools": [dict(repo=REPO, source_sha=HEAD, cli_version="1.2.3",
                       distribution_version="1.2.3", same_environment=True, env=PRIVATE)],
        "traces": [dict(correlation_id="shared", records=chain, contents=PRIVATE)],
        "ci": [dict(base=BASE, head=HEAD, merge=MERGE, expected_contexts=[name],
                    observed=[dict(base=BASE, head=HEAD, context=name, conclusion="success", log=PRIVATE)],
                    test_seconds=2.125, queue_seconds=0, issue=PRIVATE)],
        "notes": PRIVATE, "production": "APPROVED", "authority": True,
    }


class OwnerReadbackTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.export = self.root / "input.json"

    def run_cli(self, value, *args):
        self.export.write_text(json.dumps(value), encoding="utf-8")
        before = self.export.read_bytes()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = adapter.main(["--input", str(self.export), *map(str, args)])
        self.assertEqual(self.export.read_bytes(), before)
        self.assertNotIn(PRIVATE, out.getvalue() + err.getvalue())
        self.assertNotIn(str(self.root), out.getvalue() + err.getvalue())
        return status, out.getvalue(), err.getvalue()

    def test_owner_shape_and_minimal_replay(self):
        value = observation()
        with patch.object(subprocess, "run", side_effect=AssertionError("implicit tool execution")):
            rc, output, _ = self.run_cli(value)
        self.assertEqual(rc, 0)
        data = json.loads(output)
        self.assertEqual((data["schema"], data["input_kind"]),
                         ("atlas.integration-observation/v1", "OWNER_READBACK"))
        self.assertIs(data["authority"], False)
        self.assertEqual(data["production"], "HOLD")
        self.assertIsNone(data["tools"][0]["runtime_source_sha"])
        self.assertIn("RUNTIME_UNVERIFIED", data["gaps"])
        records = data["traces"][0]["records"]
        self.assertEqual([r["stage"] for r in records], ["event", "decision", "ticket", "procedure", "receipt"])
        self.assertEqual(len({r["event_id"] for r in records}), 5)
        for previous, current in zip(records, records[1:]):
            self.assertEqual(previous["event_id"], current["causation_id"])
        self.assertTrue(all(r["correlation_id"] == data["traces"][0]["correlation_id"] for r in records))
        self.assertNotIn("shared", output)
        self.assertEqual(records[2]["ticket_id"], "PLF-11")
        self.assertEqual(records[-1]["outcome"], "PASS")
        self.assertEqual(data["ci"][0]["observed"][0]["head"], HEAD)
        self.assertEqual(data["ci"][0]["test_seconds"], 2.125)

    def test_never_convert_a_fixture_or_unknown_input(self):
        for change in (dict(input_kind="FIXTURE"), dict(schema="unknown"), dict(input_kind=None),
                       dict(tools=[{}] * 501), dict(ci=[{"observed": [{}] * 101}]),
                       dict(traces=[{"records": [{}] * 101}]), dict(traces=[PRIVATE])):
            with self.subTest(change=list(change)):
                status, output, error = self.run_cli(dict(observation(), **change))
                self.assertEqual(status, 2)
                self.assertEqual(output, "")
                self.assertTrue(error)

    def test_absence_remains_absence(self):
        src = dict(observation(), traces=[], ci=[], tools=[])
        doc = adapter.collect(src, {})
        self.assertEqual([doc[k] for k in ("tools", "ci", "traces")], [[], [], []])
        self.assertTrue({"NO_TOOL_EVIDENCE", "NO_CI", "NO_CAUSAL_TRACE"} <= set(doc["gaps"]))

    def test_no_inference_from_claimed_sha_or_repeated_row(self):
        src = observation()
        row = src["tools"][0]
        row.update(runtime_source_sha=HEAD, same_environment=1)
        result = adapter.collect(src, {})["tools"][0]
        self.assertIsNone(result["runtime_source_sha"])
        self.assertIsNot(result["same_environment"], True)
        row["runtime_source_sha"] = BASE
        self.assertEqual(adapter.collect(src, {})["tools"][0]["runtime_source_sha"], BASE)
        src["tools"].append(dict(row))
        self.assertEqual(len(adapter.collect(src, {})["tools"]), 2)

    def test_bad_chain_cannot_be_repaired_by_projection(self):
        value = observation()
        rows = value["traces"][0]["records"]
        rows[1]["causation_id"] = "other"
        rows[2]["ticket_id"] = PRIVATE
        rows[3]["store_id"] = "distinct"
        rows[4]["correlation_id"] = "different"
        rows[4]["outcome"] = "unexpected"
        rows.append(dict(rows[3]))
        rc, output, _ = self.run_cli(value)
        self.assertEqual(rc, 0)
        records = json.loads(output)["traces"][0]["records"]
        self.assertEqual(len(records), 6)
        self.assertNotEqual(records[0]["event_id"], records[1]["causation_id"])
        self.assertNotEqual(records[2]["store_id"], records[3]["store_id"])
        self.assertNotEqual(records[3]["correlation_id"], records[4]["correlation_id"])
        self.assertIsNone(records[4]["outcome"])

    def test_unrelated_or_duplicated_ci_is_not_success_on_the_pair(self):
        value = observation()
        pair = value["ci"][0]
        pair["observed"][0]["base"] = MERGE
        pair["observed"] *= 2
        pair["expected_contexts"].append(PRIVATE)
        pair["queue_seconds"] = True
        pair["test_seconds"] = -2
        status, output, _ = self.run_cli(value)
        self.assertEqual(status, 0)
        ci = json.loads(output)["ci"][0]
        self.assertEqual(ci["base"], BASE)
        self.assertEqual(len(ci["observed"]), 2)
        self.assertEqual(ci["observed"][0]["base"], MERGE)
        self.assertEqual(len(ci["expected_contexts"]), 2)
        self.assertIsNone(ci["queue_seconds"])
        self.assertIsNone(ci["test_seconds"])

    def test_untrusted_fields_never_reach_output(self):
        src = observation()
        src["tools"][0].update(cli_version=PRIVATE, distribution_version=PRIVATE, runtime_source_sha=PRIVATE)
        src["traces"][0]["records"][2].update(
            store_id=PRIVATE, contract_id=PRIVATE, event_id=PRIVATE, repo=PRIVATE,
            head=PRIVATE, artifact_sha=PRIVATE, stage=PRIVATE)
        src["ci"][0]["observed"][0].update(conclusion=PRIVATE, context=PRIVATE)
        self.assertEqual(self.run_cli(src)[0], 0)

    def test_strict_input_boundaries(self):
        self.export.write_text('{"schema":"x","schema":"y"}')
        link = self.root / "link"
        link.symlink_to(self.export)
        for candidate in (link, self.export, self.root):
            with self.assertRaises((ValueError, OSError)):
                adapter.read_input(candidate)
        for raw in (b" " * 2_000_001, b'{"a":NaN}', b'{"a":1e999}', b"\xff"):
            self.export.write_bytes(raw)
            with self.assertRaises(ValueError):
                adapter.read_input(self.export)
        if hasattr(os, "mkfifo"):
            fifo = self.root / "pipe"
            os.mkfifo(fifo)
            with self.assertRaises((ValueError, OSError)):
                adapter.read_input(fifo)

    def test_only_exact_package_tree_supplies_runtime_provenance(self):
        payload = b"__version__ = '1.2.3'\n"
        oid = hashlib.sha1(b"blob %d\0" % len(payload) + payload, usedforsecurity=False).hexdigest()
        tree = b"100644 blob " + oid.encode() + b"\tplanfile/__init__.py\0"
        package = self.root / "installed"
        package.mkdir()
        init = package / "__init__.py"
        init.write_bytes(payload)
        runtime = {REPO: (self.root, package)}
        with patch.object(adapter, "source_tree", return_value=tree):
            row = adapter.collect(observation(), runtime)["tools"][0]
            self.assertEqual(row["runtime_source_sha"], HEAD)
            self.assertIs(row["same_environment"], True)
            extra = package / "other.py"
            extra.write_text("pass\n")
            self.assertIsNone(adapter.collect(observation(), runtime)["tools"][0]["runtime_source_sha"])
            extra.unlink()
            init.write_bytes(b"edited")
            self.assertIsNone(adapter.collect(observation(), runtime)["tools"][0]["runtime_source_sha"])
            init.unlink()
            self.assertIsNone(adapter.collect(observation(), runtime)["tools"][0]["runtime_source_sha"])
            extra.write_bytes(payload)
            init.symlink_to(extra)
            self.assertIsNone(adapter.collect(observation(), runtime)["tools"][0]["runtime_source_sha"])

    def test_duplicated_tools_never_trigger_repeated_repository_lookups(self):
        src = observation()
        src["tools"] *= 500
        with patch.object(adapter, "source_tree", side_effect=AssertionError("ambiguous lookup")):
            result = adapter.collect(src, {REPO: (self.root, self.root)})
        self.assertIn("AMBIGUOUS_TOOL", result["gaps"])
        self.assertEqual(len(result["tools"]), 500)
        self.assertTrue(all(r["runtime_source_sha"] is None for r in result["tools"]))

    def test_repeated_event_and_causal_loops_cannot_produce_a_valid_trace(self):
        for fault in ("duplicate", "cycle"):
            src = observation()
            records = src["traces"][0]["records"]
            if fault == "duplicate":
                records[1]["event_id"] = records[0]["event_id"]
                records[2]["causation_id"] = records[0]["event_id"]
            else:
                records[0]["causation_id"] = records[4]["event_id"]
            result = adapter.collect(src, {})
            self.assertIn("AMBIGUOUS_TRACE", result["gaps"])
            self.assertIsNone(result["traces"][0]["correlation_id"])
            self.assertEqual(len(result["traces"][0]["records"]), 5)

    def test_known_contexts_remain_verifiable_and_other_labels_stay_private(self):
        src = observation()
        pair = src["ci"][0]
        names = ["test (3.10)", "test (3.13)", "windows-governance", "ci-loop",
                 "notify", "freshness", "test", "onedev/local-verify", PRIVATE]
        pair["expected_contexts"] = names
        pair["observed"] = [dict(pair["observed"][0], context=name) for name in names]
        status, out, _ = self.run_cli(src)
        self.assertEqual(status, 0)
        ci = json.loads(out)["ci"][0]
        self.assertEqual(ci["expected_contexts"][:-1], names[:-1])
        self.assertEqual(ci["expected_contexts"], [r["context"] for r in ci["observed"]])
        self.assertNotEqual(ci["expected_contexts"][-1], PRIVATE)

    def test_git_is_read_only_and_refuses_unrelated_or_ambiguous_origins(self):
        (self.root / ".git").mkdir()
        url = b"https://github.com/semcod/planfile.git\n"
        for urls in (b"https://example.org/semcod/planfile.git\n", url * 2):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, urls)) as git:
                self.assertFalse(adapter.matches_package(REPO, HEAD, self.root, self.root))
                self.assertEqual(git.call_count, 1)
        answers = [subprocess.CompletedProcess([], 0, out) for out in (url, b"commit\n", b"tree")]
        with patch.object(subprocess, "run", side_effect=answers) as git:
            self.assertEqual(adapter.source_tree(REPO, self.root, HEAD), b"tree")
        self.assertEqual([c.args[0][1] for c in git.call_args_list], ["config", "cat-file", "ls-tree"])
        for call in git.call_args_list:
            self.assertEqual(call.kwargs["cwd"], self.root)
            env = call.kwargs["env"]
            self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(env["GIT_OPTIONAL_LOCKS"], "0")
            self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(env["GIT_NO_REPLACE_OBJECTS"], "1")
            self.assertNotIn("GIT_DIR", env)

    def test_untracked_source_hidden_under_a_cache_directory_is_not_a_match(self):
        installed = self.root / "installed"
        cache = installed / "__pycache__"
        cache.mkdir(parents=True)
        (installed / "data").write_bytes(b"")
        (cache / "data.cpython-313.pyc").write_bytes(b"compiled")
        oid = hashlib.sha1(b"blob 0\0", usedforsecurity=False).hexdigest().encode()
        with patch.object(adapter, "source_tree", return_value=b"100644 blob " + oid + b"\tplanfile/data\0"):
            self.assertTrue(adapter.matches_package(REPO, HEAD, self.root, installed))
            (cache / "extra.py").write_text("pass\n")
            self.assertFalse(adapter.matches_package(REPO, HEAD, self.root, installed))

    def test_missing_source_and_ambiguous_binding_are_conservative(self):
        args = ("--runtime", REPO, self.root, self.root)
        with patch.object(adapter, "source_tree", side_effect=subprocess.TimeoutExpired("git", 1)):
            status, out, _ = self.run_cli(observation(), *args)
            self.assertEqual(status, 0)
            self.assertIsNone(json.loads(out)["tools"][0]["runtime_source_sha"])
        self.assertEqual(self.run_cli(observation(), *args, *args)[0], 2)


if __name__ == "__main__":
    unittest.main()
