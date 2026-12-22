"""Flow's numbers come from the settings table and the rulings of the edition in force."""

import datetime as dt

import pytest

from aml_agent.agents.flow import FlowParameters
from aml_agent.policy import check_editions, parameters_in_force
from tests.unit.agents._flow_worlds import EDITION_2025, EDITION_2026
from tests.unit.policy._config import RULINGS, TABLE, live_policies


@pytest.mark.parametrize(
    ("review_date", "expected"),
    [
        pytest.param(dt.date(2026, 6, 30), EDITION_2025, id="2025-edition"),
        pytest.param(dt.date(2026, 7, 1), EDITION_2026, id="2026-edition"),
    ],
)
def test_flow_parameters_are_those_of_the_edition_in_force(review_date, expected):
    editions = check_editions(review_date, "RM-07", live_policies(), TABLE)

    assert FlowParameters.of(parameters_in_force(editions, TABLE, RULINGS)) == expected
