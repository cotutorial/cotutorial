"""Synthetic unit tests for cotutorial.atlas_reconcile (no private data or network)."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import tempfile
import unittest

import yaml

from cotutorial.atlas_reconcile import (
    UTC,
    extract_scope_markers,
    is_valid_ticket_id,
    iter_tickets,
    reconcile,
    scan_local,
    sha256_hex,
)

NOW = dt.datetime(2027, 1, 1, 16, 0, tzinfo=UTC)
TS = NOW.isoformat()
HEX = "a" * 64


def _write_receipt(sync_dir: pathlib.Path, ticket_id: str, recorded_at: str, outcome: str = "succeeded") -> str:
    line = json.dumps(
        {
            "attempt": 1,
            "idempotency_key": f"github:org/repo:{ticket_id}:{HEX}",
            "integration": "github",
            "operation": "create",
            "outcome": outcome,
            "recorded_at": recorded_at,
            "ticket_id": ticket_id,
        }
    )
    (sync_dir / "github.receipts.jsonl").write_text(line + "\n", encoding="utf-8")
    return sha256_hex(line.encode("utf-8"))


class TestAtlasReconcile(unittest.TestCase):
    def test_iter_tickets_supports_sprint_dict_and_list_layouts(self) -> None:
        sprint_dict = {"sprint": {"id": "s1", "tickets": {"PLF-1": {"id": "PLF-1"}, "PLF-2": {"id": "PLF-2"}}}}
        top_list = {"tickets": [{"id": "PLF-3"}]}
        self.assertEqual([t["id"] for t in iter_tickets(sprint_dict)], ["PLF-1", "PLF-2"])
        self.assertEqual([t["id"] for t in iter_tickets(top_list)], ["PLF-3"])
        self.assertEqual([t["id"] for t in iter_tickets([{"id": "PLF-4"}])], ["PLF-4"])

    def test_extract_scope_markers_explicit_and_label(self) -> None:
        explicit_ticket = {"description": "Header\nCanonical Scope ID: org/repo/a\n"}
        markers, conflict = extract_scope_markers(explicit_ticket)
        self.assertEqual(markers, {"org/repo/a": "explicit"})
        self.assertFalse(conflict)

        label_ticket = {"labels": ["managed", "dedupe:scope:org/repo/b"]}
        markers, conflict = extract_scope_markers(label_ticket)
        self.assertEqual(markers, {"org/repo/b": "label:dedupe:scope"})
        self.assertFalse(conflict)

        conflicting = {"scope_id": "org/repo/a", "labels": ["dedupe:scope:org/repo/b"]}
        markers, conflict = extract_scope_markers(conflicting)
        self.assertTrue(conflict)
        self.assertEqual(set(markers), {"org/repo/a", "org/repo/b"})

    def test_scan_local_reads_sprint_dict_sync_state_receipts_and_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            pf = root / "org" / "repo" / ".planfile"
            (pf / "sprints").mkdir(parents=True)
            (pf / "sync").mkdir(parents=True)
            (pf / "sync" / "github.state.yaml").write_text(
                yaml.safe_dump({"ticket_map": {"PLF-1": "12", "LEGACY-7": 19}}),
                encoding="utf-8",
            )
            rc_sha = _write_receipt(pf / "sync", "PLF-1", TS)
            sprint_doc = {
                "sprint": {
                    "id": "current",
                    "tickets": {
                        "PLF-1": {
                            "id": "PLF-1",
                            "status": "open",
                            "description": "Canonical Scope ID: org/repo/a\n",
                            "sync": {},
                        },
                        "LEGACY-7": {
                            "id": "LEGACY-7",
                            "status": "open",
                            "labels": ["dedupe:scope:org/repo/b"],
                            "sync": {},
                        },
                    },
                }
            }
            (pf / "sprints" / "current.yaml").write_text(yaml.safe_dump(sprint_doc), encoding="utf-8")

            expected = [
                {"id": "org/repo/a", "repo": "org/repo", "kind": "planfile", "disposition": "CANONICAL_LINKED"},
                {"id": "org/repo/b", "repo": "org/repo", "kind": "planfile", "disposition": "CANONICAL_LINKED"},
            ]
            local_rows, meta = scan_local(root, expected, {}, now=NOW)
            self.assertEqual(meta["status"], "OBSERVATION_ONLY")
            self.assertEqual(meta["errors"], [])
            by_id = {r["scope_id"]: r for r in local_rows}
            self.assertEqual(by_id["org/repo/a"]["github_issue"], 12)
            self.assertEqual(by_id["org/repo/a"]["sync_receipt_sha256"], rc_sha)
            self.assertEqual(by_id["org/repo/a"]["sync_observed_at"], TS)
            self.assertEqual(by_id["org/repo/a"]["marker_source"], "explicit")
            self.assertEqual(by_id["org/repo/b"]["github_issue"], 19)
            self.assertIsNone(by_id["org/repo/b"]["sync_receipt_sha256"])
            self.assertEqual(by_id["org/repo/b"]["marker_source"], "label:dedupe:scope")

    def test_scan_local_handles_large_yaml_without_scope_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            sprints = root / "org" / "repo" / ".planfile" / "sprints"
            sprints.mkdir(parents=True)
            big = sprints / "history.yaml"
            # > 8 MB archive with zero Scope markers must not raise a parse error under default 32 MB bound.
            big.write_bytes(b"sprint:\n  id: archive\n  tickets: {}\n" + b"# padding\n" * 900_000)
            self.assertGreater(big.stat().st_size, 8_000_000)
            expected = [{"id": "org/repo/a", "repo": "org/repo", "kind": "planfile", "disposition": "CANONICAL_LINKED"}]
            rows, meta = scan_local(root, expected, {}, now=NOW)
            self.assertEqual(rows, [])
            self.assertEqual(meta["errors"], [])
            self.assertEqual(meta["oversized_files"], [])
            self.assertEqual(meta["skipped_no_marker"], 1)

            # Files above the configured hard bound are still flagged explicitly.
            _, meta_small = scan_local(root, expected, {}, max_yaml_bytes=1_000_000, now=NOW)
            self.assertEqual(meta_small["oversized_files"], ["org/repo/.planfile/sprints/history.yaml"])

    def test_scan_local_refuses_symlink_in_sprints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            sprints = root / "org" / "repo" / ".planfile" / "sprints"
            sprints.mkdir(parents=True)
            outside = root / "outside.yaml"
            outside.write_text("tickets: []\n", encoding="utf-8")
            (sprints / "link.yaml").symlink_to(outside)
            expected = [{"id": "org/repo/a", "repo": "org/repo", "kind": "planfile", "disposition": "CANONICAL_LINKED"}]
            rows, meta = scan_local(root, expected, {}, now=NOW)
            self.assertEqual(rows, [])
            self.assertEqual(meta["errors"], ["org/repo/.planfile/sprints/link.yaml"])

    def test_reconcile_legacy_ids_and_hold_gates(self) -> None:
        self.assertEqual(is_valid_ticket_id("PLF-12"), (True, False))
        self.assertEqual(is_valid_ticket_id("LEGACY-7"), (True, True))
        self.assertEqual(is_valid_ticket_id("LEGACY-7", allowed_legacy_prefixes=frozenset({"STARTER"})), (False, False))
        self.assertEqual(is_valid_ticket_id("bad-id"), (False, False))

        expected = [{"id": "org/repo/a", "repo": "org/repo", "kind": "planfile", "disposition": "CANONICAL_LINKED"}]
        local = {
            "scope_id": "org/repo/a",
            "repo": "org/repo",
            "plf_id": "LEGACY-7",
            "status": "open",
            "github_issue": 19,
            "source_sha256": HEX,
            "observed_at": TS,
            "sync_receipt_sha256": HEX,
            "sync_observed_at": TS,
            "operation": "created",
            "marker_source": "label:dedupe:scope",
        }
        remote = {
            "scope_id": "org/repo/a",
            "repo": "org/repo",
            "plf_id": "LEGACY-7",
            "issue": 19,
            "url": "https://github.com/org/repo/issues/19",
            "state": "open",
            "source_sha256": HEX,
            "observed_at": TS,
        }
        rows, unexpected = reconcile(expected, {}, [local], [remote], NOW)
        self.assertEqual(unexpected, [])
        self.assertEqual(rows[0]["result"], "BOUND_DECLARED_EVIDENCE")
        self.assertTrue(rows[0]["legacy_ticket_id"])
        self.assertEqual(rows[0]["marker_source"], "label:dedupe:scope")

        # Missing receipt must remain HOLD (never synthesized).
        no_rc, _ = reconcile(expected, {}, [{**local, "sync_receipt_sha256": None}], [remote], NOW)
        self.assertEqual(no_rc[0]["result"], "HOLD")
        self.assertEqual(no_rc[0]["reason"], "SYNC_RECEIPT_MISSING_OR_STALE")

        # Stale receipt must remain HOLD.
        stale_ts = (NOW - dt.timedelta(hours=2)).isoformat()
        stale_rc, _ = reconcile(expected, {}, [{**local, "sync_observed_at": stale_ts}], [remote], NOW)
        self.assertEqual(stale_rc[0]["result"], "HOLD")
        self.assertEqual(stale_rc[0]["reason"], "SYNC_RECEIPT_MISSING_OR_STALE")

        # No remote export keeps row on HOLD.
        no_rem, _ = reconcile(expected, {}, [local], [], NOW)
        self.assertEqual(no_rem[0]["result"], "HOLD")
        self.assertEqual(no_rem[0]["reason"], "REMOTE_NOT_OBSERVED")

        # Status conflict remains HOLD.
        conflict_rem, _ = reconcile(expected, {}, [local], [{**remote, "state": "closed"}], NOW)
        self.assertEqual(conflict_rem[0]["result"], "HOLD")
        self.assertEqual(conflict_rem[0]["reason"], "STATUS_CONFLICT")


if __name__ == "__main__":
    unittest.main()
