"""BP-09 report formatting and exceptional evidence in actual drafts."""

from fractions import Fraction

import pytest

from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.media import match_article
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import DocFacts, Document, GuardrailViolation, PolicyGap
from tests.unit.agents._articles import story
from tests.unit.agents._screening import person
from tests.unit.agents._writing import outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, case, decision, owner

SOURCES = CaseSources(POLICIES)


def test_note_counts_one_article_reviewed_for_two_subjects_once():
    source, reading = story()
    relevant = match_article(person("X", "Mira Holt"), source, reading, set())
    other = match_article(person("Y", "Leah Ross"), source, reading, set())
    facts = case(articles=(relevant, other), media_outcome="relevant")
    answer = decision(facts)

    note = build_draft(facts, answer, review_for(answer), CaseSources(POLICIES, articles=[source])).narrative

    assert "among 1 article." in note


def test_ownership_shares_are_decimal_percentages():
    facts = case(owners_by_entity={"X": [owner("OWNER", Fraction(75, 2))]})
    answer = decision(facts)

    note = build_draft(facts, answer, review_for(answer), SOURCES).narrative

    assert "holds 37.5% effective ownership" in note


def test_kyc_comparison_uses_the_same_decimal_shares():
    facts = case(
        kyc_differences=[
            {"subject_id": "X", "relation": "owner", "kind": "pct_differs", "kyc_pct": "51/2", "registry_pct": "101/4"}
        ]
    )
    answer = decision(facts)

    note = build_draft(facts, answer, review_for(answer), SOURCES).narrative

    assert "registry records 25.25% and KYC records 25.5%" in note


@pytest.mark.parametrize(
    "expected",
    [
        pytest.param("USD 1000.50", id="total-in-cents"),
        pytest.param("outflow was 87.46%", id="outflow-percentage"),
    ],
)
def test_funnel_inputs_are_formatted_for_the_note(expected):
    facts = case()
    answer = decision(facts)
    verdict = next(v for v in answer.verdicts if v.code == "funnel_activity")
    inputs = dict(
        verdict.inputs,
        total="2001/2",
        outflow_pct="175000/2001",
        individuals=6,
        credits=8,
        first_credit="2026-06-01",
        last_credit="2026-06-05",
        activity="inconsistent",
    )
    applied = verdict.model_copy(update={"status": "applies", "inputs": inputs})
    answer = answer.model_copy(update={"verdicts": (applied,), "reasons": (verdict.code,), "disposition": "escalate"})

    note = build_draft(facts, answer, review_for(answer), SOURCES).narrative

    assert expected in note


def _document(empty_reading, text):
    facts = case(documents=(DocFacts(doc_id="DOC", reading=empty_reading),))
    alert = facts.alert.model_copy(update={"documents": ("DOC",)})
    document = Document.model_validate({"doc_id": "DOC", "text": text})
    return facts.model_copy(update={"alert": alert}), CaseSources(POLICIES, documents=[document])


@pytest.mark.parametrize(
    ("text", "included"),
    [
        pytest.param("See attached.", False, id="too-short"),
        pytest.param("See attachment.", True, id="exactly-fifteen"),
    ],
)
def test_document_length_only_controls_whether_it_can_be_quoted(empty_reading, text, included):
    facts, sources = _document(empty_reading, text)
    answer = decision(facts)

    draft = build_draft(facts, answer, review_for(answer), sources)

    assert [c.quote for c in draft.citations if c.source_id == "DOC"] == ([text] if included else [])


def test_source_missing_entirely_is_not_a_short_document(empty_reading):
    facts, _ = _document(empty_reading, "See attached.")
    answer = decision(facts)

    with pytest.raises(GuardrailViolation):
        build_draft(facts, answer, review_for(answer), SOURCES)


def test_writer_keeps_a_dotted_company_suffix():
    facts = outage()
    answer = decision(facts)
    prose = prose_for_outage().model_copy(update={"reasoning": "Screening for Miremont S.A.R.L. failed."})

    note = build_draft(facts, answer, review_for(answer), SOURCES, prose=prose).narrative

    assert prose.reasoning in note


def test_company_suffix_does_not_hide_a_separate_report_claim():
    facts = outage()
    answer = decision(facts)
    prose = prose_for_outage().model_copy(update={"reasoning": "A S.A.R. was filed for Miremont S.A.R.L."})

    note = build_draft(facts, answer, review_for(answer), SOURCES, prose=prose).narrative

    assert "was filed" not in note


