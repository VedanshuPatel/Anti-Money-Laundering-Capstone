"""The command `python -m evals.fixtures`. The exit code is 0 when every fixture that was run passes."""

import argparse
import asyncio
import sys
import time
from collections.abc import Sequence

from aml_agent.adapters.model.replay import ReplayModelClient
from evals import build_half
from evals.build_half import RECORDINGS, ROOT, RUNS
from evals.fixtures.book import Fixture
from evals.fixtures.harness import Result, fixture_book, record_fixtures, run_fixtures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.fixtures", description="Run our own test alerts.")
    parser.add_argument("--list", action="store_true", help="show the fixtures without running them")
    parser.add_argument("--only", nargs="+", metavar="ID", help="run the fixtures whose ID starts like this: S-07")
    parser.add_argument("--record", action="store_true", help="ask the real models where no answer is saved")
    args = parser.parse_args(argv)
    book = fixture_book()
    chosen = [item for item in book.fixtures if not args.only or item.fixture_id.startswith(tuple(args.only))]
    if args.record:
        chosen = [item for item in chosen if item.needs_model]
    held = [f"HOLD  {item.fixture_id:6} {item.title}: waits for {item.open_point}" for item in book.on_hold]
    if args.list:
        for item in chosen:
            print(f"      {item.fixture_id:6} {item.alert_id}  {item.title}. Expected: {_answer(item)}")
        print("\n".join(held))
        return 0
    if not chosen:
        parser.error("no fixture has that ID, or with --record none of them needs a real model")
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
    print("\n".join(held))
    passed = sum(result.passed for result in results)
    missing = sum(not result.recorded for result in results)
    waiting = f", {missing} not recorded" if missing else ""
    print(f"{passed} of {len(results)} passed{waiting}, {len(held)} on hold. Run folder: {folder.relative_to(ROOT)}")
    return 0 if passed == len(results) else 1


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
