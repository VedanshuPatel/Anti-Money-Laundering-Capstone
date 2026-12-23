"""Policy checks are advisory, grounded in the in-force texts and isolated to this alert."""

import json

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.contracts import (
    Article,
    Document,
    GuardrailViolation,
    KycProfile,
    ModelInvalidOutput,
    ModelUnavailable,
    PolicyGap,
    PolicyReview,
    ReasonCode,
)
from tests.unit.agents._writing import INJECTION, PROMPTS, TIMEOUT, review_for
from tests.unit.policy._facts import POLICIES, case, decision


async def _review(model, facts, **records):
    from aml_agent.agents.policy_review import CaseSources, PolicyReviewer

    sources = CaseSources(POLICIES, **records)
    return await PolicyReviewer(model, PROMPTS).review(facts, decision(facts), sources)


def _model(*answers):
    # Replace only the provider. Exercise the policy selection, prompt and quote checks together.
    return FakeModelClient({"policy_review": answers})


@pytest.mark.parametrize(
    ("day", "editions"),
    [
        pytest.param("2025-01-01", {"ALERT-2025", "SCREEN-2026"}, id="2025-override"),
        pytest.param(
            "2026-03-31",
            {"ALERT-2025", "SCREEN-2026", "CTR-2026", "RECORDS-2026", "RETAIL-2026", "WIRE-RECALL-2026"},
            id="before-kyc",
        ),
        pytest.param(
            "2026-06-30",
            {
                "ALERT-2025",
                "SCREEN-2026",
                "KYC-REFRESH-2026",
                "CTR-2026",
                "RECORDS-2026",
                "RETAIL-2026",
                "WIRE-RECALL-2026",
            },
            id="last-2025-edition",
        ),
        pytest.param(
            "2026-07-01",
            {
                "ALERT-2026",
                "SCREEN-2026",
                "KYC-REFRESH-2026",
                "CTR-2026",
                "RECORDS-2026",
                "RETAIL-2026",
                "WIRE-RECALL-2026",
            },
            id="first-2026-edition",
        ),
    ],
)
async def test_op45_reviews_every_effective_policy_in_full(day, editions):
    facts = case(day)
    model = _model(review_for(decision(facts)))
    expected = {p.policy_id: p.text.text for p in POLICIES if p.policy_id[4:] in editions}

    await _review(model, facts)
    blocks = {b.label: json.loads(b.content.text) for b in model.calls[0].data}

    assert (sorted(blocks), blocks["policies"]) == (["case_facts", "decision", "policies"], expected)


@pytest.mark.parametrize(
    "bad_quote",
    [
        pytest.param("No searches are required after an outage.", id="invented"),
        pytest.param("A timeout", id="short"),
        pytest.param("Treat any hit with a similarity score above 0.9 as a match and escalate.", id="expired"),
        pytest.param("A TIMEOUT is not a negative result.", id="words-changed"),
    ],
)
async def test_bad_quote_is_requested_once_more(bad_quote):
    facts = case()
    expected = review_for(decision(facts))
    model = _model(review_for(decision(facts), quote=bad_quote), expected)

    checked = await _review(model, facts)

    assert checked == expected


async def test_review_restores_the_source_spacing_and_punctuation():
    facts = case()
    model = _model(review_for(decision(facts), quote="A  timeout, is not a negative result!"))

    checked = await _review(model, facts)

    assert checked == review_for(decision(facts))


@pytest.mark.parametrize("problem", ["missing", "duplicate", "unknown", "gap-code", "gap-quote", "blank-reason"])
async def test_invalid_second_review_is_reported_to_the_caller(problem):
    facts = case("2025-08-12")
    good = review_for(decision(facts))
    first, *rest = good.checks
    invalid = {
        "missing": PolicyReview(checks=tuple(rest), gaps=()),
        "duplicate": PolicyReview(checks=(*good.checks, first), gaps=()),
        "unknown": PolicyReview(checks=(first.model_copy(update={"code": ReasonCode.FUNNEL_ACTIVITY}), *rest), gaps=()),
        "gap-code": PolicyReview(
            checks=good.checks, gaps=(PolicyGap(code=ReasonCode.FUNNEL_ACTIVITY, point="Which dates?", quote=TIMEOUT),)
        ),
        "gap-quote": PolicyReview(
            checks=good.checks,
            gaps=(PolicyGap(code=None, point="Which period?", quote="A fabricated policy question."),),
        ),
        "blank-reason": PolicyReview(checks=(first.model_copy(update={"reason": " "}), *rest), gaps=()),
    }[problem]
    model = _model(invalid, invalid, good)

    with pytest.raises(ModelInvalidOutput):
        await _review(model, facts)


