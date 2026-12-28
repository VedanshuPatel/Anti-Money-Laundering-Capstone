"""News search and reading through the Screening agent's public interface."""

from datetime import date
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.contracts import (
    AllegationStatus,
    Disagreement,
    ModelRefused,
    ModelUnavailable,
    OffenceKind,
    Quoted,
    ServiceUnavailable,
    UntrustedText,
)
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


def _with(reading, **facts):
    """The reading with these facts changed. A string is a quote, None drops the fact, a pair is a value and quote."""
    updates = {}
    for name, new in facts.items():
        fact = getattr(reading, name)
        value, quote = new if isinstance(new, tuple) else (None if new is None else fact.value, new)
        updates[name] = fact.model_copy(update={"value": value, "quote": quote})
    return reading.model_copy(update=updates)


INVENTED = "Ms Mira Holt was reported on."


async def test_article_with_an_unsupported_quote_is_read_once_more():
    source, answer = story()
    model = FakeModelClient({"article_facts": [_with(answer, subject_name=INVENTED), answer]})

    result = await _review(_world(source), model)

    assert (result.media_outcome, len(model.calls)) == ("relevant", 2)


async def test_article_with_every_quote_supported_is_read_once():
    source, answer = story()
    model = FakeModelClient({"article_facts": [answer, answer]})

    await _review(_world(source), model)

    assert len(model.calls) == 1


async def test_article_whose_quotes_stay_unsupported_is_read_no_more_than_twice():
    source, answer = story()
    bad = _with(answer, subject_name=INVENTED)
    model = FakeModelClient({"article_facts": [bad, bad, answer]})

    result = await _review(_world(source), model)

    assert (result.media_outcome, len(model.calls)) == ("discounted", 2)


@pytest.mark.parametrize("failure", [ModelUnavailable, ModelRefused])
async def test_article_keeps_its_supported_facts_when_the_second_answer_fails(failure):
    source, answer = story(nationality="Ireland")
    model = FakeModelClient({"article_facts": [_with(answer, nationality=INVENTED), failure()]})

    result = await _review(_world(source), model)

    assert (result.articles[0].reading, result.media_outcome) == (_with(answer, nationality=None), "relevant")


async def test_article_second_answer_fills_only_what_the_first_lost():
    source, answer = story(injection=" Later aged 51.")
    first = _with(answer, subject_name=INVENTED)
    second = _with(answer, age=(51, source.text.text), city=None)
    model = FakeModelClient({"article_facts": [first, second]})

    result = await _review(_world(source), model)

    assert result.articles[0].reading == answer


@pytest.mark.parametrize(
    ("first_name", "kept"),
    [
        pytest.param("Ann Byrne, not in this article", "second", id="first-name-unproven"),
        pytest.param(None, "first", id="first-name-proven"),
    ],
)
async def test_article_answers_about_two_people_are_never_mixed(first_name, kept):
    source, answer = story(nationality="Ireland", injection=" Ann Byrne, 60, was a witness.")
    text = source.text.text
    about_ann = _with(answer, subject_name=("Ann Byrne", first_name or text), age=(60, text), nationality=INVENTED)
    about_mira = _with(answer, city=None)
    model = FakeModelClient({"article_facts": [about_ann, about_mira]})

    result = await _review(_world(source), model)

    expected = {"first": _with(about_ann, nationality=None), "second": about_mira}
    assert result.articles[0].reading == expected[kept]


async def test_article_status_is_not_joined_to_a_different_allegation():
    source, answer = story(offence="bribery", injection=" Tax evasion charges were withdrawn.")
    text = source.text.text
    first = _with(answer, status=INVENTED)
    second = _with(
        answer, allegation=("tax evasion", text), status=(AllegationStatus.WITHDRAWN, text), subject_role=None
    )
    lowered = text.replace("Tax evasion", "tax evasion")
    source = source.model_copy(update={"text": source.text.model_copy(update={"text": lowered})})
    model = FakeModelClient({"article_facts": [first, second]})

    result = await _review(_world(source), model)

    assert result.articles[0].reading.status.value is None


async def test_article_complete_different_allegation_from_retry_replaces_incomplete_claim_atomically():
    source, answer = story(offence="bribery", injection=" Tax evasion charges were withdrawn.")
    text = source.text.text.replace("Tax evasion", "tax evasion")
    source = source.model_copy(update={"text": source.text.model_copy(update={"text": text})})
    first = _with(answer, status=INVENTED)
    second = _with(answer, allegation=("tax evasion", text), status=(AllegationStatus.WITHDRAWN, text))
    model = FakeModelClient({"article_facts": [first, second]})

    result = await _review(_world(source), model)

    assert (result.articles[0].reading.allegation.value, result.articles[0].reading.status.value) == (
        "tax evasion",
        AllegationStatus.WITHDRAWN,
    )


