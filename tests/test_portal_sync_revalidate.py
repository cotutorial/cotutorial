"""Tests for cotutorial.portal_sync.revalidate_portal_runs and CLI --revalidate."""

from __future__ import annotations

import json
import sys
from unittest import mock

from cotutorial.cli import main as cli_main
from cotutorial.portal_sync import revalidate_portal_runs


class _FakeResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_revalidate_portal_runs_dedup_pr_resolution_and_fail_closed() -> None:
    listing = {
        "runs": [
            {
                "run_id": "run_dup_new",
                "scenario_id": "sc-pr",
                "status": "awaiting_human",
                "overall_status": "awaiting_human",
                "updated_at": 2000,
                "steps_summary": [{"id": "s1", "status": "awaiting_human"}],
            },
            {
                "run_id": "run_dup_old",
                "scenario_id": "sc-pr",
                "status": "awaiting_human",
                "overall_status": "awaiting_human",
                "updated_at": 1000,
                "steps_summary": [{"id": "s1", "status": "awaiting_human"}],
            },
            {
                "run_id": "run_tellmesh_pending",
                "scenario_id": "sc-tm",
                "status": "awaiting_human",
                "overall_status": "awaiting_human",
                "updated_at": 1500,
                "steps_summary": [{"id": "s1", "status": "awaiting_human"}],
            },
            {
                "run_id": "run_already_done",
                "scenario_id": "sc-done",
                "status": "executed",
                "overall_status": "completed",
                "updated_at": 3000,
            },
        ]
    }
    plans = {
        "run_dup_new": {
            "steps": [{"id": "s1", "status": "pending", "bang_links": ["https://github.com/cotutorial/api/pull/39"]}]
        },
        "run_tellmesh_pending": {
            "steps": [
                {
                    "id": "s1",
                    "status": "pending",
                    "bang_links": [
                        "https://github.com/cotutorial/api/pull/39",
                        "https://tellmesh.com/login/permissions.html?request=dec_1",
                    ],
                }
            ]
        },
    }
    patched: list[tuple[str, dict]] = []

    def fake_urlopen(req, timeout=12.0):
        method = req.get_method()
        url = req.full_url
        if method == "GET" and "/v1/runs" in url:
            return _FakeResp(listing)
        if method == "GET" and "/v1/plans/" in url:
            rid = url.rsplit("/", 1)[-1]
            return _FakeResp(plans.get(rid, {}))
        if method == "PATCH" and "/v1/runs/" in url:
            rid = url.rsplit("/", 1)[-1]
            patched.append((rid, json.loads(req.data.decode("utf-8"))))
            return _FakeResp({"run": {"run_id": rid}})
        raise AssertionError(f"unexpected call {method} {url}")

    checker = lambda o, r, n: {"state": "closed", "merged": True}  # noqa: E731

    with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
        dry = revalidate_portal_runs(api_base="https://api.cotutorial.com", apply=False, pr_state_checker=checker, now=5000)
        assert dry["before_open"] == 3
        assert dry["superseded"] == 1
        assert dry["resolved"] == 1
        assert dry["kept_open"] == 1
        assert patched == []

        applied = revalidate_portal_runs(api_base="https://api.cotutorial.com", apply=True, pr_state_checker=checker, now=5000)
        assert applied["before_open"] == 3
        assert dict(patched) == {
            "run_dup_old": {"status": "superseded", "overall_status": "superseded"},
            "run_dup_new": {"status": "resolved", "overall_status": "completed"},
        }

        fail_closed = revalidate_portal_runs(api_base="https://api.cotutorial.com", apply=False, pr_state_checker=lambda *_: None, now=5000)
        assert fail_closed["resolved"] == 0 and fail_closed["kept_open"] == 2


def test_cli_runs_revalidate_json(capsys) -> None:
    report = {
        "schema": "cotutorial.runs-revalidation/v1",
        "apply": False,
        "before_open": 1,
        "superseded": 0,
        "resolved": 0,
        "kept_open": 1,
        "actions": [{"run_id": "run_1", "recommended_action": "keep_open", "applied": False}],
    }
    with mock.patch("cotutorial.cli.revalidate_portal_runs", return_value=report) as mocked, mock.patch.object(
        sys, "argv", ["cotutorial", "runs", "--revalidate", "--json"]
    ):
        rc = cli_main()
    assert rc == 0
    mocked.assert_called_once()
    assert json.loads(capsys.readouterr().out)["schema"] == "cotutorial.runs-revalidation/v1"
