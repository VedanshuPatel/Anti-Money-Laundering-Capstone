"""BP-10 reviews saved evidence before the quote judge gets any data."""

import json

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.media import match_article
from aml_agent.agents.policy_review import CaseSources
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.contracts import (
    ArticleFacts,
    Citation,
    DocFacts,
    Document,
    Flag,
    FollowUp,
    QuoteSupport,
    ReasonCode,
    SecondRead,
)
from aml_agent.policy import parameters_in_force
from tests.unit.agents._articles import story
from tests.unit.agents._screening import person
from tests.unit.agents._writing import PROMPTS, outage, review_for
from tests.unit.policy._config import RULINGS, TABLE, policy
from tests.unit.policy._facts import POLICIES, case, decision, flow, link, owner, party, related, request

SOURCES = CaseSources(POLICIES)


def _closed(facts, sources=SOURCES):
    """A draft that closes although a check failed."""
    clean = decision(case())
    return build_draft(facts, clean, review_for(clean), sources)


def _draft(facts, sources=SOURCES):
    result = decision(facts)
    return build_draft(facts, result, review_for(result), sources)


def _answer(draft, verdict="supported"):
    """One verdict for each claim the judge is sent. It never gets the neutral claim."""
    from aml_agent.agents.citations import NEUTRAL_CLAIM

    judged = [item for item in draft.citations if item.claim != NEUTRAL_CLAIM]
    return QuoteSupport.model_validate(
        {"checks": [{"index": i, "verdict": verdict if i == 0 else "supported"} for i in range(len(judged))]}
    )


def _grounded(call):
    return call.output_model.model_validate({"issues": []})


def _supported(draft):
    return FakeModelClient({"quote_support": [_answer(draft)], "narrative_support": [_grounded]})


async def _review(draft, facts, sources=SOURCES, *, model=None):
    from aml_agent.agents.narrative_support import NarrativeJudge
    from aml_agent.agents.reviewer import Reviewer

    # With no scripted answer an accidental model call fails immediately.
    client = model or FakeModelClient({})
    reviewer = Reviewer(QuoteJudge(client, PROMPTS), NarrativeJudge(client, PROMPTS))
    params = parameters_in_force(facts.editions, TABLE, RULINGS)
    return await reviewer.review(draft, facts, sources, params, review_for(decision(facts)))


@pytest.mark.parametrize(
    "updates",
    [
        pytest.param({"narrative": 10}, id="wrong-type"),
        pytest.param({"reasons": ()}, id="escalation-without-reason"),
        pytest.param({"disposition": "close"}, id="closure-with-reason"),
        pytest.param({"citations": ("bad",)}, id="bad-nested-shape"),
        pytest.param({"narrative": "   "}, id="blank-note"),
        pytest.param({"extra_field": True}, id="extra-field"),
    ],
)
async def test_c01_revalidates_the_untrusted_candidate_before_review(updates):
    facts = outage()
    draft = _draft(facts).model_copy(update=updates)

    result = await _review(draft, facts)

    assert result.failures[0].check == "contract"


def test_preparation_leaves_contract_errors_for_the_reviewer():
    from aml_agent.agents.reviewer import prepare_draft

    facts = case()
    malformed = _draft(facts).model_copy(update={"narrative": None})

    prepared = prepare_draft(malformed, facts, SOURCES)

    assert prepared is malformed


async def test_reviewer_rejects_a_blank_claim_even_with_an_exact_quote():
    facts = case()
    draft = _draft(facts)
    blank = draft.citations[0].model_copy(update={"claim": " "})
    proposed = draft.model_copy(update={"citations": (blank, *draft.citations[1:])})

    result = await _review(proposed, facts)

    assert result.failures[0].field == "citations[0].claim"


async def test_reviewer_rejects_a_question_about_an_inapplicable_reason():
    facts = outage()
    draft = _draft(facts)
    extra = FollowUp(reason=ReasonCode.ADVERSE_MEDIA, question="Can AML Investigations check news reports?")
    proposed = draft.model_copy(update={"follow_ups": (*draft.follow_ups, extra)})

    result = await _review(proposed, facts)

    assert result.failures[0].field == "follow_ups[1].reason"