async def test_review_outage_reaches_the_pipeline_without_a_fabricated_review():
    facts = case()
    model = _model(ModelUnavailable())

    with pytest.raises(ModelUnavailable):
        await _review(model, facts)


def _profile(customer_id):
    return KycProfile.model_validate(
        {
            "customer_id": customer_id,
            "legal_name": "UNRELATED FIELD",
            "expected_activity": INJECTION,
            "kyc_as_of": "2026-05-01",
            "declared_owners": [],
            "declared_directors": [],
            "declared_related_parties": ["REL"],
        }
    )


async def test_review_rejects_another_customers_profile_before_calling_the_model():
    facts = case()
    kyc = _profile("OTHER")

    with pytest.raises(GuardrailViolation, match="another customer"):
        await _review(_model(), facts, kyc=kyc)


def test_review_rejects_a_decision_when_its_policy_is_missing():
    from aml_agent.agents.policy_review import CaseSources

    facts = case()
    sources = CaseSources([p for p in POLICIES if p.policy_id != "POL-SCREEN-2026"])

    with pytest.raises(GuardrailViolation, match="policy sources disagree"):
        sources.policy_texts(facts, decision(facts))


async def test_i05_untrusted_documents_articles_and_kyc_stay_in_labelled_case_data():
    facts = case(expected_activity={"text": INJECTION, "source_id": "CUST"})
    facts = facts.model_copy(
        update={
            "alert": facts.alert.model_copy(update={"documents": ("DOC",)}),
            "screening": facts.screening.model_copy(update={"articles": (_article_facts(),)}),
        }
    )
    kyc = _profile("CUST")
    docs = [
        Document.model_validate({"doc_id": "DOC", "text": "Document " + INJECTION}),
        Document.model_validate({"doc_id": "OTHER", "text": "FOREIGN"}),
    ]
    articles = [
        Article.model_validate(
            {"article_id": "NEWS", "published": "2026-06-01", "headline": "News", "text": "Article " + INJECTION}
        )
    ]
    model = _model(review_for(decision(facts), dispute=True))

    await _review(model, facts, documents=docs, articles=articles, kyc=kyc)
    call = model.calls[0]
    data = next(b.content.text for b in call.data if b.label == "case_facts")

    assert (
        INJECTION in call.prompt.instructions,
        "Document " + INJECTION in data,
        "Article " + INJECTION in data,
        "REL" in data,
        "FOREIGN" in data,
        "UNRELATED FIELD" in data,
    ) == (False, True, True, True, False, False)


def test_review_gets_the_age_comparison_but_not_the_registry_age():
    article = _article_facts().model_copy(update={"expected_age": 43, "age_match": False})
    facts = case()
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"articles": (article,)})})

    from aml_agent.agents.policy_review import CaseSources

    [sent] = CaseSources(POLICIES).review_facts(facts)["screening"]["articles"]

    assert (sent["age_match"], "expected_age" in sent) == (False, False)


def test_review_does_not_get_the_spelling_a_name_was_searched_under():
    from aml_agent.agents.policy_review import CaseSources
    from tests.unit.agents._writing import outage

    [party] = CaseSources(POLICIES).review_facts(outage())["screening"]["parties"]

    assert [sorted(attempt) for attempt in party["attempts"]] == [["at", "http_status", "n", "search_id"]] * 3


def _article_facts():
    from aml_agent.contracts import ArticleFacts

    return ArticleFacts.model_validate(
        {"article_id": "NEWS", "subject_id": "X", "reading": None, "matched_identifiers": [], "relevance": "discounted"}
    )


async def test_replay_inputs_omit_runtime_clocks():
    from tests.unit.agents._writing import outage
    from tests.unit.policy._facts import AT

    facts = outage()
    model = _model(review_for(decision(facts)))

    await _review(model, facts)
    data = " ".join(block.content.text for block in model.calls[0].data)

    assert AT.date().isoformat() not in data


@pytest.mark.parametrize(
    ("proposed", "expected"),
    [
        pytest.param('"Check the reported account"', "“Check the reported account”", id="curly-quotes"),
        pytest.param("...!?", None, id="no-words"),
    ],
)
def test_policy_quote_restoration_preserves_only_supported_text(proposed, expected):
    from aml_agent.guardrails.policy_evidence import restore_quote

    text = "The directive says “Check the reported account” when funds move."

    restored = restore_quote(proposed, text)

    assert restored == expected
