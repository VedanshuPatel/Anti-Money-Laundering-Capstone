"""Run the whole agent on the dev build half and score it with the kit's checker (docs/test-strategy.md section 6).

    uv run --env-file .env python -m evals.build_half --live --alerts 10  real models, on the first 10 alerts

It serves the dev alerts with the kit's own service and works them with the code of `aml-agent run`, calling the real
models directly with no recording cache. Pass `--live` to run against the real models. The checkpoint half is not here.
The exit code is the checker's: 0 when every gate passes.
"""

import argparse
import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from functools import partial
from pathlib import Path

import httpx
from tests.evals._kit_service import BUILD_HALF, DEV, dev_labels, free_port, kit_service
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.clock import SystemClock
from aml_agent.app import Connections, check, connect, print_checks, trace_sink, work_queue
from aml_agent.pipeline.tracing import TracingBankGateway
from aml_agent.ports import Clock, ModelClient
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.config import RunSettings, load_run_settings
from aml_agent.runtime.poller import until_healthy
from aml_agent.runtime.preflight import may_start
from aml_agent.runtime.submissions import SubmissionsIncomplete

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"


def eval_settings(overrides: Mapping[str, str]) -> RunSettings:
    """Share worker and LLM settings without inheriting a service URL or queue filter from the shell."""
    environ = dict(overrides)
    for name, value in os.environ.items():
        if name == "AML_RUN__WORKERS" or name.startswith("AML_LLM__"):
            environ.setdefault(name, value)
    return load_run_settings(ROOT / "config" / "run.toml", environ)


def settings_for(name: str, url: str, alert_ids: list[str], workers: int | None = None) -> RunSettings:
    environ = {
        "AML_RUN__NAME": name,
        "AML_SERVICE__BASE_URL": url,
        "AML_QUEUE__STOP_WHEN_EMPTY": "true",
        "AML_QUEUE__POLL_SECONDS": "0.5",
        "AML_QUEUE__ONLY": json.dumps(alert_ids),
    }
    if workers is not None:
        environ["AML_RUN__WORKERS"] = str(workers)
    return eval_settings(environ)


async def run(
    settings: RunSettings,
    *,
    live: ModelClient,
    runs: Path,
    model_breakers: Sequence[CircuitBreaker] = (),
) -> None:
    """Work the alerts named in the settings directly against `live` with no recording cache."""
    await work(settings, model=live, runs=runs, model_breakers=model_breakers)


async def work(
    settings: RunSettings,
    *,
    model: ModelClient,
    runs: Path,
    model_breakers: Sequence[CircuitBreaker] = (),
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Clock | None = None,
) -> None:
    """The code of `aml-agent run` with this model. A missing entry is left for the checker to report.

    `transport` stands between our HTTP client and the bank service, so an eval can break answers.
    """
    clock, breaker = clock or SystemClock(), settings.breaker
    async with open_bank_gateway(
        settings.service.base_url,
        clock=clock,
        breaker_failures=breaker.failures,
        probe_seconds=breaker.probe_seconds,
        transport=transport,
        traced=lambda gateway: TracingBankGateway(gateway, trace_sink(settings, runs), clock),
    ) as bank:
        with contextlib.suppress(SubmissionsIncomplete):
            await work_queue(
                settings,
                bank=bank,
                model=model,
                clock=clock,
                ready=partial(until_healthy, bank.breakers, model_breakers),
                breakers=(*bank.breakers, *model_breakers),
                runs=runs,
            )


def score(folder: Path, alert_ids: list[str]) -> int:
    """The unmodified checker on these alerts. It prints its report and leaves the full one in the run folder."""
    labels = {alert_id: label for alert_id, label in dev_labels().items() if alert_id in alert_ids}
    return check_submissions(folder, DEV, labels)