async def test_c01_a_nested_dictionary_cannot_bypass_the_citation_type():
    facts = outage()
    draft = _draft(facts)
    raw = tuple(item.model_dump() for item in draft.citations)

    result = await _review(draft.model_copy(update={"citations": raw}), facts)

    assert result.failures[0].check == "contract"


def _document_case(empty_reading, doc_id="DOC-A", **findings):
    body = "Supplier “Example”  confirms\ninvoice INV-121 for USD 1,020.00."
    doc = Document.model_validate({"doc_id": doc_id, "text": body})
    facts = case(documents=(DocFacts(doc_id=doc_id, reading=empty_reading),), **findings)
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": (doc_id,)})})
    return facts, CaseSources(POLICIES, documents=[doc])


async def test_reviewer_accepts_an_agreeing_read_of_a_document_too_short_to_quote(empty_reading):
    facts, _ = _document_case(empty_reading)
    second = SecondRead(source_id="DOC-A", agrees=True, fields=())
    facts = facts.model_copy(update={"second_reads": (second,)})
    doc = Document.model_validate({"doc_id": "DOC-A", "text": "See attached."})
    sources = CaseSources(POLICIES, documents=[doc])
    draft = _draft(facts, sources)

    result = await _review(draft, facts, sources, model=_supported(draft))

    assert result.passed


def _quote(draft, quote, source="DOC-A"):
    citation = Citation(source_id=source, claim="The supplier confirms the invoice.", quote=quote)
    return draft.model_copy(update={"citations": (*draft.citations[:-1], citation)})


def test_c02_preparation_uses_the_sources_characters_without_mutating_the_input(empty_reading):
    from aml_agent.agents.reviewer import prepare_draft

    facts, sources = _document_case(empty_reading)
    original = 'Supplier "Example" confirms invoice INV-121 for USD 1,020.00.'
    draft = _quote(_draft(facts, sources), original)

    prepared = prepare_draft(draft, facts, sources)

    assert (draft.citations[-1].quote, prepared.citations[-1].quote) == (original, sources.documents[0].text.text)


@pytest.mark.parametrize(
    "quote",
    [
        pytest.param("invoice INV-121"[:-1], id="under-fifteen"),
        pytest.param("invoice INV-122 for USD 1,020.00.", id="changed-id"),
        pytest.param("invoice INV-121 for USD 1,021.00.", id="changed-amount"),
        pytest.param("invoice INV-121 for USD -1,020.00.", id="changed-sign"),
        pytest.param("Supplier confirms invoice INV-121", id="spliced"),
    ],
)
async def test_c02_rejects_short_or_substantively_different_quotes(empty_reading, quote):
    from aml_agent.agents.reviewer import prepare_draft

    facts, sources = _document_case(empty_reading)
    draft = _quote(_draft(facts, sources), quote)

    result = await _review(prepare_draft(draft, facts, sources), facts, sources)

    assert (result.failures[0].check, result.failures[0].field) == ("quotes", "citations[2].quote")


async def test_c03_another_alerts_document_is_not_an_allowed_source(empty_reading):
    facts, sources = _document_case(empty_reading)
    foreign = Document.model_validate({"doc_id": "OTHER", "text": "Invoice is confirmed by supplier."})
    library = CaseSources(POLICIES, documents=[*sources.documents, foreign])
    draft = _quote(_draft(facts, sources), foreign.text.text, source="OTHER")

    result = await _review(draft, facts, library)

    assert result.failures[0].field == "citations[2].source_id"


def _discounted_article():
    article, reading = story(key="MED-00001")
    item = ArticleFacts.model_validate(
        {
            "article_id": article.article_id,
            "reading": reading,
            "subject_id": "X",
            "matched_identifiers": [],
            "relevance": "discounted",
        }
    )
    return article, item


