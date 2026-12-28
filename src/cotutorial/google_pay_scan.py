"""Autonomous, read-only Google finance scan on a dedicated Twinerd target.

First run 'cotutorial google-scan --login', sign in on the requested VM and
close its Chrome window. Run 'cotutorial google-scan --enroll --year 2026'
once to bind the single visible Google identity. Further runs need no flags
except the year / target. Alternatively set COTUTORIAL_GOOGLE_ACCOUNT to the
expected email instead of enrolling. An incomplete scan exits with code 2.
"""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from . import google_pay_dom as dom
from . import google_pay_twinerd as tw
from .google_pay_rows import FIELDS, digest, parse_row, reconcile


def register(parser):
    parser.add_argument("--vm", default="default", help="Attached local Twinerd target")
    parser.add_argument(
        "--year", type=int, help="Calendar year (defaults to current year)"
    )
    parser.add_argument("--source", choices=["all", *dom.URLS], default="all")
    parser.add_argument("--max-pages", type=int, default=120)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--login",
        action="store_true",
        help="Open interactive Google sign-in in Twinerd",
    )
    mode.add_argument(
        "--enroll",
        action="store_true",
        help="Pin the single signed-in identity on first scan",
    )
    mode.add_argument(
        "--status",
        metavar="RUN_ID",
        help="Read one saved scan without opening a browser",
    )
    parser.epilog = __doc__


