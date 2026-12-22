"""The kit's unmodified service on a free port, our gateway to it, and the kit's checker."""

import json
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeClock
from tests.contract._docs import REPO_ROOT

DEV = REPO_ROOT / "data" / "dev"
BUILD_HALF = json.loads((REPO_ROOT / "evals" / "dev_split.json").read_text(encoding="utf-8"))["build"]
"""The only half the tests run. The other is for checkpoints (docs/test-strategy.md section 6)."""


def dev_labels():
    labels = json.loads((REPO_ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8"))
    return {alert_id: labels[alert_id] for alert_id in BUILD_HALF}


@asynccontextmanager
async def dev_bank(tmp_path):
    """Our own gateway to the kit serving the dev set. The clock is fake, so a retry never waits."""
    with kit_service(DEV, tmp_path / "state.sqlite", _free_port()) as base_url:
        async with open_bank_gateway(base_url, clock=FakeClock(), breaker_failures=5, probe_seconds=30) as bank:
            yield bank


def gates(entries, tmp_path):
    """The gates of the kit's checker, scored on the build half."""
    (tmp_path / "labels.json").write_text(json.dumps(dev_labels()), encoding="utf-8")
    (tmp_path / "submissions.json").write_text(json.dumps(entries), encoding="utf-8")
    command = [sys.executable, "tools/evaluate.py", "--data", str(DEV), "--labels", str(tmp_path / "labels.json")]
    command += ["--submission", str(tmp_path / "submissions.json"), "--report", str(tmp_path / "report.json")]
    subprocess.run(command, cwd=REPO_ROOT, check=False, capture_output=True)
    return json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["gates"]


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def kit_service(data: Path, state: Path, port: int):
    """Serve `data` with tools/runtime.py until the block ends. Yields the base URL."""
    command = [sys.executable, str(REPO_ROOT / "tools" / "runtime.py"), "serve"]
    command += ["--data", str(data), "--state", str(state), "--port", str(port)]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_until_up(process, base_url)
        yield base_url
    finally:
        process.terminate()
        process.wait(timeout=10)


def _wait_until_up(process, base_url):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"the kit service stopped with exit code {process.returncode}")
        try:
            urllib.request.urlopen(f"{base_url}/health", timeout=1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("the kit service did not start")
