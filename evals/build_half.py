"""Run the whole agent on the dev build half and score it with the kit's checker (docs/test-strategy.md section 6).

    uv run python -m evals.build_half                                      replay from local recordings, if present
    uv run --env-file .env python -m evals.build_half --record --alerts 10 real models, on the first 10 alerts

It serves the dev alerts with the kit's own service and works them with the code of `aml-agent run`. With `--record`,
a model call that has no local recording goes to the real model and its answer is saved locally in `evals/recordings/`
(gitignored). So does a call that repeats in one run, because the agent repeats a call when it refused the answer.
The checkpoint half is not here. The exit code is the checker's: 0 when every gate passes.
"""

import argparse
import asyncio
import contextlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path

import httpx
from tests.evals._kit_service import BUILD_HALF, DEV, dev_labels, free_port, kit_service

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.model.replay import ReplayModelClient, recording_key
from aml_agent.app import Connections, check, connect, print_checks, trace_sink, work_queue
from aml_agent.contracts import ModelCall, ModelOutput, ModelResult, RecordingMissing
from aml_agent.pipeline.tracing import TracingBankGateway
from aml_agent.ports import Clock, ModelClient
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.config import RunSettings, load_run_settings
from aml_agent.runtime.poller import until_healthy
from aml_agent.runtime.preflight import may_start
from aml_agent.runtime.submissions import SubmissionsIncomplete

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / "evals" / "recordings"
RUNS = ROOT / "runs"


class RecordMissing:
    """Answers from a recording when there is one. Otherwise it asks the real model and saves the answer.

    The agent sends the same input again when it refused the answer. A recording would give the refused answer each
    time, so a repeated input always goes to the real model and the new answer replaces the saved one.
    """

    def __init__(self, folder: Path, live: ModelClient) -> None:
        self._replay, self._record = ReplayModelClient(folder), ReplayModelClient(folder, record_from=live)
        self._asked: set[str] = set()

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        key = recording_key(call)
        if key in self._asked:
            return await self._record.complete(call)
        self._asked.add(key)
        try:
            return await self._replay.complete(call)
        except RecordingMissing:
            return await self._record.complete(call)


def eval_settings(overrides: Mapping[str, str]) -> RunSettings:
    """Share the run's worker setting without inheriting a service URL or queue from the shell."""
    environ = dict(overrides)
    if "AML_RUN__WORKERS" in os.environ:
        environ.setdefault("AML_RUN__WORKERS", os.environ["AML_RUN__WORKERS"])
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
    live: ModelClient | None,
    recordings: Path,
    runs: Path,
    model_breakers: Sequence[CircuitBreaker] = (),
) -> None:
    """Work the alerts named in the settings from recordings, or with `live` for the answers that have none."""
    model = ReplayModelClient(recordings) if live is None else RecordMissing(recordings, live)
    await work(settings, model=model, runs=runs, model_breakers=model_breakers)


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


async def record(to: Connections, settings: RunSettings, *, recordings: Path, runs: Path) -> bool:
    """Run with the real models. It returns False, with no alert started, when a check before the run failed."""
    checks = await check(to, settings, runs)
    print_checks(checks)
    if not may_start(checks):
        return False
    await run(settings, live=to.model, recordings=recordings, runs=runs, model_breakers=to.model.breakers)
    return True


async def _record(settings: RunSettings) -> bool:
    async with connect(settings, os.environ) as to:
        return await record(to, settings, recordings=RECORDINGS, runs=RUNS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the agent on the dev build half and score it.")
    parser.add_argument("--record", action="store_true", help="call the real models where no recording exists")
    parser.add_argument("--alerts", type=int, default=len(BUILD_HALF), help="how many alerts, from the first")
    parser.add_argument("--workers", type=int, choices=range(1, 5))
    args = parser.parse_args()
    alert_ids = BUILD_HALF[: args.alerts]
    name = f"build-half-{time.strftime('%Y%m%d-%H%M%S')}"
    folder = RUNS / name
    folder.mkdir(parents=True)
    with kit_service(DEV, folder / "service.sqlite", free_port()) as url:
        settings = settings_for(name, url, alert_ids, args.workers)
        if not args.record:
            asyncio.run(run(settings, live=None, recordings=RECORDINGS, runs=RUNS))
        elif not asyncio.run(_record(settings)):
            print("Nothing was recorded: a check before the run failed.")
            return 1
    code = score(folder, alert_ids)
    explain(folder)
    print(f"Run folder: {folder.relative_to(ROOT)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
