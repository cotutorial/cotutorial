# SPDX-License-Identifier: Apache-2.0
"""End-to-end URG audit integrity checks for bottleneck-report."""

import hashlib
import json

import pytest

from cotutorial.cli import main

TASK = "example/repo/task"
SHA = hashlib.sha256("żółty".encode()).hexdigest()
CID = TASK + "#primary:" + SHA[:16]
WHEN = "2026-12-29T12:05:00Z"


def _write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _seal(doc):
    body = {
        k: v
        for k, v in doc.items()
        if k
        not in {
            "authority",
            "auto_import",
            "execution_allowed",
            "acceptance_granted",
            "production_gate",
            "valid",
            "schema",
            "report_digest",
        }
    }
    data = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    doc["report_digest"] = "sha256:" + hashlib.sha256(data.encode()).hexdigest()
    return doc


@pytest.fixture
def sample(tmp_path):
    record = {
        "criterion_id": CID,
        "criterion_version": 2,
        "criterion_sha256": SHA,
        "actor": "author",
        "verifier_actor": "reviewer",
        "authority": False,
        "acceptance_granted": False,
        "production_gate": "HOLD",
    }
    proof = {
        "schema": "wellmanifest.urg/criterion-evidence-record/v1alpha1",
        "repository": "example/repo",
        "task_ref": TASK,
        "evidence_records": [record],
    }
    file = tmp_path / "proof"
    _write(file, proof)
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    index = [
        {
            "repo": "example/repo",
            "path": "proof.json",
            "criterion": CID,
            "criterion_sha256": SHA,
            "sha256": sha,
            "acceptance_granted": False,
        }
    ]
    _write(tmp_path / "index", index)
    window = {
        "scope_id": "pilot",
        "release_id": "sample",
        "delta_sha256": "sha256:" + "a" * 64,
        "window_start": "2026-12-29T10:00:00Z",
        "window_end": "2026-12-29T12:00:00Z",
        "observed_at": WHEN,
    }
    _write(tmp_path / "window", window)
    bound = {
        "criterion_id": CID,
        "task_ref": TASK,
        "review_label": "żółty",
        "version": 2,
        "status": "EVIDENCE_BOUND",
        "gap_codes": [],
    }
    unknown = dict(
        bound,
        criterion_id=TASK + "#other:0123456789abcdef",
        status="UNKNOWN",
        gap_codes=["GAP-CRIT-MISSING-EVIDENCE-REF"],
    )
    kind = "UNVERSIONED_OR_INCOMPLETE_EVIDENCE"
    task = {
        "task_ref": TASK,
        "file_status": kind,
        "file_sha256": sha,
        "evidence_ref": "example/repo/proof.json",
        "size_bytes": file.stat().st_size,
        "criteria_count": 2,
        "gap_codes": [],
    }
    audit = _seal(
        {
            "schema": "wellmanifest.urg/criterion-evidence-file-audit/v1alpha1",
            "as_of": WHEN,
            "priority_scope": "pilot",
            "valid": False,
            "status": "UNKNOWN",
            "counts": {"total": 2, "evidence_bound": 1, "unknown": 1, "conflict": 0},
            "task_counts": {"total_tasks": 1, "by_file_status": {kind: 1}},
            "priority_cards_summary": {},
            "evaluations": [unknown, bound],
            "task_audits": [task],
            "missing_evidence_refs": [unknown],
            "conflicts": [],
            "authority": False,
            "auto_import": False,
            "acceptance_granted": False,
            "execution_allowed": False,
            "production_gate": "HOLD",
        }
    )
    _write(tmp_path / "audit", audit)
    return audit


def _args(root, prefix="--"):
    return [
        prefix + "urg-audits",
        str(root / "audit"),
        prefix + "urg-evidence-index",
        str(root / "index"),
        prefix + "urg-evidence",
        str(root / "proof"),
    ]


