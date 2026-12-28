from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from cotutorial import google_pay_dom as dom
from cotutorial import google_pay_scan as scan
from cotutorial import google_pay_twinerd as tw
from cotutorial.google_pay_rows import (
    digest,
    parse_row,
    read_amount,
    read_date,
    reconcile,
)

ACCOUNT = digest("owner@example.org")


def payment(ref="T1", label="Store 29,00 zł"):
    return {"id": ref, "date": "2026-03-01", "text": label}


def collect(*pages):
    return scan.collect("payments", pages, 2026, ACCOUNT, lambda rows: None)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1 222,00 zł", ("1222.00", "PLN")),
        ("USD 10.00", ("10.00", "USD")),
        ("18 Dec 2026 USD 4.00", ("4.00", "USD")),
        ("€1.234,56", ("1234.56", "EUR")),
        ("−$1,200.20", ("-1200.20", "USD")),
        ("10 EUR, 11 PLN", None),
    ],
)
def test_money(value, expected):
    assert read_amount(value) == expected


@pytest.mark.parametrize(
    "label", ["2026-03-01T10:00", "1 marca 2026", "Mar 1, 2026", "01.03.2026"]
)
def test_dates(label):
    assert read_date(label).isoformat() == "2026-03-01"


def test_repeated_pages_and_equal_but_distinct_transactions():
    rows, report = collect([payment()], [payment(), payment("T2")])
    assert len(rows) == 2 and report["repeated"] == 1
    assert {r["review"] for r in reconcile(rows)} == {"same_amount_and_date"}
    assert report["status"] == "complete"


def test_conflicting_transaction_not_silently_counted():
    assert (
        collect([payment(), payment(label="Shop 40 PLN")])[1]["status"]
        == "conflicting_reference"
    )


def test_no_ids_and_unknown_rows():
    rows, report = collect([payment(""), payment("")], [payment("")])
    assert len(rows) == 2 and report["status"] == "identity_unverified"
    assert collect([{"text": "Date unknown"}])[1]["status"] == "parse_incomplete"
    assert collect()[1]["status"] == "unverified_empty"
    assert collect([])[1]["status"] == "complete"


def test_year_scope_card_and_refund():
    assert (
        parse_row({**payment(), "date": "2025-01-01"}, "wallet", 2026, ACCOUNT) is None
    )
    row = parse_row(payment(label="Refund ABC $10.00"), "wallet", 2026, ACCOUNT)
    assert row["kind"] == "refund"
    card = parse_row(
        {"text": "Visa 4111 1111 1111 1111 07/29"}, "methods", 2026, ACCOUNT
    )
    assert "4111" not in card["description"] and "07/29" not in card["description"]


def test_receipt_not_another_transaction():
    order = "GPA.1234-5678-9876-12345"
    raw = dict(
        payment(label="Receipt " + order + " $12.30 private-snippet"),
        subject="Google receipt",
    )
    mail = parse_row(raw, "gmail", 2026, ACCOUNT)
    assert mail["kind"] == "receipt_candidate" and "private" not in mail["description"]
    records = reconcile([mail, parse_row(raw, "payments", 2026, ACCOUNT)])
    assert all(r["review"] == "shared_order" for r in records)
    with pytest.raises(ValueError):
        parse_row(payment(label="verification code 123456"), "gmail", 2026, ACCOUNT)


@pytest.mark.parametrize(
    "url",
    [
        "http://payments.google.com/gp/w/u/0/home/activity",
        "https://payments.google.com.invalid/home/activity",
        "https://accounts.google.com/",
        "https://payments.google.com/gp/w/u/0/home/paymentmethods",
        "https://user@payments.google.com/gp/w/u/0/home/activity",
    ],
)
def test_wrong_origin_or_view(url):
    assert not dom.allowed(url, "payments")


