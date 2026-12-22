"""Composition root and command-line entry point.

`aml-agent run` and `aml-agent preflight` load the run settings first. A missing or invalid setting stops the
command with exit code 2 before anything runs. `run` is a stub until every agent it needs is built.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.model.open import open_model_client
from aml_agent.contracts import NO_ALERT, ConfigInvalid, ModelCallContext
from aml_agent.policy import load_settings_table
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.runtime.config import RunSettings, load_run_settings
from aml_agent.runtime.preflight import Check, may_start, preflight

type Runner = Callable[[str, RunSettings], int]
"""Runs a command with the loaded settings and returns the exit code."""

DEFAULT_CONFIG = "config/run.toml"
EXIT_CONFIG_INVALID = 2
EXIT_NOT_READY = 1
PROMPTS = Path("config/prompts")
SETTINGS_TABLE = Path("config/settings_table.toml")


async def check(settings: RunSettings, environ: Mapping[str, str]) -> list[Check]:
    """Preflight against the service and the two model platforms in the settings."""
    clock = SystemClock()
    table = load_settings_table(SETTINGS_TABLE)
    context = ModelCallContext(alert_id=NO_ALERT, step="preflight", agent="preflight")
    probe = assemble_call(PromptRegistry(PROMPTS).load("preflight"), {}, context)
    breaker = settings.breaker
    async with (
        open_model_client(
            (settings.llm.primary.platform, settings.llm.primary.model),
            (settings.llm.fallback.platform, settings.llm.fallback.model),
            environ=environ,
            probe_call=probe,
            clock=clock,
            breaker_failures=breaker.failures,
            probe_seconds=breaker.probe_seconds,
        ) as model,
        open_bank_gateway(
            settings.service.base_url,
            clock=clock,
            breaker_failures=breaker.failures,
            probe_seconds=breaker.probe_seconds,
        ) as bank,
    ):
        models = {platform.provider: partial(platform.attempt, probe) for platform in model.platforms}
        return await preflight(bank, models, table)


def run_command(command: str, settings: RunSettings, environ: Mapping[str, str]) -> int:
    if command == "run":
        missing = "Ownership, the policy review, the case writer and the reviewer are not built yet."
        print(f"aml-agent run: {missing}", file=sys.stderr)
        return EXIT_NOT_READY
    checks = asyncio.run(check(settings, environ))
    for item in checks:
        print(f"{item.result.value.upper():8}{item.name}{': ' + item.detail if item.detail else ''}")
    return 0 if may_start(checks) else EXIT_NOT_READY


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aml-agent", description="Investigates AML alerts and queues draft reviews.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("run", "Investigate the alert queue."), ("preflight", "Check the service and the models.")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--config", default=DEFAULT_CONFIG, help=f"Run settings file (default {DEFAULT_CONFIG}).")
    return parser


def main(
    argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None, runner: Runner | None = None
) -> int:
    args = _parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    command: str = args.command
    try:
        settings = load_run_settings(args.config, environ)
        return runner(command, settings) if runner is not None else run_command(command, settings, environ)
    except ConfigInvalid as error:
        print(f"aml-agent {command}: {error}", file=sys.stderr)
        return EXIT_CONFIG_INVALID