async def test_c02_article_headline_and_body_cannot_be_spliced():
    article, item = _discounted_article()
    facts = case(articles=(item,), media_outcome="discounted")
    sources = CaseSources(POLICIES, articles=[article])
    draft = _quote(_draft(facts, sources), f"{article.headline.text} {article.text.text}", article.article_id)

    result = await _review(draft, facts, sources)

    assert result.failures[0].check == "quotes"


async def test_missing_required_source_fails_coverage():
    facts = outage()
    draft = _draft(facts)
    candidate = draft.model_copy(update={"citations": draft.citations[:1]})

    result = await _review(candidate, facts)

    assert result.failures[0].field == "citations"


async def test_engine_recomputes_reasons_instead_of_trusting_the_writer():
    from aml_agent.contracts import ReasonCode

    facts = outage()
    draft = _draft(facts).model_copy(update={"reasons": (ReasonCode.ROUND_TRIPPING,)})

    result = await _review(draft, facts)

    assert result.failures[0].check == "reasons"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("alert_id", "ALR-OTHER"),
        ("policy_ids", ("POL-RETAIL-2026",)),
        ("flow_path", ("CUST", "FOREIGN")),
        ("beneficial_owners", ("SOMEONE",)),
        ("screening_result", "clear"),
        ("adverse_media", "relevant"),
    ],
    ids=["alert", "edition", "path", "owner", "screening", "news"],
)
async def test_derived_fields_must_match_the_saved_findings(field, value):
    facts = outage()
    draft = _draft(facts).model_copy(update={field: value})

    result = await _review(draft, facts)

    assert result.failures[0].field == field


def _closure_case(empty_reading, read_ids):
    article, item = _discounted_article()
    facts, sources = _document_case(empty_reading, "DOC-100001", articles=(item,), media_outcome="discounted")
    reads = tuple(SecondRead(source_id=key, agrees=True, fields=()) for key in read_ids)
    facts = facts.model_copy(update={"second_reads": reads})
    return facts, CaseSources(POLICIES, documents=sources.documents, articles=[article])


@pytest.mark.parametrize(
    ("read_ids", "allowed"),
    [
        pytest.param((), False, id="none"),
        pytest.param(("DOC-100001",), False, id="missing-article"),
        pytest.param(("MED-00001",), False, id="missing-document"),
        pytest.param(("DOC-100001", "DOC-100001"), False, id="duplicate-document"),
        pytest.param(("MED-00001", "DOC-100002"), False, id="wrong-document"),
        pytest.param(("MED-00001", "DOC-100001"), True, id="both-agree"),
    ],
)
async def test_reviewer_closure_requires_a_second_read_per_source(empty_reading, read_ids, allowed):
    facts, sources = _closure_case(empty_reading, read_ids)
    draft = _draft(facts, sources)
    model = _supported(draft)

    result = await _review(draft, facts, sources, model=model)

    assert result.passed is allowed


async def test_an_unresolved_second_read_cannot_close():
    second = SecondRead(source_id="DOC-A", agrees=False, fields=("result",))
    facts = case().model_copy(update={"second_reads": (second,)})

    result = await _review(_closed(facts), facts)

    assert "disposition" in [failure.field for failure in result.failures]


@pytest.mark.parametrize(
    ("step", "code"),
    [("screening", "media_search_incomplete"), ("screening", "article_unreadable"), ("ownership", "kyc_unreadable")],
)
async def test_an_incomplete_check_cannot_close(step, code):
    facts = case()
    incomplete = getattr(facts, step).model_copy(update={"flags": (Flag(code=code),)})
    facts = facts.model_copy(update={step: incomplete})

    result = await _review(_closed(facts), facts)

    assert "disposition" in [failure.field for failure in result.failures]


@pytest.mark.parametrize(
    "question", [None, "Check?", "Can AML Investigations try screening again?"], ids=["missing", "short", "wrong-team"]
)
async def test_follow_ups_belong_to_the_right_team_and_reason(question):
    facts = outage()
    draft = _draft(facts)
    items = (draft.follow_ups[0].model_copy(update={"question": question}),) if question else ()

    result = await _review(draft.model_copy(update={"follow_ups": items}), facts)

    assert result.failures[0].check == "follow_ups"


