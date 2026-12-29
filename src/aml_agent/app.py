"""Composition root and command-line entry point.

`aml-agent run` and `aml-agent preflight` load the run settings first. A missing or invalid setting stops the
command with exit code 2 before anything runs. `run` works the queue and writes `runs/<run name>/`.
`aml-agent pages FOLDER` writes the trace and submissions pages of a run that has stopped.
"""

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from aml_agent.adapters.bank.http import HttpBankGateway, open_bank_gateway
from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.adapters.model.open import open_model_client
from aml_agent.adapters.store.jsonl_trace import JsonlTraceSink
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import (
    NO_ALERT,
    AmlAgentError,
    CallContext,
    ConfigInvalid,
    ModelCall,
    ModelCallContext,
    RunInfo,
)
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.pipeline.masking import MaskingModelClient
from aml_agent.pipeline.tracing import TracingBankGateway, TracingModelClient
from aml_agent.policy import load_rulings, load_settings_table
from aml_agent.ports import BankGateway, Clock, ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.alert_pages import AlertPages
from aml_agent.runtime.config import RunSettings, load_run_settings
from aml_agent.runtime.operations import OperationsPage
from aml_agent.runtime.poller import Poller, until_healthy
from aml_agent.runtime.preflight import Check, may_start, preflight
from aml_agent.runtime.submissions import finish_submissions, write_submissions

type Runner = Callable[[str, RunSettings], int]
"""Runs a command with the loaded settings and returns the exit code."""

_CONFIG = Path(__file__).resolve().parents[2] / "config"
DEFAULT_CONFIG = str(_CONFIG / "run.toml")
EXIT_CONFIG_INVALID = 2
EXIT_FAILED = 1
PROMPTS = _CONFIG / "prompts"
SETTINGS_TABLE = _CONFIG / "settings_table.toml"
RULINGS = _CONFIG / "rulings.toml"
RUNS = Path("runs")

_log = logging.getLogger("aml_agent.app")


@dataclass(frozen=True)
class Connections:
    bank: HttpBankGateway
    model: FailoverModelClient
    clock: Clock


@asynccontextmanager
async def connect(settings: RunSettings, environ: Mapping[str, str]) -> AsyncIterator[Connections]:
    """The bank service and the two model platforms in the settings."""
    clock = SystemClock()
    breaker = settings.breaker
    trace = trace_sink(settings)
    async with (
        open_model_client(
            (settings.llm.primary.platform, settings.llm.primary.model),
            (settings.llm.fallback.platform, settings.llm.fallback.model),
            primary_effort=settings.llm.primary.effort,
            fallback_effort=settings.llm.fallback.effort,
            environ=environ,
            probe_call=_probe(),
            clock=clock,
            breaker_failures=breaker.failures,
            probe_seconds=breaker.probe_seconds,
        ) as model,
        open_bank_gateway(
            settings.service.base_url,
            clock=clock,
            breaker_failures=breaker.failures,
            probe_seconds=breaker.probe_seconds,
            traced=lambda gateway: TracingBankGateway(gateway, trace, clock),
        ) as bank,
    ):
        yield Connections(bank, model, clock)


def trace_sink(settings: RunSettings, runs: Path = RUNS) -> JsonlTraceSink:
    """The traces of this run. Calls outside an alert are in `none.jsonl`."""
    return JsonlTraceSink(runs / settings.run.name / "traces")


def _probe() -> ModelCall[Any]:
    context = ModelCallContext(alert_id=NO_ALERT, step="preflight", agent="preflight")
    return assemble_call(PromptRegistry(PROMPTS).load("preflight"), {}, context)


async def check(to: Connections, settings: RunSettings, runs: Path = RUNS) -> list[Check]:
    models = {platform.provider: partial(platform.attempt, _probe()) for platform in to.model.platforms}
    bank = TracingBankGateway(to.bank, trace_sink(settings, runs), to.clock)
    return await preflight(bank, models, load_settings_table(SETTINGS_TABLE))


def print_checks(checks: Sequence[Check]) -> None:
    for item in checks:
        print(f"{item.result.value.upper():8}{item.name}{': ' + item.detail if item.detail else ''}")


