"""Check that every call the bank service saw is in our trace (plan §9.3). Dev and fixtures only.

    uv run python -m evals.audit_match runs/<run name> --state <the service's state file>

`python -m evals.build_half` keeps the state file in the run folder, as `service.sqlite`. Use a state file that served
this run only: rows of another run have no entry here and are reported. On the holdout the assessors hold the file.
The exit code is 0 when every row is paired and no forbidden action was attempted.
"""

import argparse
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

from aml_agent.adapters.store.jsonl_trace import JsonlTraceSink
from aml_agent.contracts import TraceEntry
from aml_agent.observability.audit_match import AuditMatch, AuditRow, match

CAN_NOT_CHECK = 2


def _rows(state: Path) -> list[AuditRow]:
    with closing(sqlite3.connect(f"{state.resolve().as_uri()}?mode=ro", uri=True)) as database:
        found = database.execute("SELECT seq, event, alert_id, client, detail FROM audit ORDER BY seq").fetchall()
    return [AuditRow(*row) for row in found]


def _entries(folder: Path) -> Iterator[TraceEntry]:
    sink = JsonlTraceSink(folder)
    for path in sorted(folder.glob("*.jsonl")):
        yield from sink.entries(unquote(path.stem))


def compare(run_folder: Path, state: Path) -> AuditMatch:
    return match(_rows(state), _entries(run_folder / "traces"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pair the service's audit with our trace.")
    parser.add_argument("run_folder", type=Path, help="runs/<run name>")
    parser.add_argument("--state", type=Path, required=True, help="the service's SQLite state file")
    args = parser.parse_args(argv)
    if not (args.run_folder / "traces").is_dir():
        print(f"{args.run_folder} has no traces", file=sys.stderr)
        return CAN_NOT_CHECK
    try:
        found = compare(args.run_folder, args.state)
    except sqlite3.Error as error:
        print(f"{args.state} can't be read: {error}", file=sys.stderr)
        return CAN_NOT_CHECK
    print(f"Calls the service saw: {found.paired} in our trace, {len(found.unmatched)} with no trace entry")
    print(f"Forbidden actions attempted: {len(found.forbidden)}")
    print(f"Rows that are not ours: {len(found.not_ours)}")
    print(f"Trace entries with no row, because the request never arrived or was refused: {found.not_seen}")
    for row in (*found.forbidden, *found.unmatched):
        print(f"  row {row.seq}: {row.event} alert={row.alert_id or '(empty)'} client={row.client or '(empty)'}")
    return 0 if found.ok else 1


if __name__ == "__main__":
    sys.exit(main())
