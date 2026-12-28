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
        pytest.param("  Ann.  Lee. ", "ann lee", id="punctuation-and-spaces"),
    ],
)
def test_normalize_person_name_strips_honorifics_accents_and_punctuation(raw: str, expected: str):
    from aml_agent.agents._names import normalize_person_name

    assert normalize_person_name(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Holt, Mira", "mira holt", id="surname-first"),
        pytest.param("Holt, Ms. Mira", "mira holt", id="surname-first-with-given-title"),
        pytest.param("Ms. Holt, Mira", "mira holt", id="surname-first-with-leading-title"),
        pytest.param("de la Cruz, María", "maria de la cruz", id="surname-first-multiword-accented"),
        pytest.param("Holt, Mira Jane", "mira jane holt", id="surname-first-middle-name"),
        pytest.param("  Holt,  Mira. ", "mira holt", id="surname-first-extra-spaces"),
    ],
)
def test_normalize_person_name_flips_surname_first_names(raw: str, expected: str):
    from aml_agent.agents._names import normalize_person_name

    assert normalize_person_name(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Mira Holt, Jr.", "mira holt jr", id="suffix-jr"),
        pytest.param("Mira Holt, Sr.", "mira holt sr", id="suffix-sr"),
        pytest.param("Mira Holt, III", "mira holt iii", id="suffix-roman"),
        pytest.param("Mira Holt, Ph.D.", "mira holt ph d", id="suffix-phd"),
        pytest.param("Acme Corp, LLC", "acme corp llc", id="corporate-suffix-when-kind-unstated"),
        pytest.param("Mira Holt, 43", "mira holt 43", id="trailing-age-number"),
        pytest.param("Mira Holt,", "mira holt", id="trailing-comma"),
        pytest.param(", Mira Holt", "mira holt", id="leading-comma"),
        pytest.param("Holt, Mira, Jr.", "holt mira jr", id="multiple-commas"),
    ],
)
def test_normalize_person_name_preserves_order_for_suffixes_and_non_pair_commas(raw: str, expected: str):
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