def _run(root, capsys, flags, rc=0):
    code = main(
        ["bottleneck-report", "--input", str(root / "window"), "--json", *flags]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == rc, list(payload)
    if rc:
        assert payload["error"] == "bottleneck_report_failed"
        assert set(payload) == {"error", "detail"}
    return payload


def test_strict_external_and_embedded_mixed_task(tmp_path, sample, capsys):
    flags = _args(tmp_path)
    output = _run(tmp_path, capsys, flags)
    assert output["metrics"]["total_records"] == 2
    assert output["metrics"]["accepted_count"] == 0
    assert output["production_gate"] == "HOLD"
    assert output["acceptance_granted"] is False
    rows = {r["stage"]: r for r in output["items"]}
    bound = rows["EVIDENCE_BOUND"]
    assert bound["producer_actor"] == "author" and not bound["independent_verifier"]
    assert bound["version"] == "2" and bound["criterion_id"] == CID
    assert bound["source_hash"] == sample["task_audits"][0]["file_sha256"]
    assert bound["evidence_ref"] == "example/repo/proof.json"
    assert not rows["UNKNOWN"]["source_hash"] and not rows["UNKNOWN"]["evidence_ref"]
    plain = _run(tmp_path, capsys, flags[:2])
    assert not any(i["producer_actor"] for i in plain["items"])
    assert [i["source_hash"] for i in plain["items"]] == [
        i["source_hash"] for i in output["items"]
    ]
    window = json.loads((tmp_path / "window").read_bytes())
    sample["evaluations"].reverse()
    window["sources"] = {"urg_file_audits": {"consolidated_result": _seal(sample)}}
    _write(tmp_path / "window", window)
    assert _run(tmp_path, capsys, flags[2:]) == output


@pytest.mark.parametrize(
    "key", ["version", "file_sha256", "evidence_ref", "report_digest"]
)
@pytest.mark.parametrize("missing", [True, False])
def test_bad_inputs_even_with_new_digest(tmp_path, sample, capsys, key, missing):
    target = {"version": sample["evaluations"][1], "report_digest": sample}.get(
        key, sample["task_audits"][0]
    )
    if missing:
        del target[key]
    else:
        target[key] = {
            "version": 1,
            "file_sha256": "c" * 64,
            "evidence_ref": "example/repo/other",
            "report_digest": "sha256:" + "d" * 64,
        }[key]
    if key != "report_digest":
        _seal(sample)
    _write(tmp_path / "audit", sample)
    _run(tmp_path, capsys, _args(tmp_path), 2)


@pytest.mark.parametrize(
    "case",
    [
        "digest",
        "authority",
        "alternate",
        "tasks",
        "evaluations",
        "bool_version",
        "count",
    ],
)
def test_invalid_envelope_fails_without_file_options(tmp_path, sample, capsys, case):
    if case == "digest":
        sample["priority_scope"] = "modified"
    elif case == "alternate":
        sample["rows"] = []
    elif case in ("tasks", "evaluations"):
        rows = sample["task_audits" if case == "tasks" else case]
        rows.append(rows[0])
        _seal(sample)
    elif case == "bool_version":
        sample["evaluations"][1]["version"] = True
        _seal(sample)
    elif case == "count":
        sample["counts"]["unknown"] += 1
        _seal(sample)
    else:
        sample["acceptance_granted"] = True
    _write(tmp_path / "audit", sample)
    _run(tmp_path, capsys, _args(tmp_path)[:2], 2)


@pytest.mark.parametrize(
    "case",
    [
        "bytes",
        "index",
        "duplicate",
        "version",
        "actor",
        "authority",
        "duplicate_key",
        "symlink",
    ],
)
def test_independent_inputs(tmp_path, sample, capsys, case):
    proof = tmp_path / "proof"
    index = json.loads((tmp_path / "index").read_bytes())
    if case == "bytes":
        proof.write_bytes(proof.read_bytes() + b" ")
    elif case == "symlink":
        proof.rename(tmp_path / "other")
        proof.symlink_to(tmp_path / "other")
    elif case == "duplicate_key":
        proof.write_text('{"k":1,"k":2}')
    elif case == "index":
        index[0]["criterion_sha256"] = "f" * 64
    elif case == "duplicate":
        index.append(index[0])
    else:
        doc = json.loads(proof.read_bytes())
        rec = doc["evidence_records"][0]
        if case == "version":
            rec["criterion_version"] = 1
        elif case == "actor":
            rec["verifier_actor"] = rec["actor"]
        else:
            rec["authority"] = True
        _write(proof, doc)
        task = sample["task_audits"][0]
        task["size_bytes"] = proof.stat().st_size
        index[0]["sha256"] = task["file_sha256"] = hashlib.sha256(
            proof.read_bytes()
        ).hexdigest()
        _write(tmp_path / "audit", _seal(sample))
    _write(tmp_path / "index", index)
    _run(tmp_path, capsys, _args(tmp_path), 2)


def test_compare_verifies_each_window(tmp_path, sample, capsys):
    flags = _args(tmp_path)
    after = _args(tmp_path, "--after-")
    for bad in (flags[2:], flags[:-2], flags[:2] + flags[-2:], after):
        _run(tmp_path, capsys, bad, 2)
    both = flags + ["--compare-after", str(tmp_path / "window")] + after
    out = _run(tmp_path, capsys, both)
    assert out["before_digest"] == out["after_digest"]
    both[-1] = _write(tmp_path / "invalid", {})
    _run(tmp_path, capsys, both, 2)
    _write(tmp_path / "audit", sample["evaluations"])
    _run(tmp_path, capsys, flags, 2)


def test_strict_report_cannot_be_overwritten_by_other_sources(tmp_path, sample, capsys):
    flags = _args(tmp_path)
    _run(tmp_path, capsys, flags + flags[:2], 2)
    window = json.loads((tmp_path / "window").read_bytes())
    window["records"] = [
        {
            "criterion_id": CID,
            "repo": "example/repo",
            "task_id": "task",
            "version": "2",
            "stage": "EVIDENCE_BOUND",
            "source_hash": "e" * 64,
        }
    ]
    _write(tmp_path / "window", window)
    _run(tmp_path, capsys, flags, 2)


def test_repeated_documents_do_not_share_task_bindings(tmp_path, sample, capsys):
    second = json.loads((tmp_path / "audit").read_bytes())
    for row in second["evaluations"] + second["missing_evidence_refs"]:
        row["criterion_id"] += "-second"
    second["task_audits"][0]["file_sha256"] = "b" * 64
    flags = _args(tmp_path)[:2] + [
        "--urg-audits",
        _write(tmp_path / "second", _seal(second)),
    ]
    out = _run(tmp_path, capsys, flags)
    assert out["metrics"]["total_records"] == 4
    hashes = {
        i["criterion_id"]: i["source_hash"] for i in out["items"] if i["source_hash"]
    }
    assert hashes == {
        CID: sample["task_audits"][0]["file_sha256"],
        CID + "-second": "b" * 64,
    }