def test_guard():
    page = SimpleNamespace(
        url=dom.url_for("gmail", 2026), evaluate=lambda _: ["owner@example.org"]
    )
    tw.guard(page, "gmail", 2026, ACCOUNT)
    with pytest.raises(tw.StopScan, match="account_unverified"):
        tw.guard(page, "gmail", 2026, digest("other"))
    with pytest.raises(tw.StopScan, match="unexpected_search"):
        tw.guard(page, "gmail", 2025, ACCOUNT)
    page.url = "https://accounts.google.com/signin"
    with pytest.raises(tw.StopScan, match="login_required"):
        tw.guard(page, "gmail", 2026, ACCOUNT)


def test_no_host_fallback(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":10")
    monkeypatch.setenv("COLUMNS", "80")
    assert "COLUMNS" not in tw.twinerd_env()
    records = [{"target_id": "default", "display": ":10", "attached": True}]
    monkeypatch.setattr(
        tw.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            stdout=json.dumps({"ok": True, "targets": records})
        ),
    )
    with pytest.raises(tw.StopScan, match="unsafe_display"):
        tw.desktop("default")
    records[0]["display"] = ":98"
    assert tw.desktop("default") == ":98"
    records.append(records[0])
    with pytest.raises(tw.StopScan):
        tw.desktop("default")
    with pytest.raises(tw.StopScan):
        tw.profile("../outside")


def test_repeat_and_interruption_preserve_previous_complete_export(
    tmp_path, monkeypatch
):
    args = SimpleNamespace(year=2026, source="payments", max_pages=5)
    monkeypatch.setattr(
        tw, "pages", lambda *args: iter([[payment(label="=unsafe 1 PLN")]])
    )
    result = scan.scan(None, tmp_path, args, ACCOUNT)
    folder = tmp_path / "docs" / ACCOUNT[:16] / "2026"
    path = folder / "payments.csv"
    data = path.read_bytes()
    assert result["status"] == "complete" and path.stat().st_mode & 0o777 == 0o600
    assert next(iter(csv.DictReader(path.open(encoding="utf-8-sig"), delimiter=";")))[
        "description"
    ].startswith("'=")
    scan.scan(None, tmp_path, args, ACCOUNT)
    assert path.read_bytes() == data

    def stop(*args):
        yield [payment("T2")]
        raise tw.StopScan("page_limit")

    monkeypatch.setattr(tw, "pages", stop)
    result = scan.scan(None, tmp_path, args, ACCOUNT)
    assert result["status"] == "partial"
    assert (folder / "payments.partial.csv").exists() and path.read_bytes() == data


def test_no_data_in_status_and_stop_on_login(tmp_path, monkeypatch):
    def interrupted(*args):
        raise tw.StopScan("login_required")
        yield

    monkeypatch.setattr(tw, "pages", interrupted)
    args = SimpleNamespace(year=2026, source="all", max_pages=5)
    result = scan.scan(None, tmp_path, args, ACCOUNT)
    assert result["sources"]["payments"]["status"] == "login_required"
    assert result["sources"]["gmail"]["status"] == "not_scanned"
    assert "owner@example.org" not in json.dumps(result)


def test_account_pin(tmp_path, monkeypatch):
    monkeypatch.delenv("COTUTORIAL_GOOGLE_ACCOUNT", raising=False)
    with pytest.raises(tw.StopScan, match="enrollment_required"):
        scan.identity(None, tmp_path, False)
    (tmp_path / "account.sha256").write_text(ACCOUNT)
    assert scan.identity(None, tmp_path, False) == ACCOUNT
    monkeypatch.setenv("COTUTORIAL_GOOGLE_ACCOUNT", "other@example.org")
    with pytest.raises(tw.StopScan, match="account_mismatch"):
        scan.identity(None, tmp_path, True)