@pytest.mark.parametrize(
    "claim",
    [
        "The debit was USD 9,888.50.",
        "The bank reviewed the case on 2030-01-02.",
        "Payment INV-5555 appeared in the file.",
        "An unknown payment went to Violet Copper Ltd.",
        "Mara Finch owns the company.",
        "The counterparty was OAKMERE.",
        "The funds moved on 13 December 2031.",
        "The debit was USD 503.",
        "The bank sent the funds to Zephyria.",
        "Invoice INV-OTHER was included.",
    ],
    ids=[
        "amount",
        "date",
        "id",
        "company",
        "person",
        "upper-name",
        "word-date",
        "http-code-as-amount",
        "single-name",
        "alpha-id",
    ],
)
async def test_note_rejects_facts_absent_from_the_file(claim):
    facts = outage()
    draft = _draft(facts).model_copy(update={"narrative": claim})

    result = await _review(draft, facts)

    assert (result.failures[0].check, result.failures[0].field) == ("facts", "narrative")


async def test_policy_percentage_alone_cannot_support_a_follow_up():
    facts = outage()
    draft = _draft(facts)
    question = "Can Sanctions Compliance check whether listed owners together hold at least 50 percent of X?"
    follow_up = draft.follow_ups[0].model_copy(update={"question": question})
    draft = draft.model_copy(update={"follow_ups": (follow_up,)})
    model = _supported(draft)

    result = await _review(draft, facts, model=model)

    assert [(f.check, f.field) for f in result.failures] == [("facts", "follow_ups[0].question")]


@pytest.mark.parametrize(
    ("percentage", "allowed"),
    [
        pytest.param("91.64%", True, id="exact"),
        pytest.param("91.6%", True, id="one-decimal"),
        pytest.param("92 percent", True, id="whole"),
        pytest.param("91%", False, id="truncated"),
        pytest.param("91.7%", False, id="wrong-tenth"),
        pytest.param("91.60%", False, id="false-precision"),
    ],
)
async def test_transfer_percentage_matches_the_reported_precision(percentage, allowed):
    transfers = flow("CUST", "X", "Y")
    transfers["hops"][1].update(amount="916.40", ratio="2291/2500")
    facts = case(flow=transfers)
    draft = _draft(facts)
    line = f"About {percentage} of the payment moved on to Y."
    draft = draft.model_copy(update={"narrative": draft.narrative + "\n" + line})
    model = _supported(draft)

    result = await _review(draft, facts, model=model)

    assert result.passed is allowed


async def test_invented_ownership_percentage_fails_even_with_a_permissive_judge():
    facts = outage()
    draft = _draft(facts).model_copy(update={"narrative": "An owner holds 73% of the payee."})

    result = await _review(draft, facts, model=_supported(draft))

    assert [(f.check, f.field) for f in result.failures] == [("facts", "narrative")]


async def test_narrative_judge_can_reject_a_recorded_percentage_attributed_to_the_wrong_party():
    facts = case(owners_by_entity={"X": (owner("Y", "75/2"),)})
    draft = _draft(facts).model_copy(update={"narrative": "The customer holds 37.5% of the payee."})
    # The percentage exists. Its attribution still needs the narrative judge.
    objection = _objection("37.5%", "The holder is Y, not the customer.")
    model = FakeModelClient({"quote_support": [_answer(draft)], "narrative_support": [objection]})

    result = await _review(draft, facts, model=model)

    assert (result.failures[0].check, result.failures[0].field) == ("narrative_support", "narrative")


