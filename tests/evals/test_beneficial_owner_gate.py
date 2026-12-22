"""Ownership on the dev build half: read through the kit's API, scored by the kit's checker (BP-05)."""

import pytest

from tests.evals._dev_facts import dev_findings
from tests.evals._kit_service import BUILD_HALF, dev_bank, gates

pytestmark = [pytest.mark.eval, pytest.mark.slow]


async def test_beneficial_owner_gate_passes_on_the_dev_build_half(tmp_path):
    async with dev_bank(tmp_path) as bank:
        found = {alert_id: await dev_findings(bank, alert_id) for alert_id in BUILD_HALF}
    entries = [
        {"alert_id": alert_id, "beneficial_owners": sorted(findings.ownership.beneficial_owners)}
        for alert_id, findings in found.items()
    ]

    gate = gates(entries, tmp_path)["beneficial_owner_accuracy"]

    assert gate["passed"], gate