def test_cli(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path))
    from cotutorial.cli import main

    monkeypatch.setattr(tw, "login", lambda vm: None)
    assert main(["google-scan", "--login"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "awaiting_human"
    assert main(["google-scan", "--year", "1000"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "invalid_range"


def test_pages_preserve_partial_before_guard_failure(monkeypatch):
    state = {"calls": 0}
    page = SimpleNamespace(
        url=dom.URLS["payments"],
        set_default_timeout=lambda n: None,
        goto=lambda *a, **k: None,
        close=lambda: state.update(closed=True),
        wait_for_timeout=lambda n: None,
        evaluate=lambda script: ["owner@example.org"],
    )
    ctx = SimpleNamespace(new_page=lambda: page)

    def advance(*a):
        state["calls"] += 1
        page.url = "https://accounts.google.com/"
        return "next"

    def read(*args):
        tw.guard(page, "payments", 2026, ACCOUNT)
        return (
            SimpleNamespace(evaluate=advance),
            {},
            {"rows": [payment()], "end": False, "empty": False},
        )

    monkeypatch.setattr(tw, "view", read)
    rows, report = scan.collect(
        "payments",
        tw.pages(ctx, "payments", 2026, ACCOUNT, 2),
        2026,
        ACCOUNT,
        lambda rows: None,
    )
    assert len(rows) == 1 and report["status"] == "login_required"
    assert state == {"calls": 1, "closed": True}


def test_only_verified_terminal_state_can_finish(monkeypatch):
    page = SimpleNamespace(
        url=dom.URLS["wallet"],
        set_default_timeout=lambda n: None,
        goto=lambda *a, **k: None,
        close=lambda: None,
        wait_for_timeout=lambda n: None,
        evaluate=lambda script: ["owner@example.org"],
    )
    ctx = SimpleNamespace(new_page=lambda: page)
    frame = SimpleNamespace(evaluate=lambda *a: "bottom")
    value = {"rows": [payment()], "end": False, "empty": False}
    monkeypatch.setattr(tw, "view", lambda *a: (frame, {}, value))
    with pytest.raises(tw.StopScan, match="visible_only"):
        list(tw.pages(ctx, "wallet", 2026, ACCOUNT, 2))
    value["end"] = True
    assert list(tw.pages(ctx, "wallet", 2026, ACCOUNT, 2)) == [[payment()]]


def test_wrong_profile_or_unsafe_pin(tmp_path, monkeypatch):
    monkeypatch.delenv("COTUTORIAL_GOOGLE_ACCOUNT", raising=False)
    assert not dom.allowed(dom.URLS["wallet"].replace("/0/", "/2/"), "wallet")
    assert not dom.allowed(
        dom.URLS["payments"].replace("/0/", "/1/"), "payments", frame=True
    )
    (tmp_path / "account.sha256").write_text("../../")
    with pytest.raises(tw.StopScan):
        scan.identity(None, tmp_path, False)


def test_empty_full_scan_replaces_old_evidence(tmp_path, monkeypatch):
    args = SimpleNamespace(year=2026, source="all", max_pages=5)
    folder = tmp_path / "docs" / ACCOUNT[:16] / "2026"
    folder.mkdir(mode=0o700, parents=True)
    (folder / "evidence.partial.csv").write_text("stale")
    (folder / "evidence.csv").write_text("stale")
    monkeypatch.setattr(tw, "pages", lambda *a: iter([[]]))
    assert scan.scan(None, tmp_path, args, ACCOUNT)["status"] == "complete"
    assert not (folder / "evidence.partial.csv").exists()
    assert "stale" not in (folder / "evidence.csv").read_text()


class SyntheticPage:
    def __init__(self):
        self.frames = [self]
        self.main_frame = self
        self.second = False

    def goto(self, url, **kwargs):
        self.url = url

    def evaluate(self, script, args=None):
        if script == dom.IDENTITY:
            return ["owner@example.org"]
        source = args["source"]
        assert self.url == dom.url_for(source, 2026)
        if script == dom.ADVANCE:
            assert source == "payments" and not self.second
            self.second = True
            return "next"
        assert script == dom.SNAPSHOT
        rows = {
            "payments": [payment()],
            "methods": [{"id": "M1", "text": "Visa •••• 1111"}],
            "wallet": [payment("W1")],
            "subscriptions": [{"id": "S1", "text": "Google One"}],
            "gmail": [dict(payment("gmail1"), subject="Your receipt")],
        }[source]
        if self.second:
            rows.append(payment("T2", "Store 55 PLN"))
        return {
            "rows": rows,
            "empty": False,
            "busy": False,
            "end": source != "payments" or self.second,
        }

    def set_default_timeout(self, ms):
        assert ms > 0

    def wait_for_timeout(self, ms):
        assert ms > 0

    def close(self):
        self.closed = True


def verify_scan(ctx, root):
    account = scan.identity(ctx, root, True)
    assert account == ACCOUNT
    from cotutorial.scan_progress import ScanProgress, read_status

    args = SimpleNamespace(year=2026, max_pages=4, source="all", vm="default")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("COTUTORIAL_RUNS_DIR", str(root / "runs"))
        progress = ScanProgress(args)
        result = scan.scan(ctx, root, args, account, progress)
        progress.finish(result)
        snapshot = read_status(progress.run_id)
        assert snapshot["overall_status"] == "completed"
        assert snapshot["step_results"]["payments"]["repeated"] == 1
        assert "Powtórzenia 1" in progress.guide.read_text()
    assert result["status"] == "complete"
    assert result["sources"]["payments"]["records"] == 2
    assert result["sources"]["payments"]["repeated"] == 1
    assert result["sources"]["gmail"]["records"] == 1
    path = root / "docs" / ACCOUNT[:16] / "2026" / "evidence.csv"
    with path.open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file, delimiter=";"))
    assert len(rows) == 6
    assert {row["source"] for row in rows} == set(dom.URLS)
    assert [row["kind"] for row in rows if row["source"] == "gmail"] == [
        "receipt_candidate"
    ]


def test_all_views(tmp_path, monkeypatch):
    monkeypatch.delenv("COTUTORIAL_GOOGLE_ACCOUNT", raising=False)
    verify_scan(SimpleNamespace(new_page=SyntheticPage), tmp_path)


def run_twinerd_integration(tmp_path, monkeypatch):
    """Use only a fresh test profile and intercept provider requests locally."""
    monkeypatch.delenv("COTUTORIAL_GOOGLE_ACCOUNT", raising=False)
    monkeypatch.setattr(tw, "profile", lambda vm: tmp_path / "browser")
    base = '<a aria-label="Google Account: Owner (owner@example.org)" href="https://accounts.google.com/">owner</a>'

    def fixture(route):
        url = route.request.url.split("#")[0]
        html = ""
        if "mail.google.com" in url:
            html = '<table><tr class="zA" data-legacy-thread-id="thread1"><td class="xW"><span title="Mar 1, 2026"></span></td><td><span class="bog">Your receipt</span><span class="y2"> 30 PLN</span></td></tr></table><button aria-label="Older" disabled>Older</button>'
        elif "paymentmethods" in url:
            html = '<div data-instrument-id="M1">Visa •••• 1111</div><div>End of activity</div>'
        elif "subscriptions" in url:
            html = '<div data-subscription-id="S1">Google One 2026-03-01</div><div>End of activity</div>'
        elif "transactions" in url:
            html = '<div data-transaction-id="W1">2026-03-01 Shop 20 PLN</div><div>End of transactions</div>'
        elif "activity" in url:
            html = """<div data-transaction-id="T1">2026-03-01 Shop 20 PLN</div><button onclick="this.outerHTML='<div data-transaction-id=T2>2026-03-02 Other 55 PLN</div><div>End of activity</div>'">Show more transactions</button>"""
        if not html:
            route.abort()
            return
        route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=base + '<main role="main">' + html + "</main>",
        )

    with tw.browser("default") as ctx:
        ctx.route("**/*", fixture)
        verify_scan(ctx, tmp_path)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root, pytest.MonkeyPatch.context() as patch:
        run_twinerd_integration(Path(root), patch)
    print("Twinerd Google scan integration passed")


def test_other_commands_do_not_evaluate_google_scan_date(monkeypatch):
    from cotutorial.cli import _build_parser

    def unexpected_clock():
        pytest.fail("Google defaults must be resolved only by google-scan")

    monkeypatch.setattr(scan, "date", SimpleNamespace(today=unexpected_clock))
    assert _build_parser().parse_args(["google-scan"]).year is None