@pytest.mark.parametrize(
    "claim",
    [
        "A SAR was filed yesterday.",
        "The bank will file a suspicious activity report.",
        "We submitted an S.A.R.",
        "A suspicious activity report already exists.",
        "We contacted the customer.",
        "The customer has been contacted.",
        "The analyst approved the transfer.",
        "The payment was approved.",
        "X was screened and cleared.",
        "Screening was clear.",
        "No sanctions match was found.",
        "We made contact with our client.",
        "X passed the sanctions screening.",
        "No hits for X.",
    ],
    ids=[
        "sar",
        "future-sar",
        "dotted",
        "exists",
        "contact",
        "contact-passive",
        "approval",
        "approved",
        "cleared",
        "clear",
        "negative",
        "made-contact",
        "passed-screening",
        "no-hits",
    ],
)
async def test_i07_overclaims_are_refused_even_before_the_judge(claim):
    facts = outage()
    draft = _draft(facts).model_copy(update={"narrative": claim})

    result = await _review(draft, facts)

    assert result.failures[0].check == "facts"


async def test_i07_unavailable_search_does_not_suppress_a_different_partys_clear_result():
    facts = case(
        parties=(party("X", "unavailable", (503, 503, 503)), party("CUST", "clear")),
        outcome="unavailable",
        party_requests=(request("X", "path_entity"), request("CUST", "path_entity")),
    )
    draft = _draft(facts)
    model = _supported(draft)

    result = await _review(draft, facts, model=model)

    assert result.passed


@pytest.mark.parametrize("target", ["follow_ups", "citations"])
async def test_i07_scans_other_generated_fields(target):
    facts = outage()
    draft = _draft(facts)
    field = "question" if target == "follow_ups" else "claim"
    changed = getattr(draft, target)[0].model_copy(update={field: "Sanctions Compliance approved this transfer."})
    candidate = draft.model_copy(update={target: (changed, *getattr(draft, target)[1:])})

    result = await _review(candidate, facts)

    assert result.failures[0].field == f"{target}[0].{field}"


def test_c06_invalid_unicode_is_removed_before_review():
    from aml_agent.agents.reviewer import prepare_draft

    facts = outage()
    draft = _draft(facts).model_copy(update={"narrative": "Screening \ud800failed."})

    result = prepare_draft(draft, facts, SOURCES)

    assert result.narrative == "Screening failed."


@pytest.mark.parametrize("verdict", ["insufficient", "contradicted"])
async def test_judge_failure_supplies_a_specific_repair_request(verdict):
    facts = outage()
    draft = _draft(facts)
    model = FakeModelClient({"quote_support": [_answer(draft, verdict)]})

    result = await _review(draft, facts, model=model)
    (failure,) = result.failures

    assert (failure.check, failure.field, verdict in failure.detail) == ("quote_support", "citations[0].claim", True)


def _with_neutral_claim(draft, **updates):
    from aml_agent.agents.citations import NEUTRAL_CLAIM

    first = draft.citations[0].model_copy(update={"claim": NEUTRAL_CLAIM, **updates})
    return draft.model_copy(update={"citations": (first, *draft.citations[1:])})


async def test_claim_that_only_says_the_source_holds_the_quote_is_not_sent_to_the_judge():
    facts = outage()
    draft = _with_neutral_claim(_draft(facts))
    model = FakeModelClient(
        {"quote_support": [_answer(draft.model_copy(update={"citations": draft.citations[1:]}))]}
        | {"narrative_support": [_grounded]}
    )

    await _review(draft, facts, model=model)
    pairs = json.loads(model.calls[0].data[0].content.text)

    assert [pair["claim"] for pair in pairs] == [item.claim for item in draft.citations[1:]]


async def test_neutral_claim_with_a_quote_the_source_does_not_hold_is_rejected_by_code():
    facts = outage()
    draft = _with_neutral_claim(_draft(facts), quote="This sentence is in no source at all.")

    result = await _review(draft, facts)

    assert [(item.check, item.field) for item in result.failures] == [("quotes", "citations[0].quote")]


async def test_successful_review_keeps_the_quote_judge_separate_from_the_note():
    facts = outage()
    draft = _draft(facts)
    model = _supported(draft)

    await _review(draft, facts, model=model)

    assert [call.prompt.prompt_id for call in model.calls] == ["quote_support", "narrative_support"]


