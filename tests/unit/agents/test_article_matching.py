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
