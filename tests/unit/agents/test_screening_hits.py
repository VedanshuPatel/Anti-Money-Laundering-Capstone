"""Identifier boundaries in POL-SCREEN-2026 §3 and client answers Q8 and Q9."""

import pytest

from aml_agent.contracts import Company, Person, ScreeningHit

PERSON = Person.model_validate(
    {
        "entity_id": "P",
        "type": "person",
        "name": "Alix Bloom",
        "date_of_birth": "1989-09-02",
        "nationality": "United States (Texas)",
    }
)
COMPANY = Company.model_validate(
    {
        "entity_id": "C",
        "type": "company",
        "name": "Tern Systems Ltd",
        "registration_id": "AB-003",
        "jurisdiction": "Oakland",
    }
)


def _hit(**changes):
    row = {
        "entry_id": "E",
        "type": "person",
        "name": "Alix Bloom",
        "score": 1.0,
        "date_of_birth": "1989-09-02",
        "nationality": "United States (Texas)",
    }
    return ScreeningHit.model_validate({**row, **changes})


@pytest.mark.parametrize(
    ("changes", "confirmed", "unresolved"),
    [
        pytest.param({}, True, False, id="dob-nationality"),
        pytest.param({"name": "Alex Bloom", "score": 0.9}, False, False, id="OP-12-near-name"),
        pytest.param({"name": "Alex Bloom", "score": 0.999}, False, False, id="OP-12-below-full-score"),
        pytest.param({"name": "Alex Bloom", "score": 1.0}, False, False, id="OP-12-inconsistent-score"),
        pytest.param({"name": "Bloom, ALIX"}, True, False, id="OP-12-normalized-name"),
        pytest.param(
            {"name": "Pat Kim", "aliases": ["Bloom, ALIX"], "nationality": "Canada"},
            True,
            False,
            id="OP-12-normalized-alias",
        ),
        pytest.param({"nationality": "United States"}, True, False, id="OP-16-country"),
        pytest.param({"nationality": "Canada"}, False, False, id="S-04-nationality-conflict"),
        pytest.param({"date_of_birth": None}, False, True, id="S-03-missing-birth"),
        pytest.param({"nationality": None}, False, True, id="S-03-missing-nationality"),
        pytest.param(
            {"name": "Pat Kim", "aliases": ["Alix Bloom"], "nationality": "Canada"}, True, False, id="S-02-alias-dob"
        ),
        pytest.param(
            {"name": "Pat Kim", "aliases": ["Alix Bloom"], "date_of_birth": "1970-01-01"},
            False,
            False,
            id="alias-without-dob",
        ),
        pytest.param({"aliases": ["Una Vale"], "nationality": "Canada"}, False, False, id="different-alias"),
        pytest.param({"type": "company"}, False, False, id="wrong-kind"),
    ],
)
def test_compare_hit_person_requires_agreeing_name_and_two_identifiers(changes, confirmed, unresolved):
    from aml_agent.agents.screening_hits import compare_hit

    hit = _hit(**changes)

    result = compare_hit(PERSON, hit)

    assert (result.confirmed, result.unresolved) == (confirmed, unresolved)


@pytest.mark.parametrize(
    ("score", "registration", "jurisdiction", "confirmed", "unresolved"),
    [
        pytest.param(1.0, "AB-003", None, True, False, id="S-05-registration"),
        pytest.param(1.0, None, "Oakland", True, False, id="S-06-jurisdiction"),
        pytest.param(1.0, None, None, False, True, id="OP-09-missing"),
        pytest.param(0.89, "AB-003", "Oakland", False, False, id="OP-13-near-name"),
        pytest.param(1.0, "AB-004", "Oakland", False, True, id="OP-32-conflict"),
        pytest.param(1.0, "AB-004", "Elsewhere", False, False, id="different-company"),
    ],
)
def test_compare_hit_company_weighs_registration_and_jurisdiction(
    score, registration, jurisdiction, confirmed, unresolved
):
    from aml_agent.agents.screening_hits import compare_hit

    hit = _hit(
        type="company",
        name="Tern Systems Ltd" if score == 1 else "Fern Systems Ltd",
        score=score,
        registration_id=registration,
        jurisdiction=jurisdiction,
    )

    result = compare_hit(COMPANY, hit)

    assert (result.confirmed, result.unresolved) == (confirmed, unresolved)
