"""Ownership's numbers and rule choices come from the settings table and the rulings of the edition in force."""

import datetime as dt

import pytest

from aml_agent.agents.ownership import OwnershipParameters
from tests.unit.agents._ownership_worlds import ON_2025, ON_2026, parameters_on

NUMBERS = {"related_owner_min_pct": 25, "screened_owner_min_pct": 10, "beneficial_owner_min_pct": 25}


@pytest.mark.parametrize(
    ("review_date", "expected"),
    [
        pytest.param(
            ON_2025,
            OwnershipParameters(
                **NUMBERS, owner_share="direct", any_kyc_list_discloses=True, late_kyc_until=dt.date(2026, 4, 1)
            ),
            id="2025-edition",
        ),
        pytest.param(
            ON_2026,
            OwnershipParameters(**NUMBERS, owner_share="effective", any_kyc_list_discloses=False, late_kyc_until=None),
            id="2026-edition",
        ),
    ],
)
def test_ownership_parameters_are_those_of_the_edition_in_force(review_date, expected):
    assert OwnershipParameters.of(parameters_on(review_date)) == expected
