"""Offline regression tests with explicit files and fixed clocks."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cotutorial import evidence, repo_registry as rr, run_receipt

DATA = Path(__file__).parent / "fixtures" / "evidence"
START = "2026-01-01T10:00:00Z"
LATER = "2026-01-01T11:00:00Z"
CHECK = "2026-01-01T11:00:30Z"


def read(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def cli(*args):
    stream = io.StringIO()
    with redirect_stdout(stream):
        code = evidence.main(list(map(str, args)))
    return code, json.loads(stream.getvalue())


class Freshness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "fiction"
        (self.root / ".git").mkdir(parents=True)
        self.doc = self.scan(START)

    def scan(self, now):
        with patch.object(rr, "_git_revision", return_value=None):
            return rr.build_repo_registry([self.root], now=now, ttl_seconds=60)

    def test_two_publications_do_not_renew_scan_time_or_lifetime(self):
        original = deepcopy(self.doc)
        renewed = rr.refresh_repo_registry(self.doc, now=LATER, ttl_seconds=300)
        again = rr.refresh_repo_registry(renewed, now=CHECK)
        self.assertEqual(self.doc, original)
        self.assertEqual(again["repositories"], original["repositories"])
        self.assertEqual(again["generatedAt"], original["generatedAt"])
        self.assertNotEqual(renewed["apiFitCatalog"]["catalogDigest"], again["apiFitCatalog"]["catalogDigest"])
        result = rr.registry_freshness(again, now=CHECK)
        self.assertEqual((result["freshness"], result["publication"]), ("STALE", "VALID"))
        self.assertEqual(result["observations"][0]["ageSeconds"], 3630)
        self.assertEqual(result["observations"][0]["observationTtlSeconds"], 60)
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_scan_renews_observation_even_with_same_revision(self):
        new = self.scan(LATER)
        self.assertEqual(new["apiFitCatalog"]["revision"], self.doc["apiFitCatalog"]["revision"])
        result = rr.registry_freshness(new, now=CHECK)
        self.assertEqual(result["freshness"], "FRESH")
        self.assertEqual(result["observations"][0]["ageSeconds"], 30)

    def test_expired_publication_with_fresh_observation(self):
        doc = rr.refresh_repo_registry(self.doc, now=START, ttl_seconds=0)
        result = rr.registry_freshness(doc, now=START)
        self.assertEqual((result["freshness"], result["publication"]), ("FRESH", "EXPIRED"))

    def test_boundary_and_utc_offsets(self):
        for at, pair in [("2026-01-01T11:00:59+01:00", ("FRESH", "VALID")),
                         ("2026-01-01T10:01:00Z", ("STALE", "EXPIRED")),
                         ("2026-01-01T09:59:59Z", ("UNKNOWN", "UNKNOWN"))]:
            result = rr.registry_freshness(self.doc, now=at)
            self.assertEqual((result["freshness"], result["publication"]), pair)

    def test_legacy_observation_stays_unknown_after_renewal(self):
        entry = self.doc["repositories"][0]
        del entry["observedAt"], entry["observationTtlSeconds"]
        doc = rr.refresh_repo_registry(self.doc, now=LATER)
        self.assertEqual(rr.registry_freshness(doc, now=CHECK)["freshness"], "UNKNOWN")
        self.assertNotIn("observedAt", doc["repositories"][0])

    def test_missing_invalid_or_future_evidence(self):
        for fields in ({"observedAt": LATER}, {"observedAt": START[:-1]}, {"observedAt": 3},
                       {"observationTtlSeconds": True}, {"observationTtlSeconds": 301}):
            doc = deepcopy(self.doc)
            doc["repositories"][0].update(fields)
            self.assertEqual(rr.registry_freshness(doc, now=START)["freshness"], "UNKNOWN")
        self.doc["apiFitCatalog"]["expiresAt"] = "invalid"
        self.assertEqual(rr.registry_freshness(self.doc, now=START)["publication"], "UNKNOWN")

    def test_partial_or_empty_sample_is_not_fresh(self):
        self.doc["repositories"].append({})
        self.assertEqual(rr.registry_freshness(self.doc, now=START)["freshness"], "UNKNOWN")
        self.assertEqual(rr.registry_freshness(self.doc, now=LATER)["freshness"], "STALE")
        self.doc["repositories"].clear()
        self.assertEqual(rr.registry_freshness(self.doc, now=LATER)["freshness"], "UNKNOWN")

    def test_cli_inspects_original_file_without_refreshing(self):
        target = DATA / "republished.json"
        original = target.read_bytes()
        with patch.object(rr, "refresh_repo_registry", side_effect=AssertionError):
            code, result = cli("freshness", target, "--at", CHECK)
        self.assertEqual(code, 1)
        self.assertEqual(result["publishedAt"], "2026-01-01T11:00:00+00:00")
        self.assertEqual(result["freshness"], "STALE")
        self.assertEqual(original, target.read_bytes())


class RunEvidence(unittest.TestCase):
    def setUp(self):
        self.expected = read("expected.json")
        self.rows = [json.loads(s) for s in (DATA / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.receipt = read("receipt.json")

    def compare(self, verdict):
        report = evidence.compare_run_evidence(self.expected, iter(self.rows), self.receipt)
        self.assertEqual(report["verdict"], verdict, report)
        self.assertNotIn("SYNTHETIC_CANARY", json.dumps(report))
        return report

    def reseal(self):
        self.receipt["digest"] = run_receipt.receipt_digest(self.receipt)

    def test_mixed_and_single_envelopes(self):
        self.assertEqual(self.compare("MATCH")["steps"], [
            dict(index=0, expected="passed", observed="passed", receipt="passed", resultComparison="MATCH")
        ])
        for schema in ("uritime.uribus.record/v1", "uritime.urtlog.record/v2"):
            for row in self.rows:
                row["schema"] = schema
            self.compare("MATCH")

    def test_native_receipt_round_trip_without_session(self):
        step = SimpleNamespace(id="check", actor="machine", kind="read", probe=None)
        run = SimpleNamespace(run_id="lab-1", plan_hash="a"*64, overall_status="completed",
                              step_results={"check": {"status": "passed"}})
        with patch.object(run_receipt, "_personauth_session", return_value=None):
            self.receipt = run_receipt.build_run_receipt(SimpleNamespace(id="note-demo", steps=[step]),
                                                         run, actor="fixture")
        self.compare("MATCH")
        with patch.object(run_receipt, "_personauth_session", side_effect=AssertionError):
            self.assertTrue(run_receipt.verify_run_receipt(DATA / "receipt.json")["ok"])

    def test_absent_receipt(self):
        self.receipt = None
        self.assertIn("missing_receipt", self.compare("UNKNOWN")["reasons"])

    def test_incomplete_receipt(self):
        del self.receipt["steps"][0]["kind"]
        self.reseal()
        self.assertIn("invalid_receipt_steps", self.compare("UNKNOWN")["reasons"])

    def test_digest_mismatch_and_wrong_binding(self):
        self.receipt["planSha256"] = "b" * 64
        self.assertEqual(self.compare("MISMATCH")["receiptDigest"], "MISMATCH")
        self.reseal()
        self.assertIn("wrong_planSha256", self.compare("MISMATCH")["reasons"])

    def test_receipt_outcomes_checked_independently(self):
        self.receipt["overallStatus"] = "failed"
        self.receipt["steps"][0]["outcome"] = "failed"
        self.reseal()
        self.assertEqual(self.compare("MISMATCH")["reasons"], ["overall_status", "receipt_outcome"])

    def test_event_outcome_and_conflicting_wire_status(self):
        self.rows[2]["metadata"]["step_status"] = "failed"
        self.assertIn("contradictory_status", self.compare("MISMATCH")["reasons"])
        self.rows[2]["status"] = "failed"
        self.assertEqual(self.compare("MISMATCH")["reasons"], ["step_outcome"])

    def test_result_values_and_types_are_compared(self):
        for result in ({"label": "blue"}, {"label": "blue", "count": True}, {"label": "SYNTHETIC_CANARY"}):
            self.rows[1]["metadata"]["result"] = result
            self.assertEqual(self.compare("MISMATCH")["steps"][0]["resultComparison"], "MISMATCH")

    def test_missing_result_or_step(self):
        del self.rows[1]["metadata"]["result"]
        self.assertEqual(self.compare("UNKNOWN")["steps"][0]["resultComparison"], "UNKNOWN")
        self.rows = []
        self.assertIn("missing_step_outcome", self.compare("UNKNOWN")["reasons"])

    def test_foreign_run_cannot_supply_a_missing_step(self):
        self.rows[2]["run_id"] = "lab-2"
        self.assertEqual(self.compare("UNKNOWN")["eventCount"], 2)

    def test_duplicate_identity_and_second_final_result(self):
        self.rows.append(deepcopy(self.rows[-1]))
        self.assertIn("event_id", self.compare("DUPLICATE")["reasons"])
        self.rows[-1]["event_id"] = "demo-4"
        self.assertIn("multiple_step_outcomes", self.compare("DUPLICATE")["reasons"])
        self.rows[-1] = dict(self.rows[1], event_id="demo-5")
        self.assertEqual(self.compare("DUPLICATE")["steps"][0]["resultComparison"], "DUPLICATE")

    def test_pending_does_not_replace_final_outcome(self):
        interim = dict(self.rows[2], event_id="demo-0", status="started",
                       metadata={"step_id": "check", "step_status": "pending"})
        self.rows.insert(0, interim)
        self.compare("MATCH")
        self.rows.pop()
        self.compare("UNKNOWN")

    def test_diagnostics_preserved_together(self):
        self.rows[0]["level"] = "warning"
        self.assertEqual(self.compare("WARNING")["warningCount"], 1)
        self.rows[1]["metadata"]["severity"] = "ERROR"
        self.receipt = None
        report = self.compare("ERROR")
        self.assertEqual(report["flags"], ["ERROR", "UNKNOWN", "WARNING"])
        self.assertEqual(report["errorCount"], 1)

    def test_invalid_event_still_reports_error(self):
        self.rows[0].update(log_type="error", metadata=None, event_id=None)
        self.assertEqual(self.compare("ERROR")["flags"], ["ERROR", "UNKNOWN"])

    def test_multiple_steps_correlated_by_id(self):
        step = dict(id="other", outcome="completed")
        self.expected["steps"].append(step)
        self.receipt["steps"].insert(0, dict(step, actor="machine", kind="read"))
        self.reseal()
        self.rows.insert(0, dict(self.rows[2], event_id="other",
                                 metadata={"step_id": "other", "step_status": "completed"}))
        report = self.compare("MATCH")
        self.assertEqual([s["observed"] for s in report["steps"]], ["passed", "completed"])
        self.assertEqual(report["steps"][1]["resultComparison"], "NOT_REQUESTED")

    def test_signed_receipt_does_not_trigger_identity_lookup(self):
        self.receipt["signature"] = {"value": "SYNTHETIC_CANARY"}
        with patch.object(run_receipt, "_personauth_session", side_effect=AssertionError):
            self.assertEqual(self.compare("MATCH")["signature"], "NOT_CHECKED")

    def test_unknown_schema_missing_metadata_or_unexpected_step(self):
        self.rows[2]["schema"] = "unknown"
        self.compare("UNKNOWN")
        self.rows[2]["schema"] = self.rows[0]["schema"]
        self.rows[2]["metadata"] = None
        self.compare("UNKNOWN")
        self.rows[2]["metadata"] = {"step_id": "other", "step_status": "passed"}
        self.compare("MISMATCH")

    def test_invalid_expected_data_cannot_pass_vacuously(self):
        step = self.expected["steps"][0]
        for rows in ([], [step, step], [{"id": "x", "outcome": "unknown"}]):
            with self.assertRaises(ValueError):
                evidence.compare_run_evidence(dict(self.expected, steps=rows), self.rows, self.receipt)

    def test_cli_exit_codes_and_redacted_errors(self):
        args = ["compare", DATA / "expected.json", DATA / "events.jsonl"]
        self.assertEqual(cli(*args, "--receipt", DATA / "receipt.json")[0], 0)
        self.assertEqual(cli(*args)[0], 1)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "SYNTHETIC_CANARY"
            target.write_text("{SYNTHETIC_CANARY", encoding="utf-8")
            code, report = cli(*args[:2], target)
            self.assertEqual(code, 2)
            self.assertNotIn("SYNTHETIC_CANARY", json.dumps(report))
