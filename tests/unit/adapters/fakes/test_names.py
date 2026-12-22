"""The fakes' name rules give what the kit service gives, so a fake screens and keys faults as the service does."""

import pytest

from aml_agent.adapters.fakes._names import SCREEN_THRESHOLD, name_similarity, normalize_name
from tests.unit.adapters.fakes._kit import kit_runtime

SUFFIXES = ["LLC", "Inc", "Ltd", "Co", "Corp", "PLC", "Group", "Holdings", "Limited", "Company"]
NAMES = [
    *(f"Corran Mills {suffix}" for suffix in SUFFIXES),
    "Corran-Mills, Ltd.",
    "Mills Corran",
    "Ilse Marrow",
    "Ilse Marow",
    "LLC",
    "  ",
]


@pytest.mark.parametrize("name", NAMES)
def test_normalize_name_matches_the_kit_service(name):
    assert normalize_name(name) == kit_runtime().normalize_name(name)


@pytest.mark.parametrize("other", NAMES)
def test_name_similarity_matches_the_kit_service(other):
    assert name_similarity("Corran Mills Ltd", other) == kit_runtime().name_similarity("Corran Mills Ltd", other)


def test_screening_threshold_matches_the_kit_service():
    assert SCREEN_THRESHOLD == kit_runtime().SCREEN_THRESHOLD
