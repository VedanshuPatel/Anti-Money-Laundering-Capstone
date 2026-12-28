"""Check the local policy holdout bank offline, or run a paid Foundry or Bedrock evaluation explicitly."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anthropic import AsyncAnthropicFoundry
from pydantic import Field
from tests.evals._kit_service import free_port, kit_service

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.bedrock import BedrockModelClient, bedrock_runtime
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.adapters.model.platform import PlatformModelClient
from aml_agent.app import _probe
from aml_agent.contracts import CallContext, ConfigInvalid
from aml_agent.ports import Clock
from aml_agent.runtime.config import EffortLevel, LlmPlatform, LlmSettings, ModelChoice, RunSection, RunSettings
from evals import build_half as build

HOME = Path(__file__).resolve().parent
ROOT = HOME.parents[1]
SIZE = 30
MAX_WORKERS = 10
PLATFORMS = tuple(platform.value for platform in LlmPlatform)
EFFORTS = tuple(level.value for level in EffortLevel)


class HoldoutRun(RunSection):
    """Allow up to ten concurrent alerts only against the local holdout bank."""

    workers: int = Field(ge=1, le=MAX_WORKERS)


def result_folder(start: datetime) -> Path:
    """Keep holdout timings outside the dated run pattern used by evals.report.last_live_run."""
    return ROOT / "runs" / start.strftime("policy-holdout_%Y%m%dT%H%M%S_%f")


def write_run_info(folder: Path, start: datetime, model: str, workers: int, *, platform: str | None = None) -> None:
    record: dict[str, Any] = {
        "search_day_utc": start.astimezone(UTC).date().isoformat(),
        "model": model,
        "workers": workers,
    }
    if platform is not None:
        record["platform"] = platform
    with (folder / "run_info.json").open("x") as output:
        json.dump(record, output, indent=2)
        output.write("\n")


def options(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Pay for one live run on the entire queue")
    parser.add_argument("--workers", type=int, choices=range(1, MAX_WORKERS + 1), default=4)
    parser.add_argument(
        "--platform",
        choices=PLATFORMS,
        help="Override primary model platform (foundry or bedrock; requires --live)",
    )
    parser.add_argument(
        "--model",
        metavar="ID",
        help="Override primary model ID or deployment name (requires --live)",
    )
    parser.add_argument(
        "--effort",
        choices=EFFORTS,
        help="Override primary model default effort (requires --live)",
    )
    args = parser.parse_args(argv)
    if (args.platform or args.model or args.effort) and not args.live:
        parser.error("--platform, --model and --effort require --live")
    return args


def evaluation_settings(
    name: str,
    url: str,
    alerts: list[str],
    workers: int,
    *,
    platform: str | None = None,
    model: str | None = None,
    effort: str | None = None,
) -> RunSettings:
    settings = build.settings_for(name, url, alerts, workers=1)
    run = HoldoutRun(**settings.run.model_dump(exclude={"workers"}), workers=min(len(alerts), workers))
    primary = settings.llm.primary
    fallback = settings.llm.fallback
    if platform is not None:
        target = LlmPlatform(platform)
        if target != primary.platform:
            primary, fallback = fallback, primary
    if model is not None:
        primary = ModelChoice(platform=primary.platform, model=model, effort=primary.effort)
    if effort is not None:
        primary = ModelChoice(platform=primary.platform, model=primary.model, effort=EffortLevel(effort))
    llm = LlmSettings(primary=primary, fallback=fallback)
    return settings.model_copy(update={"run": run, "llm": llm})


def require_credentials(platform: LlmPlatform, environ: Mapping[str, str]) -> None:
    if platform == LlmPlatform.FOUNDRY:
        required = ("ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_API_KEY")
    else:
        required = ("AWS_REGION",)
    missing = [name for name in required if not environ.get(name, "").strip()]
    if missing:
        sys.exit(f"Live mode on {platform.value} requires {', '.join(missing)}.")


def capture_model_env() -> dict[str, str]:
    """Snapshot model env vars and remove Foundry secrets from os.environ before spawning the local bank."""
    model_env = dict(os.environ)
    os.environ.pop("ANTHROPIC_FOUNDRY_RESOURCE", None)
    os.environ.pop("ANTHROPIC_FOUNDRY_API_KEY", None)
    return model_env


def _default_foundry_factory(resource: str, api_key: str) -> AsyncAnthropicFoundry:
    return AsyncAnthropicFoundry(resource=resource, api_key=api_key)


@asynccontextmanager
async def open_primary_model(
    settings: RunSettings,
    environ: Mapping[str, str],
    *,
    clock: Clock | None = None,
    foundry_factory: Callable[[str, str], Any] = _default_foundry_factory,
    bedrock_factory: Callable[[str], Any] = bedrock_runtime,
) -> AsyncIterator[PlatformModelClient]:
    """Open only the configured primary platform client so single-model evals never fail over silently."""

    def variable(name: str) -> str:
        value = environ.get(name, "").strip()
        if not value:
            raise ConfigInvalid(f"the environment variable {name} is not set")
        return value

    shared: dict[str, Any] = {
        "probe_call": _probe(),
        "clock": clock or SystemClock(),
        "breaker_failures": settings.breaker.failures,
        "probe_seconds": settings.breaker.probe_seconds,
        "default_effort": settings.llm.primary.effort,
    }
    choice = settings.llm.primary
    async with AsyncExitStack() as stack:
        client: PlatformModelClient
        if choice.platform == LlmPlatform.FOUNDRY:
            sdk = foundry_factory(variable("ANTHROPIC_FOUNDRY_RESOURCE"), variable("ANTHROPIC_FOUNDRY_API_KEY"))
            stack.push_async_callback(sdk.close)
            client = FoundryModelClient(sdk, choice.model, **shared)
        elif choice.platform == LlmPlatform.BEDROCK:
            sdk = bedrock_factory(variable("AWS_REGION"))
            stack.callback(sdk.close)
            client = BedrockModelClient(sdk, choice.model, **shared)
        else:
            raise ConfigInvalid(f"unknown model platform {choice.platform}")
        stack.push_async_callback(client.breaker.aclose)
        yield client


async def evaluate(settings: RunSettings, environ: Mapping[str, str]) -> None:
    async with open_primary_model(settings, environ) as model:
        await build.run(
            settings,
            live=model,
            runs=build.RUNS,
            model_breakers=(model.breaker,),
        )


async def read_queue(url: str, expected: int = SIZE) -> list[str]:
    ctx = CallContext.outside_alert("holdout-check")
    async with open_bank_gateway(url, clock=FakeClock(), breaker_failures=5, probe_seconds=30) as bank:
        rows = await bank.list_alerts(ctx)
    ids = [row.alert_id for row in rows.alerts]
    if rows.invalid or len(ids) != expected or len(set(ids)) != expected:
        raise ValueError(f"Expected {expected} distinct, readable alerts.")
    return ids


def score(root: Path, run: Path) -> int:
    """The unmodified kit sees the full private key only after the agent has finished."""
    cmd = [
        sys.executable,
        str(ROOT / "tools/evaluate.py"),
        "--data",
        str(root / "data"),
        "--labels",
        str(root / "private/labels.json"),
        "--submission",
        str(run / "submissions.json"),
        "--report",
        str(run / "report.json"),
    ]
    return subprocess.run(cmd, cwd=ROOT, check=False).returncode


def preflight(run: Any = subprocess.run) -> None:
    """Validate the frozen cases, votes and answer key outside the process that runs the agent."""
    run(
        [sys.executable, "-m", "evals.policy_holdout.release"],
        cwd=ROOT,
        env={"PYTHONDONTWRITEBYTECODE": "1", "UV_NO_ENV_FILE": "1"},
        check=True,
    )


def offline() -> int:
    with (
        tempfile.TemporaryDirectory() as tmp,
        kit_service(HOME / "data", Path(tmp) / "test.sqlite", free_port()) as url,
    ):
        ids = asyncio.run(read_queue(url))
    print(f"Verified {len(ids)} API alerts.")
    print("No agent decisions, model calls or submissions were made.")
    return 0


def verify_release() -> None:
    try:
        preflight()
    except subprocess.CalledProcessError:
        raise SystemExit("Review verification failed. No alerts were run.") from None


def main(argv: list[str] | None = None) -> int:
    args = options(argv)
    verify_release()
    if not args.live:
        return offline()
    model_env = capture_model_env()
    return run_holdout(args, model_env)[1]


def run_holdout(args: argparse.Namespace, environ: Mapping[str, str]) -> tuple[Path, int]:
    clock = SystemClock()
    folder = result_folder(datetime.now(UTC))
    effort = getattr(args, "effort", None)
    probe_settings = evaluation_settings(
        folder.name,
        "http://127.0.0.1:1",
        ["probe"],
        args.workers,
        platform=args.platform,
        model=args.model,
        effort=effort,
    )
    require_credentials(probe_settings.llm.primary.platform, environ)
    folder.mkdir(mode=0o700, parents=True)
    with kit_service(HOME / "data", folder / "service.sqlite", free_port()) as url:
        ids = asyncio.run(read_queue(url))
        settings = evaluation_settings(
            folder.name, url, ids, args.workers, platform=args.platform, model=args.model, effort=effort
        )
        print(f"Policy holdout | live | {len(ids)} alerts | {args.workers} workers", flush=True)
        print(f"Run folder {folder.relative_to(ROOT)}", flush=True)
        effort_label = f" | effort={settings.llm.primary.effort.value}" if settings.llm.primary.effort else ""
        print(f"Model ({settings.llm.primary.platform.value}): {settings.llm.primary.model}{effort_label}", flush=True)
        write_run_info(
            folder,
            clock.now(),
            settings.llm.primary.model,
            args.workers,
            platform=settings.llm.primary.platform.value,
        )
        with build.alert_progress(len(ids), "Policy Holdout"):
            asyncio.run(evaluate(settings, environ))
    status = score(HOME, folder)
    if (folder / "report.json").exists():
        report = json.loads((folder / "report.json").read_text())
        print(f"Complete alerts {sum(a['passed'] for a in report.get('per_alert', []))}/{len(ids)}")
        build.model_use(folder)
        print(f"Report {folder.relative_to(ROOT)}/report.json")
    return folder, status


if __name__ == "__main__":
    sys.exit(main())
