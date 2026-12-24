"""News search and reading through the Screening agent's public interface."""

from datetime import date
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.contracts import Disagreement, ModelRefused, ModelUnavailable, ServiceUnavailable, UntrustedText
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._articles import story
from tests.unit.agents._screening import company, exercise, party, person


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


@pytest.mark.parametrize("name", ["3M", "Vale"], ids=["short-name", "service-down"])
async def test_news_search_failure_preserves_screening_and_other_news(name):
    source, answer = story()
    world = _world(source)
    world.list_entry("Mira Holt", date_of_birth="1982-05-16", nationality="Ireland")
    bank = FakeBankGateway(world.build())
    if name == "Vale":
        bank.fail_next("search_media", ServiceUnavailable())
    targets = [company("C", name), person("P", "Mira Holt")]
    requests = [party(target, checks=("screen", "media")) for target in targets]
    reader = _reader(FakeModelClient({"article_facts": [answer]}))

    result = await exercise(world, requests, targets, bank=bank, reader=reader)

    assert (result.parties[1].status, result.media_outcome, ("media_search_incomplete", "C") in _flags(result)) == (
        "confirmed_match",
        "relevant",
        True,
    )


def _flags(result):
    return {(flag.code, flag.subject_id) for flag in result.flags}


@pytest.mark.parametrize(
    ("cutoff", "screening", "media"),
    [(None, "confirmed_match", "relevant"), (0.95, "possible_match_discounted", "discounted")],
    ids=["configured-0.90", "stricter-calibration"],
)
async def test_name_ruling_controls_both_the_list_and_the_article(cutoff, screening, media):
    from tests.unit.policy._config import RULINGS

    rules = RULINGS.screening
    if cutoff is not None:
        changed = rules.person_name_agrees.model_copy(update={"value": cutoff})
        rules = rules.model_copy(update={"person_name_agrees": changed})
    target = person("P", "Alix Bloom")
    article, answer = story(name="Alex Bloom", injection=" Also indexed as Alix Bloom.")
    world = _world(article)
    world.list_entry("Alex Bloom", date_of_birth=target.date_of_birth, nationality=target.nationality)
    request = party(target, checks=("screen", "media"))
    reader = _reader(FakeModelClient({"article_facts": [answer]}))

    result = await exercise(world, [request], [target], reader=reader, rulings=rules)

    assert (result.outcome, result.media_outcome) == (screening, media)


@pytest.mark.parametrize(
    ("first_term", "second_term", "disagrees"),
    [
        pytest.param("wire fraud", "fraud", False, id="shorter-description"),
        pytest.param("wire fraud charges", "wire fraud offences", False, id="charge-wording"),
        pytest.param("wire and mail fraud", "mail fraud", True, id="missing-wire-fraud"),
        pytest.param("wire and mail fraud", "mail fraud and wire fraud", False, id="same-two-charges"),
        pytest.param("fraud", "wire fraud", False, id="longer-description"),
        pytest.param("wire fraud", "bribery", True, id="different-offences"),
        pytest.param("wire fraud", "bank fraud", True, id="different-subtypes"),
        pytest.param("fraud and bribery", "fraud", True, id="missing-offence"),
        pytest.param("fraud", None, True, id="missing-evidence"),
        pytest.param("arson", "theft", True, id="unclassified-offences"),
    ],
)
async def test_article_reread_distinguishes_wording_from_a_changed_allegation(first_term, second_term, disagrees):
    article, first = story(offence=first_term, injection=f" The second description was {second_term}.")
    world = _world(article)
    evidence = {"value": second_term, "quote": article.text.text if second_term else None}
    second = first.model_copy(update={"allegation": first.allegation.model_copy(update=evidence)})
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [second]})

    result = await _review(world, model, previous=previous, second_read_ids=("N",))

    assert result.disagreements == ((Disagreement(source_id="N", fields=("allegation",)),) if disagrees else ())


async def test_independent_read_records_changed_values_without_replacing_the_original():
    article, first = story(role="victim")
    world = _world(article)
    second = first.model_copy(update={"age": first.age.model_copy(update={"value": None, "quote": None})})
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [second]})

    result = await _review(world, model, previous=previous, second_read_ids=("N", "N"))

    assert result == previous.model_copy(update={"disagreements": (Disagreement(source_id="N", fields=("age",)),)})


@pytest.mark.parametrize("failure", ["fetch", "model", "refusal"], ids=["bank", "provider", "refused-twice"])
async def test_unreadable_article_keeps_the_other_articles_available(failure):
    first, _ = story(key="N1")
    second, reading = story(key="N2")
    world = _world(first, second)
    bank = FakeBankGateway(world.build())
    if failure == "fetch":
        bank.fail_next("get_article", ServiceUnavailable())
    errors = {"fetch": [], "model": [ModelUnavailable()], "refusal": [ModelRefused(), ModelRefused()]}
    model = FakeModelClient({"article_facts": [*errors[failure], reading]})

    result = await _review(world, model, bank=bank)

    assert (result.articles[0].reading, result.media_outcome, _flags(result)) == (
        None,
        "relevant",
        {("article_unreadable", "N1")},
    )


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


async def test_failed_independent_article_read_records_a_disagreement():
    article, first = story()
    world = _world(article)
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [ModelUnavailable()]})

    result = await _review(world, model, previous=previous, second_read_ids=("N",))

    assert result.disagreements == (Disagreement(source_id="N", fields=("reading",)),)


async def test_rereading_an_article_absent_from_the_original_findings_is_refused():
    from aml_agent.contracts import GuardrailViolation

    world = _world()
    previous = await _review(world, FakeModelClient({}))

    with pytest.raises(GuardrailViolation, match="original findings"):
        await _review(world, FakeModelClient({}), previous=previous, second_read_ids=("UNKNOWN",))


async def test_news_refuses_an_article_that_does_not_match_the_requested_id():
    from aml_agent.contracts import GuardrailViolation

    article, first = story()
    world = _world(article)
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    data = world.build()
    data["media"]["N"]["article_id"] = "OTHER"
    bank = FakeBankGateway(data)

    with pytest.raises(GuardrailViolation, match="does not match"):
        await _review(world, FakeModelClient({}), bank=bank, previous=previous, second_read_ids=("N",))


async def test_unavailable_subject_registry_record_leaves_a_news_gap():
    request = party(person("P", "Mira Holt"), checks=("media",))

    result = await exercise(_world(), [request], [], reader=_reader(FakeModelClient({})))

    assert ("media_search_incomplete", "P") in _flags(result)


async def test_missing_related_company_cannot_confirm_a_named_associate():
    article, reading = story(age=None, associate="Unverified Ltd")
    subject = person("P", "Mira Holt")
    request = party(subject, through=("ABSENT",), checks=("media",), role="director")
    reader = _reader(FakeModelClient({"article_facts": [reading]}))

    result = await exercise(_world(article), [request], [subject], reader=reader)

    assert result.media_outcome == "discounted"
