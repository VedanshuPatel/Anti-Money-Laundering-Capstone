"""The engine's own verdicts on the dev build half, read through the kit's API (BP-06).

The full gates need Ownership, Screening and the document agent, and are checked once the pipeline exists (BP-12).
"""

import json

import pytest

from aml_agent.policy import decide
from tests.contract._docs import REPO_ROOT
from tests.evals._dev_facts import dev_case
from tests.evals._kit_service import kit_service
from tests.evals.test_flow_path_gate import BUILD_HALF, DEV, _free_port

NEEDS_A_MODEL = {"payee_authority", "adverse_media"}

pytestmark = [pytest.mark.eval, pytest.mark.slow]


async def test_engine_reasons_match_the_labels_for_the_codes_that_need_no_model(tmp_path):
    labels = json.loads((REPO_ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8"))
    with kit_service(DEV, tmp_path / "state.sqlite", _free_port()) as base_url:
        cases = {alert_id: await dev_case(base_url, alert_id) for alert_id in BUILD_HALF}

    found = {alert_id: {code.value for code in decide(*case).reasons} for alert_id, case in cases.items()}

    assert found == {alert_id: set(labels[alert_id]["reasons"]) - NEEDS_A_MODEL for alert_id in BUILD_HALF}