async def test_reevaluate_articles_keeps_non_overridden_articles_unchanged():
    from aml_agent.agents.articles import reevaluate_articles

    source, answer = story()
    subject = person("P", "Mira Holt")
    previous = await _review(_world(source), FakeModelClient({"article_facts": [answer]}))

    updated = reevaluate_articles(previous, {}, [party(subject)], {subject.entity_id: subject})

    assert (updated.articles if updated is not None else None) == previous.articles


async def test_reevaluate_articles_restores_relevance_when_resolution_is_invalidated_on_second_read():
    from aml_agent.agents.articles import reevaluate_articles

    subject = person("P", "Mira Holt")
    charged_src, charged_ans = story(key="N1", offence="wire fraud", published="2026-05-15", age=43)
    cleared_src, cleared_ans = story(
        key="N2",
        offence="wire fraud",
        status="withdrawn",
        published="2027-05-15",
        age=44,
        injection=" Tax evasion charges were also mentioned.",
    )
    previous = await _review(
        _world(charged_src, cleared_src),
        FakeModelClient({"article_facts": [charged_ans, cleared_ans]}),
    )
    second_read_other_charge = _with(
        cleared_ans,
        allegation=("tax evasion", "Tax evasion charges were also mentioned."),
        covered_charges=(),
    )

    updated = reevaluate_articles(
        previous,
        {"N2": (cleared_src, second_read_other_charge)},
        [party(subject)],
        {subject.entity_id: subject},
    )

    assert (updated.media_outcome, updated.articles[0].relevance) == ("relevant", "relevant")


async def test_reevaluate_articles_keeps_unreadable_non_overridden_article_discounted():
    from aml_agent.agents.articles import reevaluate_articles

    source, _ = story()
    subject = person("P", "Mira Holt")
    previous = await _review(_world(source), FakeModelClient({"article_facts": [ModelRefused(), ModelRefused()]}))

    updated = reevaluate_articles(previous, {}, [party(subject)], {subject.entity_id: subject})

    assert (updated.media_outcome, updated.articles[0].relevance) == ("discounted", "discounted")


async def test_article_retry_merges_company_with_comma_when_first_read_omits_subject_kind():
    firm = company("C", "Acme, Co.", region="Ireland")
    source, answer = story(kind="company", name="Acme, Co.", age=None, city=None, region="Ireland")
    first = _with(answer, subject_kind=None, subject_name=("Acme, Co.", INVENTED))
    retry = _with(answer, jurisdiction=None)
    model = FakeModelClient({"article_facts": [first, retry]})

    result = await exercise(_world(source), [party(firm, checks=("media",))], [firm], reader=_reader(model))

    assert result.media_outcome == "relevant"


async def test_reevaluate_articles_returns_none_when_overridden_subject_is_missing_from_registry():
    from aml_agent.agents.articles import reevaluate_articles

    source, answer = story()
    subject = person("P", "Mira Holt")
    previous = await _review(_world(source), FakeModelClient({"article_facts": [answer]}))

    updated = reevaluate_articles(previous, {source.article_id: (source, answer)}, [party(subject)], {})

    assert updated is None


async def test_independent_read_with_an_unsupported_quote_is_asked_once_more():
    article, first = story()
    world = _world(article)
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [_with(first, subject_name=INVENTED), first]})

    result = await _review(world, model, previous=previous, second_read_ids=("N",))

    assert (result.disagreements, len(model.calls)) == ((), 2)


@pytest.mark.parametrize("title", ["Ms", "Mr.", "Dr", "Mrs"], ids=["ms", "mr-dot", "dr", "mrs"])
async def test_article_retry_merges_age_and_city_when_first_name_adds_honorific(title):
    source, answer = story()
    first = _with(answer, subject_name=(f"{title} Mira Holt", f"{title} Mira Holt"))
    second = _with(answer, age=None, city=None)
    model = FakeModelClient({"article_facts": [first, second]})

    result = await _review(_world(source), model)

    assert (result.articles[0].reading, result.media_outcome) == (answer, "relevant")


async def test_article_second_read_ignores_honorific_difference_in_subject_name():
    article, first = story(injection=" Also referred to as Ms Mira Holt.")
    world = _world(article)
    second = _with(first, subject_name=("Ms Mira Holt", "Also referred to as Ms Mira Holt."))
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [second]})

    result = await _review(world, model, previous=previous, second_read_ids=("N",))

    assert result.disagreements == ()


