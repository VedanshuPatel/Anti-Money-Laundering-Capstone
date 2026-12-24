"""The command `python -m evals.fixtures`. The exit code is 0 when every fixture that was run passes."""

import argparse
import asyncio
import sys
import time
from collections.abc import Sequence

from aml_agent.adapters.model.replay import ReplayModelClient
from evals import build_half
from evals.build_half import RECORDINGS, ROOT, RUNS
from evals.fixtures.book import Book, Fixture
from evals.fixtures.harness import Result, fixture_book, record_fixtures, replay_summary, run_fixtures
from evals.fixtures.stability import RUNS_COMPARED, is_stable, save_stability


def select_fixtures(
    book: Book,
    *,
    only: Sequence[str] | None = None,
    list_only: bool = False,
    replay: bool = False,
    record: bool = False,
    stability: bool = False,
) -> list[Fixture]:
    """Select fixtures for the requested mode. Offline runs default to code-decided cases."""
    chosen = [item for item in book.fixtures if not only or item.fixture_id.startswith(tuple(only))]
    if list_only:
        return chosen
    if record or stability:
        return [item for item in chosen if item.needs_model]
    if replay or only:
        return chosen
    return [item for item in chosen if not item.needs_model]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.fixtures", description="Run our own test alerts.")
    parser.add_argument("--list", action="store_true", help="show the fixtures without running them")
    parser.add_argument("--only", nargs="+", metavar="ID", help="run the fixtures whose ID starts like this: S-07")
    parser.add_argument("--replay", action="store_true", help="include model fixtures using local recordings")
    parser.add_argument("--record", action="store_true", help="ask the real models where no local answer is saved")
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
        replay=args.replay,
        record=args.record,
        stability=args.stability,
    )
    held = [f"HOLD  {item.fixture_id:6} {item.title}: waits for {item.open_point}" for item in book.on_hold]
    if args.list:
        for item in chosen:
            print(f"      {item.fixture_id:6} {item.alert_id}  {item.title}. Expected: {_answer(item)}")
        print("\n".join(held))
        return 0
    if not chosen:
        parser.error("no fixture has that ID, or with --record and --stability none of them needs a real model")
    if args.stability:
        return _stability(book, chosen)
    folder = RUNS / f"fixtures-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True)
    if args.record:
        results = asyncio.run(record_fixtures(book, chosen, folder=folder, recordings=RECORDINGS))
        if not results:
            print("Nothing was recorded: a check before the run failed.")
            return 1
    else:
        results = asyncio.run(run_fixtures(book, chosen, folder=folder, reader=ReplayModelClient(RECORDINGS)))
    _show(results)
    if args.record:
        build_half.model_use(folder)
    else:
        print(replay_summary(results))
    skipped_model = (
        sum(item.needs_model for item in book.fixtures)
        if not (args.only or args.replay or args.record or args.stability)
        else 0
    )
    print("\n".join(held))
    passed = sum(result.passed for result in results)
    missing = sum(not result.recorded for result in results)
    waiting = f", {missing} not recorded" if missing else ""
    skipped = f", {skipped_model} model fixtures skipped (use --record or --replay)" if skipped_model else ""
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
        results = asyncio.run(record_fixtures(book, chosen, folder=folder, recordings=None))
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
        for line in result.wrong if result.recorded else ("no saved answer of the real model. Run it with --record",):
            print(f"        {line}")


def _answer(fixture: Fixture) -> str:
    return " ".join([fixture.label["disposition"], *fixture.label["reasons"]])


if __name__ == "__main__":
    sys.exit(main())
