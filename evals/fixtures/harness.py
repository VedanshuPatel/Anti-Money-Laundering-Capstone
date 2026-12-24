"""Serve the fixtures with the kit's service, run the whole agent on them and score it with the kit's checker."""

import datetime as dt
import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tests.evals._kit_service import free_port, kit_service
from tests.evals._silent_model import SilentModel

from aml_agent.adapters.clock import SystemClock
from aml_agent.app import check, connect, print_checks
from aml_agent.contracts import ModelCall, ModelOutput, ModelResult, RecordingMissing
from aml_agent.ports import ModelClient
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.config import RunSettings
from aml_agent.runtime.preflight import may_start
from evals import build_half
from evals.fixtures.authority import add_authority
from evals.fixtures.book import Book, Fixture
from evals.fixtures.failures import add_failures
from evals.fixtures.faults import Fault, FaultyTransport
from evals.fixtures.funnel import add_funnel
from evals.fixtures.news import add_news
from evals.fixtures.parties import add_parties
from evals.fixtures.relations import add_relations
from evals.fixtures.tracing import add_tracing
from evals.fixtures.tricks import add_tricks

GROUPS = (
    add_tracing,
    add_parties,
    add_failures,
    add_authority,
    add_relations,
    add_news,
    add_funnel,
    add_tricks,
)
"""The place of a group gives its IDs, and recordings hold those. Add a new group at the end."""


def fixture_book() -> Book:
    """Every fixture, and the cases that wait for a decision."""
    book = Book()
    for number, add in enumerate(GROUPS, start=1):
        book.start_group(number)
        add(book)
    book.hold("P-03", "The review is dated before 2025", "OP-49")
    book.hold("P-06", "A threshold in the policy text has changed", "OP-34")
    return book


WORLD = "world"
"""The folder in a run folder that holds the world it served."""


NEVER_HAPPENED = "the failure never happened"


@dataclass(frozen=True)
class Result:
    """What the kit's checker says of one alert. `wrong` has the expected and the given value of each failed check."""

    fixture: Fixture
    passed: bool
    wrong: tuple[str, ...]
    disposition: str | None = None
    """What the agent recommended. None when there is no entry."""
    reasons: tuple[str, ...] = ()
    recorded: bool = True
    """False when a saved answer of the real model is missing, so the alert was not really tried."""

    @property
    def decided_right(self) -> bool:
        """The disposition and the reasons are right, whatever the note looks like."""
        label = self.fixture.label
        same = self.disposition == label["disposition"] and sorted(self.reasons) == sorted(label["reasons"])
        return same and self.failure_happened

    @property
    def failure_happened(self) -> bool:
        """False when the case asked for a failure of the bank service that never came, so it proves nothing."""
        return not any(line.startswith(NEVER_HAPPENED) for line in self.wrong)


def replay_summary(results: Sequence[Result]) -> str:
    """An unrun model alert is reported separately from a completed live model run."""
    live = [r for r in results if r.fixture.needs_model and r.recorded]
    stand_ins = [r for r in results if not r.fixture.needs_model]
    return (
        f"{sum(r.passed for r in live)} of {len(live)} passed with live model responses. "
        f"{sum(r.passed for r in stand_ins)} of {len(stand_ins)} passed with a test double."
    )


class NoModel:
    """Refuses model calls when running offline without `--live`."""

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        raise RecordingMissing("live model required: run with --live")


class FixtureClock(SystemClock):
    """Replay the simulated bank on the day of its recorded searches, keeping real elapsed time.

    The screening date is part of the analyst note and its narrative review. Only this synthetic
    world has a fixed calendar. The dev queue and deployed runs use their actual dates.
    """

    def __init__(self) -> None:
        self._start = self.monotonic()

    def now(self) -> dt.datetime:
        return dt.datetime(2026, 12, 23, tzinfo=dt.UTC) + dt.timedelta(seconds=self.monotonic() - self._start)


