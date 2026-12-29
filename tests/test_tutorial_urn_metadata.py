"""Tests for TutorialStep URI, 3-URN refs, and metadata-only runtimeRef preservation."""

from __future__ import annotations

import copy
import unittest

from cotutorial.models import Tutorial

_VALID_META = {
    "uri": "proc://cotutorial/tutorial/plan/v1",
    "inputs_urn": "urn:cotutorial:schema:in:1.0.0",
    "logic_urn": "urn:cotutorial:logic:plan:1.0.0",
    "outputs_urn": "urn:cotutorial:schema:out:1.0.0",
    "runtimeRef": {"id": "cotutorial-kernel", "version": "0.2.0", "mode": "metadata-only"},
}


def _base_doc(step_extra: dict | None = None) -> dict:
    step = {
        "id": "step-1",
        "title": "Step 1",
        "actor": "machine",
        "kind": "read",
    }
    if step_extra:
        step.update(step_extra)
    return {
        "schema": "cotutorial.tutorial/v1",
        "id": "urn-meta-test",
        "title": "URN Metadata Test",
        "steps": [step],
    }


class TestTutorialUrnMetadata(unittest.TestCase):
    def test_backwards_compatibility_omits_optional_metadata_keys(self):
        tut = Tutorial.from_dict(_base_doc())
        step_dict = tut.to_dict()["steps"][0]
        for key in ("uri", "inputs_urn", "logic_urn", "outputs_urn", "runtimeRef", "runtime_ref"):
            self.assertNotIn(key, step_dict)

    def test_round_trip_preserves_canonical_metadata_and_mapping_runtime_ref(self):
        tut = Tutorial.from_dict(_base_doc(copy.deepcopy(_VALID_META)), require_urn_metadata=True)
        exported = tut.to_dict()
        step_dict = exported["steps"][0]
        for key, value in _VALID_META.items():
            self.assertEqual(step_dict[key], value)
        reloaded = Tutorial.from_dict(exported, require_urn_metadata=True)
        self.assertEqual(reloaded.plan_hash, tut.plan_hash)
        self.assertEqual(reloaded.to_dict()["steps"][0]["runtimeRef"], _VALID_META["runtimeRef"])

    def test_runtime_ref_accepts_urn_sha256_and_ref_mapping(self):
        sha_ref = "sha256:" + "a" * 64
        for candidate in (
            "urn:cotutorial:runtime:kernel:0.2.0",
            sha_ref,
            {"ref": "urn:cotutorial:runtime:kernel:0.2.0", "version": "0.2.0"},
        ):
            meta = copy.deepcopy(_VALID_META)
            meta["runtimeRef"] = candidate
            tut = Tutorial.from_dict(_base_doc(meta), require_urn_metadata=True)
            self.assertEqual(tut.to_dict()["steps"][0]["runtimeRef"], candidate)

    def test_plan_hash_is_sensitive_to_every_contract_field(self):
        base = Tutorial.from_dict(_base_doc(copy.deepcopy(_VALID_META)))
        mutations = {
            "uri": "proc://cotutorial/tutorial/verify/v1",
            "inputs_urn": "urn:cotutorial:schema:in:2.0.0",
            "logic_urn": "urn:cotutorial:logic:plan:2.0.0",
            "outputs_urn": "urn:cotutorial:schema:out:2.0.0",
            "runtimeRef": {"id": "cotutorial-kernel", "version": "0.3.0", "mode": "metadata-only"},
        }
        for key, new_value in mutations.items():
            with self.subTest(field=key):
                mutated = copy.deepcopy(_VALID_META)
                mutated[key] = new_value
                other = Tutorial.from_dict(_base_doc(mutated))
                self.assertNotEqual(other.plan_hash, base.plan_hash)

    def test_aliases_accepted_and_conflicts_rejected(self):
        aliased = {
            "process_uri": _VALID_META["uri"],
            "input_urn": _VALID_META["inputs_urn"],
            "logic_urn": _VALID_META["logic_urn"],
            "output_urn": _VALID_META["outputs_urn"],
            "runtime_ref": _VALID_META["runtimeRef"],
        }
        tut = Tutorial.from_dict(_base_doc(aliased), require_urn_metadata=True)
        step_dict = tut.to_dict()["steps"][0]
        self.assertEqual(step_dict["uri"], _VALID_META["uri"])
        self.assertEqual(step_dict["inputs_urn"], _VALID_META["inputs_urn"])
        self.assertEqual(step_dict["outputs_urn"], _VALID_META["outputs_urn"])
        self.assertEqual(step_dict["runtimeRef"], _VALID_META["runtimeRef"])

        conflict_cases = [
            ("uri", "process_uri", "proc://other/op/v1"),
            ("inputs_urn", "input_urn", "urn:other:in:1"),
            ("outputs_urn", "output_urn", "urn:other:out:1"),
            ("runtimeRef", "runtime_ref", "sha256:" + "b" * 64),
        ]
        for canon, alias, other_val in conflict_cases:
            with self.subTest(conflict=f"{canon}/{alias}"):
                bad = copy.deepcopy(_VALID_META)
                bad[alias] = other_val
                with self.assertRaisesRegex(ValueError, "conflicting values"):
                    Tutorial.from_dict(_base_doc(bad))

    def test_require_urn_metadata_rejects_each_missing_field(self):
        for key in ("uri", "inputs_urn", "logic_urn", "outputs_urn", "runtimeRef"):
            with self.subTest(missing=key):
                incomplete = copy.deepcopy(_VALID_META)
                del incomplete[key]
                with self.assertRaisesRegex(ValueError, f"{key} is required"):
                    Tutorial.from_dict(_base_doc(incomplete), require_urn_metadata=True)

    def test_rejects_invalid_uri_urn_and_runtime_ref_values(self):
        bad_cases = [
            ("uri", "not-a-uri", "valid URI"),
            ("inputs_urn", "http://not-a-urn", "valid URN"),
            ("logic_urn", "urn:bad", "valid URN"),
            ("outputs_urn", "", "valid URN"),
            ("runtimeRef", "plain-string", "valid URN or sha256 digest"),
            ("runtimeRef", {"id": "", "version": "1.0.0"}, "non-empty 'ref' or 'id'"),
            ("runtimeRef", {"id": "kernel", "version": ""}, "non-empty 'version'"),
            ("runtimeRef", {"id": "kernel", "version": "1.0.0", "token": "redacted"}, "forbidden secret field"),
            (
                "runtimeRef",
                {"id": "kernel", "version": "1.0.0", "nested": {"credentials": {"api_key": "x"}}},
                "forbidden secret field",
            ),
            ("runtimeRef", {"id": "kernel", "version": "1.0.0", "mode": "exec"}, "mode 'exec' is forbidden"),
            (
                "runtimeRef",
                {"id": "kernel", "version": "1.0.0", "execution_allowed": True},
                "execution_allowed=true",
            ),
            ("runtimeRef", {"id": "kernel", "version": "1.0.0", "extra": float("nan")}, "(?i)nan"),
            ("runtimeRef", 123, "URN/sha256 string or mapping"),
        ]
        for key, bad_val, pattern in bad_cases:
            with self.subTest(field=key, value=bad_val):
                bad = copy.deepcopy(_VALID_META)
                bad[key] = bad_val
                with self.assertRaisesRegex(ValueError, pattern):
                    Tutorial.from_dict(_base_doc(bad))

    def test_cyclic_graph_with_urn_metadata_is_rejected(self):
        doc = {
            "schema": "cotutorial.tutorial/v1",
            "id": "urn-cycle",
            "title": "Cycle with URN metadata",
            "steps": [
                {"id": "a", "title": "A", "actor": "machine", "kind": "read", "depends_on": ["b"], **_VALID_META},
                {"id": "b", "title": "B", "actor": "machine", "kind": "read", "depends_on": ["a"], **_VALID_META},
            ],
        }
        with self.assertRaisesRegex(ValueError, "cyclic"):
            Tutorial.from_dict(doc, require_urn_metadata=True)


if __name__ == "__main__":
    unittest.main()
