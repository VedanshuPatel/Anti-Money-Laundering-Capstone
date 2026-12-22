"""News search and reading through the Screening agent's public interface."""

from datetime import date
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.contracts import UntrustedText
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._articles import story
from tests.unit.agents._screening import exercise, party, person


def _world(*articles):
    world = WorldBuilder()
    for article in articles:
        world.article(
            article.headline.text, article.text.text, published=article.published, article_id=article.article_id
        )
    return world


def _reader(model):
    from aml_agent.agents.articles import ArticleReader

    prompts = PromptRegistry(Path(__file__).resolve().parents[3] / "config/prompts")
    policy = UntrustedText(text="News rules, section 7", source_id="POL-SCREEN-2026")
    return ArticleReader(model, prompts, policy)


async def _review(world, model, *, subject=None, **kwargs):
    target = subject or person("P", "Mira Holt")
    return await exercise(world, [party(target, checks=("media",))], [target], reader=_reader(model), **kwargs)


@pytest.mark.parametrize(("kind", "outcome"), [("missing", "none"), ("victim", "discounted"), ("accused", "relevant")])
@pytest.mark.parametrize("review_date", [date(2025, 12, 31), date(2026, 1, 1)])
async def test_run_reports_the_result_of_the_articles_found(kind, outcome, review_date):
    source, answer = story(role="victim" if kind == "victim" else "accused")
    world = WorldBuilder() if kind == "missing" else _world(source)
    model = FakeModelClient({"article_facts": [answer]})

    result = await _review(world, model, review_date=review_date)

    assert result.media_outcome == outcome


async def test_run_reads_one_article_once_and_compares_each_namesake():
    source, answer = story()
    world = _world(source)
    namesakes = [person("P", "Mira Holt"), person("Q", "Mira Holt", birth="1997-05-16")]
    requests = [party(p, checks=("media",)) for p in namesakes]
    model = FakeModelClient({"article_facts": [answer, answer]})

    result = await exercise(world, requests, namesakes, reader=_reader(model))

    assert (len(model.calls), [(a.subject_id, a.relevance) for a in result.articles]) == (
        1,
        [("P", "relevant"), ("Q", "discounted")],
    )


@pytest.mark.parametrize(
    "stem", ["Smith & Sons", "Smith #2", "North+South"], ids=["M-08-ampersand", "M-08-hash", "M-08-plus"]
)
async def test_run_preserves_punctuation_for_gateway_with_and_without_company_suffix(stem):
    from tests.unit.agents._screening import company

    name = stem + " Ltd."
    target = company("C", name)
    world = WorldBuilder()
    bank = FakeBankGateway(world.build())

    await _review(world, FakeModelClient({}), subject=target, bank=bank)

    assert [call.args[0] for call in bank.calls if call.method == "search_media"] == [name, stem]


@pytest.mark.parametrize(
    ("target", "relation", "expected"),
    [
        ("P", "director", "relevant"),
        ("P", "owner", "discounted"),
        ("C", "director", "relevant"),
        ("C", "owner", "relevant"),
    ],
)
async def test_run_verifies_named_associates_from_the_ownership_links(target, relation, expected):
    from tests.unit.agents._screening import company

    director = person("P", "Mira Holt")
    firm = company("C", "North Bank Ltd")
    who, associate = (director, firm) if target == "P" else (firm, director)
    source, answer = story(
        name=who.name.text, kind=who.type, city=None, age=43 if target == "P" else None, associate=associate.name.text
    )
    requests = [
        party(director, through=("C",), role=relation, checks=("media",) if target == "P" else ("screen",)),
        party(firm, role="path_entity", checks=("media",) if target == "C" else ("screen",)),
    ]
    reader = _reader(FakeModelClient({"article_facts": [answer]}))

    result = await exercise(_world(source), requests, [director, firm], reader=reader)

    assert result.media_outcome == expected