async def test_missing_birth_date_does_not_establish_an_age_conflict():
    from aml_agent.adapters.fakes import FakeModelClient, WorldBuilder
    from aml_agent.agents.articles import ArticleReader
    from aml_agent.contracts import UntrustedText
    from tests.unit.agents._screening import exercise, party
    from tests.unit.agents._writing import PROMPTS

    article, reading = story(city=None, age=65)
    bank = WorldBuilder()
    bank.article(article.headline.text, article.text.text, published=article.published, article_id=article.article_id)
    target = person("X", "Mira Holt", birth=None)
    model = FakeModelClient({"article_facts": [reading]})
    reader = ArticleReader(model, PROMPTS, UntrustedText(text="News policy", source_id="POL-SCREEN-2026"))
    screening = await exercise(bank, [party(target, checks=("media",))], [target], reader=reader)
    facts = case().model_copy(update={"screening": screening})
    answer = decision(facts)

    note = build_draft(facts, answer, review_for(answer), CaseSources(POLICIES, articles=[article])).narrative

    assert ("birth date" in note.lower(), "age differs" in note.lower()) == (True, False)


def test_saved_article_without_a_comparison_does_not_claim_an_age_conflict():
    from aml_agent.contracts import ArticleFacts

    article, reading = story(age=65, city=None)
    saved = ArticleFacts.model_validate(
        {
            "article_id": article.article_id,
            "subject_id": "X",
            "published": article.published,
            "reading": reading,
            "matched_identifiers": ["name"],
            "relevance": "discounted",
        }
    )
    facts = case(articles=(saved,), media_outcome="discounted")
    answer = decision(facts)

    draft = build_draft(facts, answer, review_for(answer), CaseSources(POLICIES, articles=[article]))

    assert "age differs" not in draft.narrative.lower()


def test_active_news_with_a_conflicting_age_identifies_the_difference():
    article, reading = story(city=None, age=65)
    item = match_article(person("X", "Mira Holt"), article, reading, set())
    facts = case(articles=(item,), media_outcome="discounted")
    answer = decision(facts)

    draft = build_draft(facts, answer, review_for(answer), CaseSources(POLICIES, articles=[article]))

    assert (draft.adverse_media, "age differs" in draft.narrative.lower(), "too few" in draft.narrative) == (
        "discounted",
        True,
        False,
    )


@pytest.mark.parametrize("kind", ["dispute", "gap"])
def test_note_identifies_the_actual_policy_behind_a_review_quote(kind):
    facts = outage()
    answer = decision(facts)
    policy_id = "POL-RETAIL-2026"
    retail = next(p.text.text for p in POLICIES if p.policy_id == policy_id)
    quote = next(line for line in retail.splitlines() if "Commercial accounts" in line)
    gap = PolicyGap(code=None, point="Check the scope.", quote=quote)
    review = review_for(answer, dispute=kind == "dispute", quote=quote, gaps=(gap,) if kind == "gap" else ())

    line = build_draft(facts, answer, review, SOURCES).narrative.splitlines()[1]

    assert policy_id in line


def test_note_cites_a_factual_policy_passage_when_the_rule_code_is_absent():
    from aml_agent.agents.citations import citations

    facts = outage()
    answer = decision(facts)
    policies = SOURCES.policy_texts(facts, answer)
    clause = "The analyst must record each unavailable search."
    policies["POL-SCREEN-2026"] = "# Revised procedure\n" + clause

    items = citations(facts, answer, SOURCES, policies)

    assert [c.quote for c in items if c.source_id == "POL-SCREEN-2026"] == [clause]


def test_article_without_a_supported_specific_quote_gets_a_neutral_citation():
    from aml_agent.contracts import Article

    source, reading = story()
    article = match_article(person("X", "Mira Holt"), source, reading, set())
    facts = case(articles=[article], media_outcome="relevant")
    answer = decision(facts)
    body = "The court has received additional documents."
    revised = Article.model_validate({**source.model_dump(), "text": body, "headline": "Court update"})
    sources = CaseSources(POLICIES, articles=[revised])

    draft = build_draft(facts, answer, review_for(answer), sources)

    assert [(c.quote, c.claim) for c in draft.citations if c.source_id == source.article_id] == [
        (body, f"This passage appears in article {source.article_id}.")
    ]