@pytest.mark.parametrize("title", ["Ms", "Dr.", "Mr"], ids=["ms", "dr-dot", "mr"])
async def test_article_matching_ignores_honorific_present_in_article_text(title):
    source, answer = story(name=f"{title} Mira Holt")
    model = FakeModelClient({"article_facts": [answer]})

    result = await _review(_world(source), model)

    assert result.media_outcome == "relevant"


async def test_company_article_matches_named_associate_with_honorific():
    from aml_agent.contracts import Quoted, SubjectKind

    firm = company("C", "Northmarsh Kilns Ltd")
    director = person("P", "Mira Holt")
    source, base = story(
        name="Northmarsh Kilns Ltd",
        injection=" Director Ms Mira Holt was also named in the filing.",
    )
    text = source.text.text
    reading = _with(
        base,
        subject_name=("Northmarsh Kilns Ltd", text),
        subject_kind=(SubjectKind.COMPANY, text),
        age=None,
        city=None,
        jurisdiction=None,
        registration_id=None,
    ).model_copy(
        update={"named_associates": (Quoted(value="Ms Mira Holt", quote="Director Ms Mira Holt was also named"),)}
    )
    model = FakeModelClient({"article_facts": [reading]})
    requests = [party(firm, checks=("media",)), party(director, role="director", through=("C",), checks=())]

    result = await exercise(_world(source), requests, [firm, director], reader=_reader(model))

    assert result.media_outcome == "relevant"


async def test_article_retry_keeps_first_read_facts_when_first_name_is_surname_first():
    source, answer = story(name="Mira Holt")
    first = _with(answer, subject_name=("Holt, Mira", INVENTED))
    retry = _with(answer, age=None, city=None)
    model = FakeModelClient({"article_facts": [first, retry]})

    result = await _review(_world(source), model)

    assert result.media_outcome == "relevant"


async def test_article_matching_accepts_surname_first_name_in_article_text():
    source, answer = story(name="Holt, Mira", injection=" Court docket for Mira Holt.")
    model = FakeModelClient({"article_facts": [answer]})

    result = await _review(_world(source), model)

    assert result.media_outcome == "relevant"


async def test_article_reread_ignores_surname_first_difference_in_subject_name():
    article, first = story(name="Mira Holt", injection=" Filed under Holt, Mira in the docket.")
    world = _world(article)
    second = _with(first, subject_name=("Holt, Mira", "Filed under Holt, Mira in the docket."))
    previous = await _review(world, FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [second]})

    result = await _review(world, model, previous=previous, second_read_ids=("N",))

    assert result.disagreements == ()


# ---------- OP-63: the kind of offence ----------
UNCLEAR = {("article_offence_unclear", "N")}


@pytest.mark.parametrize(
    ("category", "outcome", "flags"),
    [
        pytest.param("financial_crime", "relevant", set(), id="covered"),
        pytest.param("other", "discounted", set(), id="other"),
        pytest.param(None, "discounted", UNCLEAR, id="unclear"),
    ],
)
async def test_run_uses_the_category_and_flags_an_unclear_one(category, outcome, flags):
    source, answer = story(offence="moving illicit cash", category=category)

    result = await _review(_world(source), FakeModelClient({"article_facts": [answer]}))

    assert (result.media_outcome, _flags(result)) == (outcome, flags)


@pytest.mark.parametrize(
    ("first", "second", "fields"),
    [
        pytest.param("fraud", "financial_crime", None, id="both-covered"),
        pytest.param("other", "fraud", ("offence",), id="now-covered"),
        pytest.param("other", None, ("offence",), id="now-unclear"),
    ],
)
async def test_reread_compares_only_whether_the_offence_is_covered(first, second, fields):
    source, answer = story(offence="false invoicing", category=first)
    again = story(offence="false invoicing", category=second)[1]
    text = source.text.text
    again = _with(again, **{name: text for name in type(again).model_fields if _stated(again, name)})
    previous = await _review(_world(source), FakeModelClient({"article_facts": [answer]}))
    model = FakeModelClient({"article_second_read": [again, again]})

    result = await _review(_world(source), model, previous=previous, second_read_ids=("N",))

    assert result.disagreements == ((Disagreement(source_id="N", fields=fields),) if fields else ())


def _stated(reading, name):
    return name not in ("named_associates", "covered_charges") and getattr(reading, name).value is not None


