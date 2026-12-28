"""Shared entity and person name normalization and pairwise comparison across documents and news articles."""

import operator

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
        pytest.param("Celia Kincaid, Finance Director", "celia kincaid finance director", id="name-with-role"),
        pytest.param("Acme, Co.", "acme co", id="company-with-co"),
        pytest.param("Acme, L.L.C.", "acme l l c", id="company-with-dotted-llc"),
        pytest.param("Holt, Mira", "holt mira", id="comma-order-preserved-when-alone"),
    ],
)
def test_normalize_person_name_strips_honorifics_accents_and_punctuation_without_flipping(raw: str, expected: str):
    from aml_agent.agents._names import normalize_person_name

    assert normalize_person_name(raw) == expected


# ---------- person_names_match ----------


@pytest.mark.parametrize(
    ("left", "right"),
    [
        pytest.param("Holt, Mira", "Mira Holt", id="surname-first-left"),
        pytest.param("Mira Holt", "Holt, Mira", id="surname-first-right"),
        pytest.param("Holt, Ms. Mira", "Mira Holt", id="surname-first-with-given-title"),
        pytest.param("Ms. Holt, Mira", "Mira Holt", id="surname-first-with-leading-title"),
        pytest.param("de la Cruz, María", "María de la Cruz", id="surname-first-multiword-accented"),
        pytest.param("Holt, Mira Jane", "Mira Jane Holt", id="surname-first-middle-name"),
        pytest.param("  Holt,  Mira. ", "Mira Holt", id="surname-first-extra-spaces"),
        pytest.param("Holt, Mira", "Holt, Ms. Mira", id="both-surname-first-with-title"),
        pytest.param("Celia Kincaid, Finance Director", "Celia Kincaid Finance Director", id="role-comma-optional"),
        pytest.param("Acme, Co.", "Acme Co.", id="company-co-comma-optional"),
        pytest.param("Acme, L.L.C.", "Acme L.L.C.", id="company-dotted-llc-comma-optional"),
        pytest.param("Mira Holt, Jr.", "Mira Holt Jr.", id="suffix-jr-comma-optional"),
        pytest.param("Mira Holt, Ph.D.", "Mira Holt Ph.D.", id="suffix-phd-comma-optional"),
        pytest.param("Mira Holt, 43", "Mira Holt 43", id="trailing-age-comma-optional"),
    ],
)
def test_person_names_match_accepts_surname_first_and_comma_variants(left: str, right: str):
    from aml_agent.agents._names import person_names_match

    assert person_names_match(left, right, operator.eq)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        pytest.param("Ann Lee", "Ben Hart", id="different-people"),
        pytest.param("Mira Holt", "Holt Mira", id="reversed-without-comma"),
        pytest.param("Celia Kincaid, Finance Director", "Celia Kincaid", id="role-vs-bare-name"),
        pytest.param("Mira Holt,", "Ben Hart", id="trailing-comma-mismatch"),
        pytest.param(", Mira Holt", "Ben Hart", id="leading-comma-mismatch"),
        pytest.param("Holt, Mira, Jr.", "Mira Holt Jr.", id="multiple-commas-not-flipped"),
    ],
)
def test_person_names_match_rejects_unrelated_or_unmarked_reversals(left: str, right: str):
    from aml_agent.agents._names import person_names_match

    assert not person_names_match(left, right, operator.eq)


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