def check_submissions(folder: Path, data: Path, labels: Mapping[str, object], *, quiet: bool = False) -> int:
    """Run the unmodified checker on `folder`'s submissions. It writes `labels.json` and `report.json` there."""
    (folder / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    command = [sys.executable, "tools/evaluate.py", "--data", str(data), "--labels", str(folder / "labels.json")]
    command += ["--submission", str(folder / "submissions.json"), "--report", str(folder / "report.json")]
    output = subprocess.DEVNULL if quiet else None
    return subprocess.run(command, cwd=ROOT, check=False, stdout=output).returncode


def explain(folder: Path) -> None:
    """What a person needs next: the wrong alerts, the alerts that failed and the model calls made."""
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    for alert in report.get("per_alert", []):
        if not alert["passed"]:
            failed = [name for name, passed in alert["checks"].items() if not passed]
            wrong = "no entry" if "submitted" in failed else ", ".join(failed)
            print(f"WRONG {alert['alert_id']}: {wrong}")
    model_use(folder)


def model_use(folder: Path) -> None:
    """The model calls of a run: how many, which failed, and the tokens the real models used."""
    entries = [
        json.loads(line)
        for path in sorted((folder / "traces").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    calls = [entry for entry in entries if entry["prompt_id"]]
    for entry in calls:
        if entry["error"]:
            print(f"ERROR {entry['alert_id']}: {entry['prompt_id']} {entry['error']}")
    sent = [entry for entry in calls if entry["replayed"] is False]
    print(f"Model calls: {len(calls)}, of which {len(sent)} went to a real model")
    for prompt_id, count in sorted(Counter(entry["prompt_id"] for entry in calls).items()):
        print(f"  {prompt_id}: {count}")
    used = [entry["usage"] for entry in sent if entry["usage"]]
    if used:
        print(f"Tokens: {sum(u['input_tokens'] for u in used)} in, {sum(u['output_tokens'] for u in used)} out")


@contextlib.contextmanager
def alert_progress(total: int, title: str, *, enabled: bool = True) -> Iterator[None]:
    """Show a tqdm bar advancing once per finished alert while redirecting logging around it."""
    if not enabled or total <= 0:
        yield
        return
    logger = logging.getLogger("aml_agent.app")
    level = logger.level
    with tqdm(total=total, desc=title, unit="alert", dynamic_ncols=True) as bar, logging_redirect_tqdm():
        # The queue emits this once per finished alert, even when no draft was submitted.
        def advance(record: logging.LogRecord) -> bool:
            if record.msg == "%d of %d alerts have a draft":
                bar.update()
                return False
            return True

        logger.setLevel(logging.INFO)
        logger.addFilter(advance)
        try:
            yield
        finally:
            logger.removeFilter(advance)
            logger.setLevel(level)


async def run_live(
    to: Connections,
    settings: RunSettings,
    *,
    runs: Path,
    progress_title: str | None = None,
) -> bool:
    """Run with the real models. It returns False, with no alert started, when a check before the run failed."""
    checks = await check(to, settings, runs)
    print_checks(checks)
    if not may_start(checks):
        return False
    total = len(settings.queue.only or ())
    with alert_progress(total, progress_title or "", enabled=progress_title is not None):
        await run(settings, live=to.model, runs=runs, model_breakers=to.model.breakers)
    return True


async def _run_live(settings: RunSettings, *, progress_title: str | None = None) -> bool:
    async with connect(settings, os.environ) as to:
        return await run_live(to, settings, runs=RUNS, progress_title=progress_title)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the agent on the dev build half and score it.")
    parser.add_argument("--live", action="store_true", help="call the real models directly with no cache")
    parser.add_argument("--alerts", type=int, default=len(BUILD_HALF), help="how many alerts, from the first")
    parser.add_argument("--workers", type=int, choices=range(1, 5))
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("pass --live to call the real models on the dev build half")
    alert_ids = BUILD_HALF[: args.alerts]
    name = f"build-half-{time.strftime('%Y%m%d-%H%M%S')}"
    folder = RUNS / name
    folder.mkdir(parents=True)
    with kit_service(DEV, folder / "service.sqlite", free_port()) as url:
        settings = settings_for(name, url, alert_ids, args.workers)
        if not asyncio.run(_run_live(settings, progress_title="Dev Build")):
            print("Nothing was run: a check before the run failed.")
            return 1
    code = score(folder, alert_ids)
    explain(folder)
    print(f"Run folder: {folder.relative_to(ROOT)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
