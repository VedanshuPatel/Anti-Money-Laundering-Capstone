"""Serve the fixtures with the kit's service, run the whole agent on them and score it with the kit's checker."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tests.evals._kit_service import free_port, kit_service

from aml_agent.ports import ModelClient
from evals import build_half
from evals.fixtures.book import Book, Fixture
from evals.fixtures.failures import add_failures
from evals.fixtures.faults import Fault, FaultyTransport
from evals.fixtures.parties import add_parties
from evals.fixtures.tracing import add_tracing


def fixture_book() -> Book:
    """Every fixture, and the cases that wait for a decision."""
    book = Book()
    add_tracing(book)
    add_parties(book)
    add_failures(book)
    book.hold("P-03", "The review is dated before 2025", "OP-49")
    book.hold("P-06", "A threshold in the policy text has changed", "OP-34")
    book.hold("U-03c", "A funnel account that also has ordinary business receipts", "OP-39")
    return book


@dataclass(frozen=True)
class Result:
    """What the kit's checker says of one alert. `wrong` has the expected and the given value of each failed check."""

    fixture: Fixture
    passed: bool
    wrong: tuple[str, ...]


def write_world(book: Book, folder: Path) -> Path:
    data = folder / "world"
    data.mkdir(parents=True)
    (data / "dataset.json").write_text(json.dumps(book.world.build(), ensure_ascii=False), encoding="utf-8")
    return data


async def run_fixtures(book: Book, fixtures: Sequence[Fixture], *, model: ModelClient, folder: Path) -> list[Result]:
    """Work these alerts and score them. The world and every output stay in `folder`."""
    data = write_world(book, folder)
    with kit_service(data, folder / "service.sqlite", free_port()) as url:
        settings = build_half.settings_for(folder.name, url, [item.alert_id for item in fixtures], 4)
        faults = FaultyTransport(fault for item in fixtures for fault in item.faults)
        await build_half.work(settings, model=model, runs=folder.parent, transport=faults)
    return [_with_missed(result, faults.missed(result.fixture.faults)) for result in score(data, fixtures, folder)]


def _with_missed(result: Result, missed: Sequence[Fault]) -> Result:
    if not missed:
        return result
    never = tuple(f"the failure never happened: {fault.kind} on {fault.method} {fault.path}" for fault in missed)
    return replace(result, passed=False, wrong=(*result.wrong, *never))


def score(data: Path, fixtures: Sequence[Fixture], folder: Path) -> list[Result]:
    """The unmodified checker's result for each alert in `folder`'s submissions."""
    build_half.check_submissions(folder, data, {item.alert_id: item.label for item in fixtures}, quiet=True)
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    entries = json.loads((folder / "submissions.json").read_text(encoding="utf-8"))
    given = {entry["alert_id"]: entry for entry in entries}
    scored = {alert["alert_id"]: alert for alert in report["per_alert"]}
    return [_result(item, scored[item.alert_id], given.get(item.alert_id)) for item in fixtures]


def _result(fixture: Fixture, alert: dict[str, Any], entry: dict[str, Any] | None) -> Result:
    if entry is None:
        return Result(fixture, False, ("no entry",))
    failed = [name for name, passed in alert["checks"].items() if not passed]
    wrong = [
        f"{name}: expected {fixture.label[name]}, got {entry[name]}" if name in fixture.label else name
        for name in failed
    ]
    return Result(fixture, alert["passed"], tuple(wrong))