def atomic(path, write):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.parent.stat().st_mode & 0o077:
        raise tw.StopScan("unsafe_output")
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", newline="", delete=False
    ) as f:
        try:
            write(f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def identity(ctx, root, enroll):
    pin = root / "account.sha256"
    supplied = os.getenv("COTUTORIAL_GOOGLE_ACCOUNT", "").strip().lower()
    expected = digest(supplied) if supplied else ""
    if pin.is_symlink():
        raise tw.StopScan("unsafe_profile")
    if pin.exists():
        saved = pin.read_text().strip()
        if not re.fullmatch(r"[a-f0-9]{64}", saved) or (expected and saved != expected):
            raise tw.StopScan("account_mismatch")
        return saved
    if not enroll:
        if expected:
            return expected
        raise tw.StopScan("enrollment_required")
    page = ctx.new_page()
    try:
        page.goto(dom.URLS["payments"], wait_until="domcontentloaded", timeout=35000)
        for _ in range(20):
            page.wait_for_timeout(500)
            if not dom.allowed(page.url, "payments"):
                raise tw.StopScan("login_required")
            emails = page.evaluate(dom.IDENTITY)
            if len(emails) == 1:
                found = digest(emails[0].strip().lower())
                if expected and found != expected:
                    raise tw.StopScan("account_mismatch")
                tw.guard(page, "payments", date.today().year, found)
                atomic(pin, lambda f, value=found: f.write(value))
                return found
        raise tw.StopScan("account_unverified")
    finally:
        page.close()


def collect(source, batches, year, account, checkpoint, on_page=None):
    records = {}
    report = {
        "status": "complete",
        "pages": 0,
        "rejected": 0,
        "repeated": 0,
        "records": 0,
    }
    try:
        for batch in batches:
            report["pages"] += 1
            occurrence = Counter()
            for raw in batch:
                try:
                    row = parse_row(raw, source, year, account)
                except (KeyError, ValueError, TypeError):
                    report["rejected"] += 1
                    continue
                if row is None:
                    continue
                key = row["key"]
                occurrence[key] += 1
                if not row["_stable"] and occurrence[key] > 1:
                    key = row["key"] = digest(f"{key}:{occurrence[key]}")
                    row["review"] = "ambiguous_repeat"
                if key in records:
                    if not row["_stable"]:
                        # A virtual list may contain two purchases with identical labels.
                        records[key]["review"] = "ambiguous_repeat"
                        report["status"] = "identity_unverified"
                    elif records[key] != row:
                        report["status"] = "conflicting_reference"
                    report["repeated"] += 1
                else:
                    records[key] = row
            report["records"] = len(records)
            checkpoint(list(records.values()))
            if on_page:
                on_page(report)
        if not report["pages"]:
            report["status"] = "unverified_empty"
        elif report["rejected"] and report["status"] == "complete":
            report["status"] = "parse_incomplete"
    except tw.StopScan as exc:
        report["status"] = str(exc)
    except Exception:  # noqa: BLE001 - never emit private browser diagnostics
        report["status"] = "scan_interrupted"
    return list(records.values()), report


def export(path, records):
    def write(f):
        f.write("\ufeff")
        writer = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        for row in reconcile(records):
            if row["description"].lstrip().startswith(("=", "+", "-", "@")):
                row["description"] = "'" + row["description"]
            writer.writerow(row)

    atomic(path, write)


def scan(ctx, root, args, account, progress=None):
    folder = root / "docs" / account[:16] / str(args.year)
    selected = list(dom.URLS) if args.source == "all" else [args.source]
    reports, all_rows = {}, []
    for source in selected:
        partial = folder / f"{source}.partial.csv"
        if progress:
            progress.page(source, {})
        rows, status = collect(
            source,
            tw.pages(ctx, source, args.year, account, args.max_pages),
            args.year,
            account,
            lambda items, path=partial: export(path, items),
            (lambda report, name=source: progress.page(name, report))
            if progress
            else None,
        )
        reports[source] = status
        all_rows.extend(rows)
        if status["status"] == "complete":
            export(folder / f"{source}.csv", rows)
            partial.unlink(missing_ok=True)
        if progress:
            progress.source(source, status)
        if status["status"] in {"rate_limited", "login_required", "account_unverified"}:
            break
    for name in selected:
        reports.setdefault(name, {"status": "not_scanned"})
    complete = all(r["status"] == "complete" for r in reports.values())
    if args.source == "all":
        partial = folder / "evidence.partial.csv"
        if complete:
            export(folder / "evidence.csv", all_rows)
            partial.unlink(missing_ok=True)
        elif all_rows:
            export(partial, all_rows)
    result = {
        "schema": "cotutorial.google-scan/v1",
        "year": args.year,
        "status": "complete" if complete else "partial",
        "sources": reports,
        "directory": str(folder),
    }
    atomic(
        folder / f"{args.source}.status.json", lambda f: json.dump(result, f, indent=2)
    )
    return result


def run(args):
    from .scan_progress import ScanProgress, read_status

    if args.status is not None:
        snapshot = read_status(args.status)
        print(json.dumps(snapshot, ensure_ascii=False))
        return 0 if snapshot["overall_status"] == "completed" else 2
    progress = None
    if args.year is None:
        args.year = date.today().year
    try:
        if not 2000 <= args.year <= 2099 or not 1 <= args.max_pages <= 1000:
            raise tw.StopScan("invalid_range")
        progress = ScanProgress(args)
        if args.login:
            tw.login(args.vm)
            result = {
                "status": "awaiting_human",
                "action": "sign_in_then_close_twinerd_chrome",
            }
        else:
            with tw.browser(args.vm) as ctx:
                root = tw.profile(args.vm).parent
                account = identity(ctx, root, args.enroll)
                result = scan(ctx, root, args, account, progress)
    except tw.StopScan as exc:
        result = {"status": "blocked", "reason": str(exc)}
    except Exception:  # noqa: BLE001 - never emit private browser diagnostics
        result = {"status": "blocked", "reason": "browser_or_storage_unavailable"}
    if progress:
        result["run_id"] = progress.run_id
        try:
            progress.finish(result)
            result["guide"] = str(progress.guide)
            result["overall_status"] = read_status(progress.run_id)["overall_status"]
        except (OSError, ValueError):
            result["progress_error"] = "snapshot_unavailable"
    print(json.dumps(result, ensure_ascii=False))
    return (
        0
        if result.get("overall_status") == "completed"
        and result["status"] == "complete"
        else 2
    )
