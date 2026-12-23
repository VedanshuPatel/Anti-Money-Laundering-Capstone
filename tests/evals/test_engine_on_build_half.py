"""The engine's own verdicts on the dev build half, on what the real agents read through the kit's API (BP-06).

The full gates need the document agent and the news calls, and are checked once the pipeline exists (BP-12).
"""

import pytest

from aml_agent.contracts import VerdictStatus
from aml_agent.policy import decide
from tests.evals._dev_facts import dev_case
from tests.evals._kit_service import BUILD_HALF, dev_bank, dev_labels

NEEDS_A_MODEL = {"payee_authority", "adverse_media"}

pytestmark = [pytest.mark.eval, pytest.mark.slow]


async def test_engine_reasons_match_the_labels_for_the_codes_that_need_no_model(tmp_path):
    labels = dev_labels()
    async with dev_bank(tmp_path) as bank:
        cases = {alert_id: await dev_case(bank, alert_id) for alert_id in BUILD_HALF}

    # The documents are not read here, so only what a rule found to apply is compared.
    found = {
        alert_id: {item.code.value for item in decide(*case).verdicts if item.status is VerdictStatus.APPLIES}
        for alert_id, case in cases.items()
    }

    assert found == {alert_id: set(labels[alert_id]["reasons"]) - NEEDS_A_MODEL for alert_id in BUILD_HALF}
