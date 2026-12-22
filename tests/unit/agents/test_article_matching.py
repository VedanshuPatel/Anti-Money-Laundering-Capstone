"""Subject identification and news resolution boundaries, POL-SCREEN-2026 §7."""

import pytest

from tests.unit.agents._articles import story
from tests.unit.agents._screening import person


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
    from tests.unit.agents._screening import company

    entity = company("C", "Sky Ferry Ltd").model_copy(update={"registered_address": _address()})
    source, reading = story(**{"kind": "company", "name": entity.name.text, "age": None, "city": None, **details})

    facts = match_article(entity, source, reading, {"Mira Holt"})

    assert facts.relevance == wanted


def _address():
    from aml_agent.contracts import UntrustedText

    return UntrustedText(text="15 Burr Street, Dublin, Ireland", source_id="C")
