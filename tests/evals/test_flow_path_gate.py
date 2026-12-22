"""Flow on the dev build half: read through the kit's API, scored by the kit's checker (BP-04)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.agents import flow
from aml_agent.contracts import CallContext
from aml_agent.graph import CaseGraph
from tests.evals._kit_service import BUILD_HALF, dev_bank, gates
from tests.unit.agents._flow_worlds import EDITION_2025, EDITION_2026

FIRST_DAY_OF_2026_EDITION = "2026-07-01"

pytestmark = [pytest.mark.eval, pytest.mark.slow]


async def _flow_path(bank, alert_id):
    alert = await bank.get_alert(CallContext(alert_id=alert_id, component="flow"), alert_id)
    edition = EDITION_2026 if alert.review_date.isoformat() >= FIRST_DAY_OF_2026_EDITION else EDITION_2025
    findings = await flow.run(alert, edition, CaseGraph(alert_id), bank=bank, clock=FakeClock())
    return {"alert_id": alert_id, "flow_path": list(findings.path)}


async def test_flow_path_gate_passes_on_the_dev_build_half(tmp_path):
    async with dev_bank(tmp_path) as bank:
        entries = [await _flow_path(bank, alert_id) for alert_id in BUILD_HALF]

    gate = gates(entries, tmp_path)["flow_path_accuracy"]

    assert gate["passed"], gate
