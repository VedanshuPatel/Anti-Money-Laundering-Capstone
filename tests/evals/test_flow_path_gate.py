"""Flow on the dev build half: read through the kit's API, scored by the kit's checker (BP-04).

Only the build half is run. The checkpoint half is for checkpoints (docs/test-strategy.md section 6).
"""

import json
import socket
import subprocess
import sys

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.agents import flow
from aml_agent.contracts import CallContext
from aml_agent.graph import CaseGraph
from tests.contract._docs import REPO_ROOT
from tests.evals._kit_service import LedgerOverHttp, kit_service
from tests.unit.agents._flow_worlds import EDITION_2025, EDITION_2026

DEV = REPO_ROOT / "data" / "dev"
BUILD_HALF = json.loads((REPO_ROOT / "evals" / "dev_split.json").read_text(encoding="utf-8"))["build"]
FIRST_DAY_OF_2026_EDITION = "2026-07-01"

pytestmark = [pytest.mark.eval, pytest.mark.slow]


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def _flow_path(bank, alert_id):
    alert = await bank.get_alert(CallContext(alert_id=alert_id, component="flow"), alert_id)
    edition = EDITION_2026 if alert.review_date.isoformat() >= FIRST_DAY_OF_2026_EDITION else EDITION_2025
    findings = await flow.run(alert, edition, CaseGraph(alert_id), bank=bank, clock=FakeClock())
    return {"alert_id": alert_id, "flow_path": list(findings.path)}


async def test_flow_path_gate_passes_on_the_dev_build_half(tmp_path):
    labels = json.loads((REPO_ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8"))
    (tmp_path / "labels.json").write_text(json.dumps({key: labels[key] for key in BUILD_HALF}), encoding="utf-8")
    with kit_service(DEV, tmp_path / "state.sqlite", _free_port()) as base_url:
        bank = LedgerOverHttp(base_url)
        entries = [await _flow_path(bank, alert_id) for alert_id in BUILD_HALF]
    (tmp_path / "submissions.json").write_text(json.dumps(entries), encoding="utf-8")

    command = [sys.executable, "tools/evaluate.py", "--data", str(DEV), "--labels", str(tmp_path / "labels.json")]
    command += ["--submission", str(tmp_path / "submissions.json"), "--report", str(tmp_path / "report.json")]
    subprocess.run(command, cwd=REPO_ROOT, check=False, capture_output=True)

    gate = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["gates"]["flow_path_accuracy"]
    assert gate["passed"], gate