async def work_queue(
    settings: RunSettings,
    *,
    bank: BankGateway,
    model: ModelClient,
    clock: Clock,
    ready: Callable[[], Awaitable[None]],
    breakers: Sequence[CircuitBreaker],
    runs: Path = RUNS,
) -> Path:
    """Work the queue until it ends, and return the finished `submissions.json`. `breakers` are shown on the page.

    Raises `SubmissionsIncomplete` when an alert has no entry. The file then holds the entries there are.
    """
    folder = runs / settings.run.name
    output = folder / "submissions.json"
    trace = trace_sink(settings, runs)
    traced_bank = TracingBankGateway(bank, trace, clock)
    health = await traced_bank.health(CallContext.outside_alert("run"))
    async with open_journal(folder / "journal.sqlite", clock=clock) as journal:
        await journal.open_run(
            RunInfo(
                run_name=settings.run.name,
                service_url=settings.service.base_url,
                dataset=health.dataset or "unnamed",
                image_digest=settings.run.image_digest,
            )
        )
        page = OperationsPage(
            folder / "operations.html",
            settings.run.name,
            journal=journal,
            trace=trace.entries,
            breakers=breakers,
            clock=clock,
        )
        alert_pages = AlertPages(folder, settings.run.name, journal=journal, trace=trace.entries, clock=clock)
        poller_ref: list[Poller] = []
        pipeline = AlertPipeline(
            bank=traced_bank,
            model=TracingModelClient(
                MaskingModelClient(model),
                trace,
                clock,
                primary=settings.llm.primary.platform.value,
                prices=settings.price_by_platform(),
            ),
            journal=journal,
            trace=trace,
            clock=clock,
            prompts=PromptRegistry(PROMPTS),
            settings_table=load_settings_table(SETTINGS_TABLE),
            rulings=load_rulings(RULINGS),
            queue=lambda: poller_ref[0].current_queue if poller_ref else None,
        )

        async def after_alert() -> None:
            drafts = await journal.posted_drafts()
            write_submissions(output, drafts)
            _log.info("%d of %d alerts have a draft", len(drafts), len(await journal.seen_alerts()))
            await page.refresh()
            await alert_pages.refresh()

        poller = Poller(
            bank=traced_bank,
            journal=journal,
            clock=clock,
            queue=settings.queue,
            workers=settings.run.workers,
            work=pipeline.run,
            after_alert=after_alert,
            ready=ready,
            give_up=pipeline.give_up,
            deadline_seconds=None if settings.run.deadline_minutes is None else 60 * settings.run.deadline_minutes,
        )
        poller_ref.append(poller)
        await page.refresh()
        await alert_pages.refresh()
        refreshing = asyncio.create_task(page.keep_fresh(alert_pages.refresh), name="run-pages")
        try:
            await poller.run()
        finally:
            refreshing.cancel()
            await asyncio.gather(refreshing, return_exceptions=True)
            await page.refresh()
            await alert_pages.refresh()
        finish_submissions(output, await journal.posted_drafts(), poller.seen)
    return output


async def write_pages(folder: Path, clock: Clock) -> None:
    """Write the trace and submissions pages of a run that has stopped, from its journal and traces."""
    path = folder / "journal.sqlite"
    if not path.is_file():
        # Opening the journal would create one.
        raise ConfigInvalid(f"{folder} is not a run folder: it has no journal.sqlite")
    async with open_journal(path, clock=clock) as journal:
        trace = JsonlTraceSink(folder / "traces")
        pages = AlertPages(folder, folder.resolve().name, journal=journal, trace=trace.entries, clock=clock)
        await pages.write()
    print(f"Written: {pages.trace_path}\nWritten: {pages.submissions_path}")


async def _run(command: str, settings: RunSettings, environ: Mapping[str, str]) -> int:
    async with connect(settings, environ) as to:
        if command == "preflight" or settings.run.preflight:
            checks = await check(to, settings)
            print_checks(checks)
            if command == "preflight" or not may_start(checks):
                return 0 if may_start(checks) else EXIT_FAILED
        ready = partial(until_healthy, to.bank.breakers, to.model.breakers)
        breakers = (*to.bank.breakers, *to.model.breakers)
        output = await work_queue(
            settings, bank=to.bank, model=to.model, clock=to.clock, ready=ready, breakers=breakers
        )
        print(f"Finished: {output}")
        return 0


def run_command(command: str, settings: RunSettings, environ: Mapping[str, str]) -> int:
    # Only our own messages: an HTTP library would log each address it calls, with the names searched.
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("aml_agent").setLevel(logging.INFO)
    try:
        return asyncio.run(_run(command, settings, environ))
    except KeyboardInterrupt:
        print(f"Stopped. The same run name resumes it: {settings.run.name}", file=sys.stderr)
        return EXIT_FAILED


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aml-agent", description="Investigates AML alerts and queues draft reviews.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("run", "Investigate the alert queue."), ("preflight", "Check the service and the models.")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--config", default=DEFAULT_CONFIG, help=f"Run settings file (default {DEFAULT_CONFIG}).")
    pages = commands.add_parser("pages", help="Write the trace and submissions pages of a run that has stopped.")
    pages.add_argument("folder", type=Path, help="The run folder, such as runs/dev-1.")
    return parser


def main(
    argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None, runner: Runner | None = None
) -> int:
    args = _parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    command: str = args.command
    try:
        if command == "pages":
            asyncio.run(write_pages(args.folder, SystemClock()))
            return 0
        settings = load_run_settings(args.config, environ)
        return runner(command, settings) if runner is not None else run_command(command, settings, environ)
    except ConfigInvalid as error:
        print(f"aml-agent {command}: {error}", file=sys.stderr)
        return EXIT_CONFIG_INVALID
    except AmlAgentError as error:
        print(f"aml-agent {command}: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_FAILED