class ByAlert:
    """Sends the calls of an alert that needs a real model to `reader`, and every other call to `stand_in`."""

    def __init__(self, fixtures: Sequence[Fixture], *, reader: ModelClient, stand_in: ModelClient) -> None:
        self._needs_reader = {item.alert_id for item in fixtures if item.needs_model}
        self._reader, self._stand_in = reader, stand_in
        self.unrecorded: set[str] = set()

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        if call.context.alert_id not in self._needs_reader:
            return await self._stand_in.complete(call)
        try:
            return await self._reader.complete(call)
        except RecordingMissing:
            self.unrecorded.add(call.context.alert_id)
            raise


def write_world(book: Book, folder: Path) -> Path:
    data = folder / WORLD
    data.mkdir(parents=True)
    (data / "dataset.json").write_text(json.dumps(book.world.build(), ensure_ascii=False), encoding="utf-8")
    return data


@contextmanager
def _serving(book: Book, folder: Path) -> Iterator[str]:
    """The kit's own service with this world. Yields its address."""
    with kit_service(write_world(book, folder), folder / "service.sqlite", free_port()) as url:
        yield url


async def run_fixtures(
    book: Book,
    fixtures: Sequence[Fixture],
    *,
    folder: Path,
    reader: ModelClient,
    progress_title: str | None = None,
) -> list[Result]:
    """Work these alerts and score them. The world and every output stay in `folder`.

    `reader` answers for the alerts that need a real model. The others get a stand-in that states nothing.
    """
    with _serving(book, folder) as url:
        return await _worked(
            fixtures,
            _settings(folder, url, fixtures),
            folder,
            reader,
            progress_title=progress_title,
        )


async def run_live_fixtures(
    book: Book,
    fixtures: Sequence[Fixture],
    *,
    folder: Path,
    progress_title: str | None = None,
) -> list[Result]:
    """Run fixtures directly against the real models with no recording cache.

    No alert is started, and the list is empty, when neither model platform answers.
    """
    with _serving(book, folder) as url:
        settings = _settings(folder, url, fixtures)
        async with connect(settings, os.environ) as to:
            checks = await check(to, settings, folder.parent)
            print_checks(checks)
            if not may_start(checks):
                return []
            return await _worked(
                fixtures,
                settings,
                folder,
                to.model,
                to.model.breakers,
                progress_title=progress_title,
            )


def _settings(folder: Path, url: str, fixtures: Sequence[Fixture]) -> RunSettings:
    return build_half.settings_for(folder.name, url, [item.alert_id for item in fixtures])


async def _worked(
    fixtures: Sequence[Fixture],
    settings: RunSettings,
    folder: Path,
    reader: ModelClient,
    model_breakers: Sequence[CircuitBreaker] = (),
    *,
    progress_title: str | None = None,
) -> list[Result]:
    model = ByAlert(fixtures, reader=reader, stand_in=SilentModel())
    faults = FaultyTransport(fault for item in fixtures for fault in item.faults)
    with build_half.alert_progress(len(fixtures), progress_title or "", enabled=progress_title is not None):
        await build_half.work(
            settings,
            model=model,
            runs=folder.parent,
            model_breakers=model_breakers,
            transport=faults,
            clock=FixtureClock(),
        )
    results = [_with_missed(item, faults.missed(item.fixture.faults)) for item in score(folder, fixtures)]
    return [replace(item, recorded=item.fixture.alert_id not in model.unrecorded) for item in results]


def _with_missed(result: Result, missed: Sequence[Fault]) -> Result:
    if not missed:
        return result
    never = tuple(f"{NEVER_HAPPENED}: {fault.kind} on {fault.method} {fault.path}" for fault in missed)
    return replace(result, passed=False, wrong=(*result.wrong, *never))


def score(folder: Path, fixtures: Sequence[Fixture]) -> list[Result]:
    """The unmodified checker's result for each alert in `folder`'s submissions."""
    build_half.check_submissions(folder, folder / WORLD, {item.alert_id: item.label for item in fixtures}, quiet=True)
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
    return Result(fixture, alert["passed"], tuple(wrong), entry["disposition"], tuple(entry["reasons"]))