@pytest.mark.parametrize(
    ("first", "second", "flags"),
    [pytest.param("other", None, UNCLEAR, id="raised"), pytest.param(None, "other", set(), id="removed")],
)
async def test_reevaluate_articles_recomputes_the_unclear_offence(first, second, flags):
    from aml_agent.agents.articles import reevaluate_articles

    source, answer = story(offence="serious misconduct", category=first)
    subject = person("P", "Mira Holt")
    previous = await _review(_world(source), FakeModelClient({"article_facts": [answer]}))
    replacement = story(offence="serious misconduct", category=second)

    updated = reevaluate_articles(previous, {"N": replacement}, [party(subject)], {"P": subject})

    assert _flags(updated) == flags


async def test_article_keeps_its_complete_claim_when_only_the_category_is_missing():
    source, answer = story(offence="bribery", injection=" An earlier theft case was withdrawn.")
    text = source.text.text
    first = _with(answer, city=INVENTED)
    second = _with(
        answer, allegation=("theft", text), status=(AllegationStatus.WITHDRAWN, text), offence=(OffenceKind.OTHER, text)
    )
    model = FakeModelClient({"article_facts": [first, second]})

    result = await _review(_world(source), model)

    assert result.articles[0].reading == answer


async def test_article_second_answer_supplies_a_missing_category():
    source, answer = story(offence="false invoicing", category="fraud")
    model = FakeModelClient({"article_facts": [_with(answer, offence=INVENTED), answer]})

    result = await _review(_world(source), model)

    assert (result.media_outcome, _flags(result)) == ("relevant", set())


def _covered(result):
    return [item.value for item in result.articles[0].reading.covered_charges]


def _listing(reading, text, *charges):
    items = tuple(Quoted[str](value=charge, quote=text) for charge in charges)
    return reading.model_copy(update={"covered_charges": items})


LAUNDERING = "laundering the proceeds of drug sales"


@pytest.mark.parametrize("read_whole", [False, True], ids=["phrase-missed", "charge-not-listed"])
async def test_second_read_that_finds_another_open_charge_disagrees(read_whole):
    source, both = story(offence=f"wire fraud and {LAUNDERING}", category="fraud", charges=("wire fraud", LAUNDERING))
    text = source.text.text
    first = _listing(both if read_whole else _with(both, allegation=("wire fraud", text)), text, "wire fraud")
    previous = await _review(_world(source), FakeModelClient({"article_facts": [first]}))
    model = FakeModelClient({"article_second_read": [both]})

    result = await _review(_world(source), model, previous=previous, second_read_ids=("N",))

    field = "covered_charges" if read_whole else "allegation"
    assert result.disagreements == (Disagreement(source_id="N", fields=(field,)),)


async def test_article_second_answer_supplies_the_category_when_its_wording_is_longer():
    short = "passing the takings of a drugs ring"
    source, answer = story(offence=f"{short} through the accounts", category="financial_crime")
    first = _with(answer, allegation=(short, source.text.text), offence=INVENTED)
    model = FakeModelClient({"article_facts": [first, answer]})

    result = await _review(_world(source), model)

    assert (result.media_outcome, _flags(result)) == ("relevant", set())


@pytest.mark.parametrize(
    ("allegation", "first", "second", "kept"),
    [
        pytest.param("theft and bribery", (), ("bribery",), ["bribery"], id="added-by-the-retry"),
        pytest.param("theft and bribery", ("bribery",), ("bribery",), ["bribery"], id="listed-once"),
        pytest.param("theft and bribery", ("bribery",), ("theft and bribery",), ["bribery"], id="same-charge-longer"),
        pytest.param("arson and tax evasion", ("bribery",), ("tax evasion",), ["bribery"], id="another-allegation"),
    ],
)
async def test_article_covered_charges_stay_with_their_allegation(allegation, first, second, kept):
    source, answer = story(offence="theft and bribery", charges=first, injection=" See arson and tax evasion.")
    text = source.text.text
    retry = _listing(_with(answer, allegation=(allegation, text)), text, *second)
    model = FakeModelClient({"article_facts": [_with(answer, city=INVENTED), retry]})

    assert _covered(await _review(_world(source), model)) == kept


async def test_article_replaced_claim_brings_its_own_covered_charges():
    source, answer = story(offence="theft and bribery", charges=("bribery",), injection=" See arson and tax evasion.")
    text = source.text.text
    retry = _listing(_with(answer, allegation=("arson and tax evasion", text)), text, "tax evasion")
    model = FakeModelClient({"article_facts": [_with(answer, status=INVENTED), retry]})

    assert _covered(await _review(_world(source), model)) == ["tax evasion"]
