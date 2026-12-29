"""Two offline acceptance checks on the stage 3 fictional data."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from cotutorial.evidence import _comparison_value, _load_json, compare_run_evidence, main
from cotutorial.run_receipt import receipt_digest

DATA = Path(__file__).parent / "fixtures" / "evidence"


def inputs():
    expected = json.loads((DATA / "expected.json").read_text(encoding="utf-8"))
    receipt = json.loads((DATA / "receipt.json").read_text(encoding="utf-8"))
    events = [json.loads(row) for row in (DATA / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    return expected, events, receipt


def _has_uribus_records() -> bool:
    if importlib.util.find_spec("uribus") is None:
        return False
    try:
        return importlib.util.find_spec("uribus.records") is not None
    except ModuleNotFoundError:
        return False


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

    def test_exact_decimal_precision_and_underflow_pairs(self):
        cases = (
            ("1", "1.0", "MATCH"),
            ("1.0", "1", "MATCH"),
            ("1.0", "1e0", "MATCH"),
            ("1e0", "1.0", "MATCH"),
            ("0", "-0.0", "MATCH"),
            ("-0.0", "0", "MATCH"),
            ("9007199254740993", "9007199254740993.0", "MATCH"),
            ("9007199254740993.0", "9007199254740993", "MATCH"),
            ("1e-400", "10e-401", "MATCH"),
            ("10e-401", "1e-400", "MATCH"),
            ("1", "1.0000000000000001", "MISMATCH"),
            ("1.0000000000000001", "1", "MISMATCH"),
            ("19.99", "19.990000000000001", "MISMATCH"),
            ("19.990000000000001", "19.99", "MISMATCH"),
            ("9007199254740992", "9007199254740993.0", "MISMATCH"),
            ("9007199254740993.0", "9007199254740992", "MISMATCH"),
            ("9007199254740992", "9007199254740993", "MISMATCH"),
            ("9007199254740993", "9007199254740992", "MISMATCH"),
            ("0", "1e-400", "MISMATCH"),
            ("1e-400", "0", "MISMATCH"),
            ("-1e-410", "0", "MISMATCH"),
            ("0", "-1e-410", "MISMATCH"),
            ("1e-400", "2e-400", "MISMATCH"),
            ("2e-400", "1e-400", "MISMATCH"),
            ("0.5", "5e-1", "MATCH"),
            ("5e-1", "0.5", "MATCH"),
            ("0", "1e-60", "MISMATCH"),
            ("1e-60", "0", "MISMATCH"),
            ("11", "12", "MISMATCH"),
            ("12", "11", "MISMATCH"),
        )
        for left, right, verdict in cases:
            with self.subTest(left=left, right=right):
                expected, events, receipt = inputs()
                expected["steps"][0]["result"] = {"value": _load_json(left)}
                events[1]["metadata"]["result"] = {"value": _load_json(right)}
                report = compare_run_evidence(expected, events, receipt)
                self.assertEqual(report["verdict"], verdict)
                self.assertIs(report["acceptanceGranted"], False)
        for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
            with self.subTest(bad=str(bad)), self.assertRaisesRegex(ValueError, "non-finite"):
                _comparison_value(bad)

    def test_has_uribus_records_returns_false_when_parent_package_missing(self):
        with mock.patch("importlib.util.find_spec", return_value=None) as find_spec:
            self.assertFalse(_has_uribus_records())
            find_spec.assert_called_once_with("uribus")

        with mock.patch("importlib.util.find_spec", side_effect=[object(), object()]) as find_spec:
            self.assertTrue(_has_uribus_records())
            self.assertEqual(find_spec.call_args_list, [mock.call("uribus"), mock.call("uribus.records")])

        with mock.patch(
            "importlib.util.find_spec",
            side_effect=[object(), ModuleNotFoundError("No module named 'urtlog'")],
        ):
            self.assertFalse(_has_uribus_records())

    def test_cli_compare_preserves_decimal_on_json_and_uribus_readers(self):
        readers = ["json"]
        if _has_uribus_records():
            readers.append("uribus")
        cli_cases = (
            ("9007199254740993", "9007199254740993.0", 0, "MATCH"),
            ("9007199254740992", "9007199254740993.0", 1, "MISMATCH"),
            ("0", "1e-400", 1, "MISMATCH"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for reader in readers:
                for left, right, code, verdict in cli_cases:
                    with self.subTest(reader=reader, left=left, right=right):
                        expected, events, receipt = inputs()
                        expected["steps"][0]["result"] = {"value": _load_json(left)}
                        events[1]["metadata"]["result"] = {"value": _load_json(right)}
                        exp_path = root / "expected.json"
                        ev_path = root / "events.jsonl"
                        rec_path = root / "receipt.json"
                        exp_text = json.dumps(expected, default=lambda v: "__NUM__").replace('"__NUM__"', left)
                        exp_path.write_text(exp_text, encoding="utf-8")
                        lines = []
                        for idx, row in enumerate(events):
                            if idx == 1:
                                lines.append(json.dumps(row, default=lambda v: "__NUM__").replace('"__NUM__"', right))
                            else:
                                lines.append(json.dumps(row))
                        ev_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                        rec_path.write_text(json.dumps(receipt), encoding="utf-8")
                        buf = io.StringIO()
                        with contextlib.redirect_stdout(buf):
                            rc = main(["compare", str(exp_path), str(ev_path), "--receipt", str(rec_path), "--reader", reader])
                        report = json.loads(buf.getvalue())
                        self.assertEqual(rc, code)
                        self.assertEqual(report["verdict"], verdict)
                        self.assertIs(report["acceptanceGranted"], False)
