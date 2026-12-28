"""Two offline acceptance checks on the stage 3 fictional data."""
import json
import unittest
from pathlib import Path

from cotutorial.evidence import compare_run_evidence
from cotutorial.run_receipt import receipt_digest

DATA = Path(__file__).parent / "fixtures" / "evidence"


def inputs():
    expected = json.loads((DATA / "expected.json").read_text(encoding="utf-8"))
    receipt = json.loads((DATA / "receipt.json").read_text(encoding="utf-8"))
    events = [json.loads(row) for row in (DATA / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    return expected, events, receipt


class Acceptance(unittest.TestCase):
    def test_matching_unfinished_or_failed_run_grants_nothing(self):
        for status, wire in (("pending", "started"), ("failed", "failed")):
            with self.subTest(status=status):
                expected, events, receipt = inputs()
                expected["overallStatus"] = receipt["overallStatus"] = status
                del expected["steps"][0]["result"]
                expected["steps"][0]["outcome"] = receipt["steps"][0]["outcome"] = status
                receipt["digest"] = receipt_digest(receipt)
                record = {k: events[-1][k] for k in ("schema", "event_id", "run_id", "kind")}
                record.update(status=wire, metadata={"step_id": "check", "step_status": status})
                report = compare_run_evidence(expected, [record], receipt)
                self.assertEqual(report["verdict"], "MATCH")
                self.assertEqual(report["observedOverall"], status)
                self.assertEqual(report["steps"][0]["observed"], status)
                self.assertIs(report["acceptanceGranted"], False)

    def test_numeric_equivalence_and_distinct_boolean(self):
        cases = ("1", "1.0", "1e0", "true")
        for left in cases:
            for right in cases:
                with self.subTest(left=left, right=right):
                    expected, events, receipt = inputs()
                    expected["steps"][0]["result"] = {"items": [json.loads(left)]}
                    events[1]["metadata"]["result"] = {"items": [json.loads(right)]}
                    report = compare_run_evidence(expected, events, receipt)
                    same_type = (left == "true") == (right == "true")
                    self.assertEqual(report["verdict"], "MATCH" if same_type else "MISMATCH")
                    self.assertIs(report["acceptanceGranted"], False)