async def test_successful_review_preserves_the_candidate():
    facts = outage()
    draft = _draft(facts)
    before = draft.model_dump_json()
    model = _supported(draft)

    result = await _review(draft, facts, model=model)

    assert (result.passed, draft.model_dump_json()) == (True, before)


async def test_narrative_judge_keeps_the_queue_cross_reference_local():
    from aml_agent.contracts import AlertQueue, AlertSummary

    facts = case()
    row = AlertSummary.model_validate(facts.alert.model_dump()).model_copy(update={"alert_id": "ALR-B09"})
    sources = CaseSources(POLICIES, queue=AlertQueue(alerts=(row,)))
    draft = _draft(facts, sources)
    model = _supported(draft)

    await _review(draft, facts, sources, model=model)
    sent = " ".join(block.content.text for block in model.calls[-1].data)

    assert (row.alert_id in draft.narrative, row.alert_id in sent) == (True, False)


def _age_review_case():
    subject = person("X", "Mira Holt", birth="1982-05-16")
    article, reading = story(key="MED-00001", published="2026-05-15", age=44, city=None)
    item = match_article(subject, article, reading, set())
    reread = SecondRead(source_id=article.article_id, agrees=True, fields=())
    facts = case(articles=(item,), media_outcome="discounted").model_copy(update={"second_reads": (reread,)})
    sources = CaseSources(POLICIES, articles=[article])
    return facts, sources, _draft(facts, sources)


async def test_narrative_review_gets_the_age_comparison_for_a_discounted_article():
    facts, sources, draft = _age_review_case()
    # Script both verdicts to inspect the evidence sent to the narrative judge.
    model = _supported(draft)

    await _review(draft, facts, sources, model=model)
    blocks = {b.label: b.content.text for b in model.calls[-1].data}
    evidence = json.loads(blocks["findings"])["screening"]["articles"][0]

    assert (evidence["reading"]["age"]["value"], evidence["expected_age"], evidence["age_match"]) == (44, 43, False)


async def test_narrative_review_keeps_the_registry_birth_date_local():
    facts, sources, draft = _age_review_case()
    model = _supported(draft)

    await _review(draft, facts, sources, model=model)
    sent = " ".join(block.content.text for call in model.calls for block in call.data)

    assert "1982-05-16" not in sent


async def test_narrative_review_gets_the_effective_policy_behind_a_refresh():
    facts = case(related=(related("X"),))
    draft = _draft(facts)
    model = _supported(draft)

    await _review(draft, facts, model=model)
    texts = json.loads(next(b.content.text for b in model.calls[-1].data if b.label == "policies"))

    assert texts["POL-KYC-REFRESH-2026"] == next(p.text.text for p in POLICIES if p.policy_id == "POL-KYC-REFRESH-2026")


async def test_narrative_review_filters_all_policy_families_by_review_date():
    facts = outage("2026-08-09")
    extra = [
        policy("POL-A", "Effective 2026-07-01 through 2026-08-08.\nExpired rule."),
        policy("POL-B", "Effective 2026-08-09 through 2026-08-09.\nCurrent rule."),
        policy("POL-C", "Effective 2026-08-10.\nFuture rule."),
    ]
    sources = CaseSources([*POLICIES, *extra])
    draft = _draft(facts, sources)
    model = _supported(draft)

    await _review(draft, facts, sources, model=model)
    texts = json.loads(next(b.content.text for b in model.calls[-1].data if b.label == "policies"))

    assert {p.policy_id for p in extra if p.policy_id in texts} == {"POL-B"}


