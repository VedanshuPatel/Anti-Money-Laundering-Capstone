"""Composition root and command-line entry point.

`aml-agent run` and `aml-agent preflight` load the run settings first. A missing or invalid setting stops the
command with exit code 2 before anything runs. Both commands are stubs until their tickets wire them.
"""

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from aml_agent.contracts import ConfigInvalid
from aml_agent.runtime.config import RunSettings, load_run_settings

type Runner = Callable[[str, RunSettings], int]
"""Runs a command with the loaded settings and returns the exit code."""

DEFAULT_CONFIG = "config/run.toml"
EXIT_CONFIG_INVALID = 2
EXIT_NOT_BUILT = 1


def not_built(command: str, settings: RunSettings) -> int:
    print(f"aml-agent {command}: not built yet.", file=sys.stderr)
    return EXIT_NOT_BUILT


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aml-agent", description="Investigates AML alerts and queues draft reviews.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("run", "Investigate the alert queue."), ("preflight", "Check the service and the models.")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--config", default=DEFAULT_CONFIG, help=f"Run settings file (default {DEFAULT_CONFIG}).")
    return parser


def main(
    argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None, runner: Runner = not_built
) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_run_settings(args.config, os.environ if environ is None else environ)
    except ConfigInvalid as error:
        print(f"aml-agent {args.command}: {error}", file=sys.stderr)
        return EXIT_CONFIG_INVALID
    command: str = args.command
    return runner(command, settings)
