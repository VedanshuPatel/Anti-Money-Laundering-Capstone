"""The command `python -m evals.fixtures`. The exit code is 0 when every fixture that was run passes."""

import argparse
import asyncio
import sys
import time
from collections.abc import Sequence

from evals import build_half
from evals.build_half import ROOT, RUNS
from evals.fixtures.book import Book, Fixture
from evals.fixtures.harness import (
    NoModel,
    Result,
    fixture_book,
    replay_summary,
    run_fixtures,
    run_live_fixtures,
)
from evals.fixtures.stability import RUNS_COMPARED, is_stable, save_stability


def select_fixtures(
    book: Book,
    *,
    only: Sequence[str] | None = None,
    list_only: bool = False,
    live: bool = False,
    stability: bool = False,
) -> list[Fixture]:
    """Select fixtures for the requested mode. Offline runs default to code-decided cases."""
    chosen = [item for item in book.fixtures if not only or item.fixture_id.startswith(tuple(only))]
    if list_only:
        return chosen
    if live or stability:
        return [item for item in chosen if item.needs_model]
    if only:
        return chosen
    return [item for item in chosen if not item.needs_model]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.fixtures", description="Run our own test alerts.")
    parser.add_argument("--list", action="store_true", help="show the fixtures without running them")
    parser.add_argument("--only", nargs="+", metavar="ID", help="run the fixtures whose ID starts like this: S-07")
    parser.add_argument("--live", action="store_true", help="call the real models directly with no cache")
    parser.add_argument(
        "--stability",
        action="store_true",
        help=f"ask the real models {RUNS_COMPARED} times and compare",
    )
    args = parser.parse_args(argv)
    book = fixture_book()
    chosen = select_fixtures(
        book,
        only=args.only,
        list_only=args.list,
        live=args.live,
        stability=args.stability,
    )
    held = [f"HOLD  {item.fixture_id:6} {item.title}: waits for {item.open_point}" for item in book.on_hold]
    if args.list:
        for item in chosen:
            print(f"      {item.fixture_id:6} {item.alert_id}  {item.title}. Expected: {_answer(item)}")
        print("\n".join(held))
        return 0
    if not chosen:
        parser.error("no fixture has that ID, or with --live and --stability none of them needs a real model")
    if args.stability:
        return _stability(book, chosen)
    folder = RUNS / f"fixtures-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True)
    if args.live:
        results = asyncio.run(run_live_fixtures(book, chosen, folder=folder, progress_title="Live Fixtures"))
        if not results:
            print("Nothing was run: a check before the run failed.")
            return 1
    else:
        results = asyncio.run(run_fixtures(book, chosen, folder=folder, reader=NoModel(), progress_title="Fixtures"))
    _show(results)
    if args.live:
        build_half.model_use(folder)
    else:
        print(replay_summary(results))
    skipped_model = (
        sum(item.needs_model for item in book.fixtures) if not (args.only or args.live or args.stability) else 0
    )
    print("\n".join(held))
    passed = sum(result.passed for result in results)
    missing = sum(not result.recorded for result in results)
    waiting = f", {missing} need --live" if missing else ""
    skipped = f", {skipped_model} model fixtures skipped (use --live)" if skipped_model else ""
    print(
        f"{passed} of {len(results)} passed{waiting}{skipped}, {len(held)} on hold. "
        f"Run folder: {folder.relative_to(ROOT)}"
    )
    return 0 if passed == len(results) else 1


def _stability(book: Book, chosen: Sequence[Fixture]) -> int:
    """Ask the real models for the same alerts again and again. A disposition that changes is a reading error."""
    given: dict[str, list[str | None]] = {item.fixture_id: [] for item in chosen}
    for number in range(1, RUNS_COMPARED + 1):
        folder = RUNS / f"stability-{time.strftime('%Y%m%d-%H%M%S')}"
        folder.mkdir(parents=True)
        results = asyncio.run(
            run_live_fixtures(book, chosen, folder=folder, progress_title=f"Stability {number}/{RUNS_COMPARED}")
        )
        if not results:
            print("Nothing was compared: a check before the run failed.")
            return 1
        for result in results:
            given[result.fixture.fixture_id].append(result.disposition)
        print(f"Run {number} of {RUNS_COMPARED} is done")
        build_half.model_use(folder)
    save_stability(given)
    for fixture_id, dispositions in given.items():
        print(f"{'SAME' if is_stable(dispositions) else 'CHANGED':8}{fixture_id:6} {', '.join(map(str, dispositions))}")
    return 0 if all(map(is_stable, given.values())) else 1


def _show(results: Sequence[Result]) -> None:
    for result in results:
        item = result.fixture
        status = "PASS" if result.passed else "FAIL" if result.recorded else "TODO"
        print(f"{status}  {item.fixture_id:6} {item.alert_id}  {item.title}")
        for line in result.wrong if result.recorded else ("requires a live model. Run it with --live",):
            print(f"        {line}")


def _answer(fixture: Fixture) -> str:
    return " ".join([fixture.label["disposition"], *fixture.label["reasons"]])


if __name__ == "__main__":
    sys.exit(main())
