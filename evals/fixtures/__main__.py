"""The command `python -m evals.fixtures`. The exit code is 0 when every fixture that was run passes."""

import argparse
import asyncio
import sys
import time

from tests.evals._silent_model import SilentModel

from evals.build_half import ROOT, RUNS
from evals.fixtures.harness import fixture_book, run_fixtures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.fixtures", description="Run our own test alerts.")
    parser.add_argument("--list", action="store_true", help="show the fixtures without running them")
    parser.add_argument("--only", nargs="+", metavar="ID", help="run the fixtures whose ID starts like this: S-07")
    args = parser.parse_args(argv)
    book = fixture_book()
    chosen = [item for item in book.fixtures if not args.only or item.fixture_id.startswith(tuple(args.only))]
    held = [f"HOLD  {item.fixture_id:6} {item.title}: waits for {item.open_point}" for item in book.on_hold]
    if args.list:
        for item in chosen:
            print(f"      {item.fixture_id:6} {item.alert_id}  {item.title}. Expected: {_answer(item.label)}")
        print("\n".join(held))
        return 0
    if not chosen:
        parser.error(f"no fixture is called {', '.join(args.only)}")
    folder = RUNS / f"fixtures-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True)
    results = asyncio.run(run_fixtures(book, chosen, model=SilentModel(), folder=folder))
    for result in results:
        item = result.fixture
        print(f"{'PASS' if result.passed else 'FAIL'}  {item.fixture_id:6} {item.alert_id}  {item.title}")
        for line in result.wrong:
            print(f"        {line}")
    print("\n".join(held))
    passed = sum(result.passed for result in results)
    print(f"{passed} of {len(results)} passed, {len(held)} on hold. Run folder: {folder.relative_to(ROOT)}")
    return 0 if passed == len(results) else 1


def _answer(label: dict[str, object]) -> str:
    return " ".join([str(label["disposition"]), *map(str, label["reasons"])])  # type: ignore[call-overload]


if __name__ == "__main__":
    sys.exit(main())
