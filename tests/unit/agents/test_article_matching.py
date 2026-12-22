"""Subject identification and news resolution boundaries, POL-SCREEN-2026 §7."""

import pytest

from tests.unit.agents._articles import story
from tests.unit.agents._screening import company, person


@pytest.mark.parametrize(
    ("entity", "printed", "details", "expected"),
    [
        pytest.param(person("P", "Alix Bloom"), "Alex Bloom", {}, "relevant", id="person-at-0.90"),
        pytest.param(person("P", "Mira Holt"), "Mira Hols", {}, "discounted", id="person-below-0.90"),
        pytest.param(person("P", "Alix Bloom"), "Alex Bloom", {"age": 44}, "discounted", id="needs-two"),
        pytest.param(company("C", "Tern Power"), "Tern Powar", {"region": "Ireland"}, "relevant", id="company-at-0.90"),
        pytest.param(company("C", "Tern Power"), "Term Powar", {"region": "Ireland"}, "discounted", id="company-below"),
        pytest.param(company("C", "Tern Power"), "Tern Powar", {}, "discounted", id="needs-one"),
    ],
)
def test_article_name_threshold_still_requires_the_other_identifiers(entity, printed, details, expected):
    from aml_agent.agents.media import match_article

    article, reading = story(name=printed, kind=entity.type, **details)

    result = match_article(entity, article, reading, set())

    assert result.relevance == expected


@pytest.mark.parametrize(
    ("age", "location", "company_name", "wanted"),
    [
        pytest.param(43, "Dublin", None, "relevant", id="before-birthday"),
        pytest.param(44, "Dublin", None, "discounted", id="OP-15-one-year-off"),
        pytest.param(43, "Belfast", None, "discounted", id="insufficient"),
        pytest.param(43, None, "Sky Ferry Ltd", "relevant", id="director-company"),
        pytest.param(43, None, "Wye Ferry Ltd", "discounted", id="other-company"),
    ],
)
def test_match_article_person_requires_two_identifiers_on_publication_date(age, location, company_name, wanted):
    from aml_agent.agents.media import match_article

    entity = person("P", "Mira Holt")
    article, reading = story(age=age, city=location, associate=company_name, published="2026-05-15")

    facts = match_article(entity, article, reading, {"Sky Ferry Ltd"})

    assert facts.relevance == wanted


@pytest.mark.parametrize(
    ("details", "wanted"),
    [
        pytest.param({"region": "Ireland"}, "relevant", id="jurisdiction"),
        pytest.param({"number": "E-30"}, "relevant", id="registration"),
        pytest.param({"associate": "Mira Holt"}, "relevant", id="director"),
        pytest.param({"city": "Dublin"}, "relevant", id="registered-city"),
        pytest.param({"city": "Dub"}, "discounted", id="partial-city"),
        pytest.param({"number": "E-31", "region": "Ireland"}, "discounted", id="M-01-namesake"),
        pytest.param({"name": "Sky Ferry Inc", "region": "Ireland"}, "discounted", id="legal-suffix"),
        pytest.param({}, "discounted", id="name-only"),
    ],
)
def test_match_article_company_requires_legal_name_and_identifier(details, wanted):
    from aml_agent.agents.media import match_article

    entity = company("C", "Sky Ferry Ltd").model_copy(update={"registered_address": _address()})
    source, reading = story(**{"kind": "company", "name": entity.name.text, "age": None, "city": None, **details})

    facts = match_article(entity, source, reading, {"Mira Holt"})

    assert facts.relevance == wanted


def _address():
    from aml_agent.contracts import UntrustedText

    return UntrustedText(text="15 Burr Street, Dublin, Ireland", source_id="C")


@pytest.mark.parametrize(
    ("role", "status", "offence", "wanted"),
    [
        pytest.param("accused", "convicted", "sanctions evasion", "relevant", id="conviction"),
        pytest.param("accused", "charged", "evaded U.S. sanctions", "relevant", id="national-sanctions"),
        pytest.param("accused", "alleged", "evading EU financial sanctions", "relevant", id="regional-sanctions"),
        pytest.param("accused", "charged", "evasion of economic sanctions", "relevant", id="economic-sanctions"),
        pytest.param("accused", "charged", "evaded arrest despite sanctions", "discounted", id="unrelated"),
        pytest.param("accused", "alleged", "money laundering", "relevant", id="open-allegation"),
        pytest.param("accused", "charged", "bribery", "relevant", id="pending"),
        pytest.param("victim", "alleged", "fraud", "discounted", id="victim"),
        pytest.param("other", "alleged", "fraud", "discounted", id="other"),
        pytest.param("accused", "withdrawn", "fraud", "discounted", id="withdrawn"),
        pytest.param("accused", "cleared", "bribery", "discounted", id="acquitted"),
        pytest.param("accused", "charged", "safety violations", "discounted", id="M-04-safety"),
        pytest.param("accused", None, None, "discounted", id="unsupported"),
    ],
)
def test_match_article_requires_an_unresolved_financial_allegation(role, status, offence, wanted):
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt")
    source, reading = story(role=role, status=status, offence=offence)

    facts = match_article(subject, source, reading, set())

    assert facts.relevance == wanted


@pytest.mark.parametrize(
    ("resolution", "expected"),
    [
        pytest.param({"status": "cleared"}, "discounted", id="M-02-acquitted"),
        pytest.param({"status": "withdrawn"}, "discounted", id="M-07-later-withdrawal"),
        pytest.param({"status": "withdrawn", "offence": "fraud"}, "relevant", id="M-03-other-charge"),
        pytest.param({"status": "cleared", "age": 40}, "relevant", id="wrong-person"),
        pytest.param({"status": "cleared", "published": "2026-04-01", "age": 43}, "relevant", id="earlier-case"),
    ],
)
def test_resolve_articles_requires_a_later_resolution_of_the_same_allegation(resolution, expected):
    from aml_agent.agents.media import match_article, resolve_articles

    entity = person("P", "Mira Holt")
    first = match_article(entity, *story(), set())
    later = match_article(entity, *story(**{"key": "N2", "published": "2027-05-15", "age": 44, **resolution}), set())

    result = resolve_articles([later, first])

    assert result[1].relevance == expected


@pytest.mark.parametrize("status", ["withdrawn", "cleared"])
def test_resolving_tax_fraud_leaves_wire_fraud_open(status):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    wire = match_article(subject, *story(key="W", offence="wire fraud"), set())
    tax = match_article(subject, *story(key="T", offence="tax fraud"), set())
    resolution = story(key="R", offence="tax fraud", status=status, published="2027-05-15", age=44)
    cleared = match_article(subject, *resolution, set())

    result = resolve_articles([wire, tax, cleared])

    assert [item.relevance for item in result] == ["relevant", "discounted", "discounted"]


@pytest.mark.parametrize(("age", "expected"), [(43, "discounted"), (44, "relevant"), (45, "discounted")])
def test_match_article_uses_exact_age_on_the_birthday(age, expected):
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt", birth="1982-05-16")
    article, reading = story(age=age, city="Dublin", published="2026-05-16")

    result = match_article(subject, article, reading, set())

    assert result.relevance == expected