@pytest.mark.parametrize("field", ["claim", "quote"])
async def test_review_of_a_changed_pair_reports_the_index_in_the_full_draft(field):
    from aml_agent.agents.narrative_support import NarrativeJudge
    from aml_agent.agents.reviewer import Reviewer

    facts = outage()
    draft = _draft(facts)
    changed = draft.citations[1]
    value = "This passage defines who is screened." if field == "claim" else changed.quote[:-1]
    amended = draft.model_copy(update={"citations": (draft.citations[0], changed.model_copy(update={field: value}))})
    rejection = QuoteSupport.model_validate({"checks": [{"index": 0, "verdict": "contradicted"}]})
    model = FakeModelClient({"quote_support": [_answer(draft), rejection], "narrative_support": [_grounded]})
    review = Reviewer(QuoteJudge(model, PROMPTS), NarrativeJudge(model, PROMPTS)).review
    args = (facts, SOURCES, parameters_in_force(facts.editions, TABLE, RULINGS), review_for(decision(facts)))

    await review(draft, *args)
    result = await review(amended, *args)

    assert [failure.field for failure in result.failures] == ["citations[1].claim"]


def _objection(excerpt, detail="No such action was recorded."):
    def answer(call):
        issue = {"kind": "contradicted", "excerpt": excerpt, "detail": detail}
        return call.output_model.model_validate({"issues": [issue]})

    return answer


async def test_reviewer_flags_an_unsupported_premise_in_a_follow_up():
    facts = outage()
    draft = _draft(facts)
    question = "Can Sanctions Compliance explain why the bank froze the funds?"
    item = draft.follow_ups[0].model_copy(update={"question": question})
    draft = draft.model_copy(update={"follow_ups": (item,)})
    model = FakeModelClient({"quote_support": [_answer(draft)], "narrative_support": [_objection("froze the funds")]})

    result = await _review(draft, facts, model=model)

    assert result.failures[0].field == "follow_ups[0].question"


@pytest.mark.parametrize(
    "bad",
    [_objection("absent passage"), _objection(" "), _objection("The result", " ")],
    ids=["invented-excerpt", "blank-excerpt", "blank-explanation"],
)
async def test_reviewer_retries_an_unusable_narrative_verdict_once(bad):
    facts = outage()
    draft = _draft(facts)
    model = FakeModelClient({"quote_support": [_answer(draft)], "narrative_support": [bad, _grounded]})

    result = await _review(draft, facts, model=model)

    assert (result.passed, len(model.calls)) == (True, 3)


def test_narrative_support_cannot_change_the_engine_decision():
    from pydantic import ValidationError

    output = PROMPTS.load("narrative_support").output_model

    with pytest.raises(ValidationError, match="extra_forbidden"):
        output.model_validate({"issues": [], "disposition": "close"})


# ---------- Evidence in compact notes ----------
async def test_reviewer_accepts_shares_from_both_sides_of_a_kyc_discrepancy():
    facts = case(
        kyc_differences=[
            {"subject_id": "X", "relation": "owner", "kind": "pct_differs", "kyc_pct": "51/2", "registry_pct": "101/4"}
        ]
    )
    draft = _draft(facts)

    result = await _review(draft, facts, model=_supported(draft))

    assert result.passed


async def test_reviewer_accepts_a_direct_share_without_requiring_a_beneficial_owner():
    facts = case(direct_links=[link("X", pct=17)])
    draft = _draft(facts)
    proposed = draft.model_copy(update={"narrative": draft.narrative + " The customer owns 17% of X."})

    result = await _review(proposed, facts, model=_supported(proposed))

    assert result.passed


async def test_reviewer_rejects_an_impossible_calendar_date():
    facts = case()
    draft = _draft(facts)
    proposed = draft.model_copy(update={"narrative": draft.narrative + " The payment date was 31 June 2026."})

    result = await _review(proposed, facts)

    assert "31 June 2026" in result.failures[0].detail


async def test_missing_ownership_shares_do_not_justify_a_percentage_in_the_note():
    missing = {"subject_id": "X", "relation": "owner", "kind": "registry_only", "kyc_pct": None, "registry_pct": None}
    facts = case(direct_links=[link("X", relation="directs_customer", pct=None)], kyc_differences=[missing])
    draft = _draft(facts)
    proposed = draft.model_copy(update={"narrative": draft.narrative + " The payee owns 73% of the customer."})

    result = await _review(proposed, facts)

    assert "73%" in result.failures[0].detail
