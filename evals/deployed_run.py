"""Check a finished run of the image (the deployed tier, docs/test-strategy.md section 5).

    uv run python -m evals.deployed_run runs/<run name> --state <the service's state file> --alerts 52

Run it once the container has stopped. On the holdout the assessors hold the state file: leave `--state` out, and what
needs it is told as not checked. The exit code is 0 when nothing failed, 1 when a check failed and 2 for a folder that
is not a run.
"""

import argparse
import asyncio
import sqlite3
import statistics
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from repo_checks.secret_scan import scan_folder

from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import RunInfo, RunState, Step, TraceEntry
from aml_agent.observability.summary import summarize
from evals import audit_match
from evals.report import QUEUE_MINUTES, traces_of

NOT_A_RUN = 2


class Outcome(StrEnum):
    PASSED = "PASS"
    FAILED = "FAIL"
    NOT_CHECKED = "NOT CHECKED"


@dataclass(frozen=True)
class Check:
    name: str
    outcome: Outcome
    detail: str


def _check(name: str, passed: bool, detail: str) -> Check:
    return Check(name, Outcome.PASSED if passed else Outcome.FAILED, detail)


# ---------- what the run left behind ----------
def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def run_record(folder: Path) -> RunInfo:
    with closing(_read_only(folder / "journal.sqlite")) as database:
        return RunInfo.model_validate_json(database.execute("SELECT info FROM run").fetchone()[0])


async def _run_state(folder: Path) -> RunState:
    async with open_journal(folder / "journal.sqlite", clock=SystemClock()) as journal:
        return await journal.run_state()


# ---------- the checks ----------
def check_run(
    folder: Path, *, state: Path | None = None, alerts: int | None = None, minutes: float = QUEUE_MINUTES
) -> list[Check]:
    """`alerts` is the size of the queue, when it is known. Without it only the alerts the run saw are counted."""
    run = asyncio.run(_run_state(folder))
    traces = traces_of(folder)
    keys = scan_folder(folder)
    digest = run_record(folder).image_digest
    return [
        _check("image digest", digest is not None, digest or "the run record names no image"),
        _drafts(run, state, alerts),
        _finished(run),
        _queue_time(run, minutes),
        _live_calls([entry for entries in traces.values() for entry in entries if entry.prompt_id]),
        _audit(folder, state),
        _check("no key in the folder", not keys, "; ".join(keys) or "no key pattern found"),
    ]


def _drafts(run: RunState, state: Path | None, alerts: int | None) -> Check:
    """Every alert has one review, and it is pending. The service's own table decides when we hold it."""
    seen = {alert.alert_id for alert in run.alerts}
    pending = sorted(alert.alert_id for alert in run.alerts if alert.receipt_confirmed is not None)
    source = "by our receipts"
    if state is not None:
        with closing(_read_only(state)) as database:
            rows = database.execute("SELECT alert_id, status FROM reviews").fetchall()
        # A review that was decided, or a second one for an alert, makes this list differ from the alerts seen.
        pending = sorted(alert_id if status == "pending" else f"{alert_id} {status}" for alert_id, status in rows)
        source = "in the service"
    expected = len(seen) if alerts is None else alerts
    passed = bool(seen) and pending == sorted(seen) and len(seen) == expected
    return _check("drafts pending", passed, f"{len(pending)} reviews {source}, {len(seen)} alerts seen of {expected}")


def _finished(run: RunState) -> Check:
    """An alert that failed twice or met the deadline has a pending draft too, but it never saved the draft step."""
    unfinished = [alert.alert_id for alert in run.alerts if alert.last_step is not Step.DRAFT]
    detail = f"{len(run.alerts) - len(unfinished)} of {len(run.alerts)} alerts were investigated to the end"
    return _check("alerts finished", not unfinished, ". Not: ".join([detail, *filter(None, [", ".join(unfinished)])]))


def _queue_time(run: RunState, limit: float) -> Check:
    ends = [alert.receipt_confirmed for alert in run.alerts if alert.receipt_confirmed is not None]
    if not ends:
        return _check("queue time", False, "no draft has a confirmed receipt")
    taken = (max(ends) - min(alert.first_seen for alert in run.alerts)).total_seconds() / 60
    return _check("queue time", taken <= limit, f"{taken:.1f} minutes, and the limit is {limit:g}")


def _live_calls(calls: Sequence[TraceEntry]) -> Check:
    """The models are named, because a stand-in's answer is not marked as replayed either."""
    replayed = sum(call.replayed is True for call in calls)
    models = sorted({call.model for call in calls if call.model})
    detail = f"{len(calls)} calls, {replayed} of them replayed, answered by {', '.join(models) or 'no model'}"
    return _check("live model calls", bool(models) and not replayed, detail)


def _audit(folder: Path, state: Path | None) -> Check:
    if state is None:
        return Check("audit match", Outcome.NOT_CHECKED, "it needs the service's state file")
    found = audit_match.compare(folder, state)
    detail = f"{found.paired} calls paired, {len(found.unmatched)} not in our trace, {len(found.forbidden)} forbidden"
    return _check("audit match", found.ok, detail)


# ---------- the measured inputs of the value case (plan section 12.3) ----------
def measures(folder: Path) -> list[str]:
    run = asyncio.run(_run_state(folder))
    totals = [summarize(entries) for entries in traces_of(folder).values()]
    worked = [
        (alert.receipt_confirmed - alert.started).total_seconds() / 60
        for alert in run.alerts
        if alert.started is not None and alert.receipt_confirmed is not None
    ]
    calls, answered = sum(item.model_calls for item in totals), sum(item.answered_calls for item in totals)
    lines = []
    if worked:
        lines.append(f"Minutes an alert: {statistics.median(worked):.1f} median, {max(worked):.1f} longest")
    if totals:
        cost = float(sum(item.cost_usd for item in totals)) / len(totals)
        unpriced = sum(item.unpriced_calls for item in totals)
        lines.append(
            f"Model cost an alert: USD {cost:.2f} on average, with {unpriced} of {calls} calls of unknown cost"
        )
    if answered:
        share = sum(item.fallback_calls for item in totals) / answered
        lines.append(f"Calls answered by the fallback: {share:.0%}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.deployed_run", description="Check a finished run folder.")
    parser.add_argument("run_folder", type=Path, help="runs/<run name>")
    parser.add_argument("--state", type=Path, help="the service's SQLite state file, when we hold it")
    parser.add_argument("--alerts", type=int, help="how many alerts the queue holds")
    args = parser.parse_args(argv)
    if not (args.run_folder / "journal.sqlite").is_file():
        print(f"{args.run_folder} is not a run folder: it has no journal.sqlite", file=sys.stderr)
        return NOT_A_RUN
    if args.state is not None and not args.state.is_file():
        print(f"{args.state} does not exist", file=sys.stderr)
        return NOT_A_RUN
    checks = check_run(args.run_folder, state=args.state, alerts=args.alerts)
    for item in checks:
        print(f"{item.outcome:12}{item.name}: {item.detail}")
    print("\n".join(measures(args.run_folder)))
    return 1 if any(item.outcome is Outcome.FAILED for item in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
