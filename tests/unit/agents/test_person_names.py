"""Shared entity and person name normalization across documents and news articles."""

import pytest

# ---------- normalize_person_name ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Mira Holt", "mira holt", id="plain"),
        pytest.param("Ms Mira Holt", "mira holt", id="ms"),
        pytest.param("Mr. Mira Holt", "mira holt", id="mr-dot"),
        pytest.param("Mrs Mira Holt", "mira holt", id="mrs"),
        pytest.param("Miss Mira Holt", "mira holt", id="miss"),
        pytest.param("Mx. Mira Holt", "mira holt", id="mx"),
        pytest.param("Dr. Mira Holt", "mira holt", id="dr"),
        pytest.param("Prof. Dr. Mira Holt", "mira holt", id="stacked-titles"),
        pytest.param("Sir Mira Holt", "mira holt", id="sir"),
        pytest.param("Dame Mira Holt", "mira holt", id="dame"),
        pytest.param("Ms. Renée Holt", "renee holt", id="accented-with-title"),
        pytest.param("  Ann,  Lee. ", "ann lee", id="punctuation-and-spaces"),
    ],
)
def test_normalize_person_name_strips_honorifics_accents_and_punctuation(raw: str, expected: str):
    from aml_agent.agents._names import normalize_person_name

    assert normalize_person_name(raw) == expected


# ---------- normalize_entity_name ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Dr. Pepper Inc.", "dr pepper inc", id="company-keeps-dr"),
        pytest.param("Mr. Clean Ltd", "mr clean ltd", id="company-keeps-mr"),
        pytest.param("Café Nord, S.A.R.L.", "cafe nord s a r l", id="accented-company"),
    ],
)
def test_normalize_entity_name_preserves_leading_title_words(raw: str, expected: str):
    from aml_agent.agents._names import normalize_entity_name

    assert normalize_entity_name(raw) == expected
