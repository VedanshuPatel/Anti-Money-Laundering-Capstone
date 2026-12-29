"""The engine owns the decision. Prose, disputes and model failures cannot rewrite it."""

import json

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import (
    ArticleFacts,
    Document,
    FollowUp,
    GuardrailViolation,
    ModelRefused,
    ModelUnavailable,
    PolicyGap,
    ReasonCode,
    VerdictStatus,
)
from tests.unit.agents._articles import story
from tests.unit.agents._writing import PROMPTS, TIMEOUT, outage, prose_for_outage, review_for
from tests.unit.policy._config import edited
from tests.unit.policy._facts import POLICIES, case, decision, related, request

SOURCES = CaseSources(POLICIES)
SANCTIONS = "Sanctions Compliance"
AML = "AML Investigations"


def _draft(facts, *, sources=SOURCES, review=None, prose=None):
    from aml_agent.agents.case_writer import build_draft

    answer = decision(facts)
    return build_draft(facts, answer, review or review_for(answer), sources, prose=prose)


def _writer(model):
    from aml_agent.agents.case_writer import CaseWriter

    return CaseWriter(model, PROMPTS)


# ---------- V-01 ----------
@pytest.mark.parametrize("facts", [pytest.param(case(), id="closure"), pytest.param(outage(), id="escalation")])
def test_v01_dispute_changes_only_the_note(facts):
    answer = decision(facts)
    original = _draft(facts)
    dispute = review_for(answer, dispute=True)

    revised = _draft(facts, review=dispute)

    assert revised.model_copy(update={"narrative": original.narrative}) == original


@pytest.mark.parametrize(
    ("facts", "status", "route"),
    [
        pytest.param(case(), "does_not_apply", "no escalation", id="closure"),
        pytest.param(outage(), "applies", SANCTIONS, id="escalation"),
    ],
)
def test_dispute_immediately_follows_the_recommendation(facts, status, route):
    review = review_for(decision(facts), dispute=True)

    draft = _draft(facts, review=review)
    opening, dispute = draft.narrative.splitlines()[:2]

    assert (
        draft.disposition in opening.lower(),
        route in opening,
        TIMEOUT in dispute,
        status in dispute,
        "Review the number of failed searches." in dispute,
    ) == (True, True, True, True, True)


def test_policy_gap_without_a_code_keeps_the_engine_decision():
    facts = case()
    gap = PolicyGap(code=None, point="Who checks service recovery?", quote=TIMEOUT)
    review = review_for(decision(facts), gaps=(gap,))

    line = _draft(facts, review=review).narrative.splitlines()[1]

    assert (gap.point in line, TIMEOUT in line, "close" in line) == (True, True, True)


# ---------- OP-25 ----------
@pytest.mark.parametrize("day", ["2025-09-01", "2026-08-09"], ids=["2025", "2026"])
@pytest.mark.parametrize(
    ("reason", "team"),
    [
        pytest.param("payee_authority", AML, id="authority"),
        pytest.param("round_tripping", AML, id="round-trip"),
        pytest.param("undisclosed_related_party", AML, id="undisclosed"),
        pytest.param("funnel_activity", AML, id="funnel"),
        pytest.param("adverse_media", AML, id="media"),
        pytest.param("sanctions_exposure", SANCTIONS, id="sanctions"),
        pytest.param("listed_party_interest", SANCTIONS, id="interest"),
        pytest.param("screening_unavailable", SANCTIONS, id="unavailable"),
    ],
)
def test_op25_every_reason_has_a_routed_question(day, reason, team):
    from aml_agent.agents.case_writer import build_draft

    facts = case(day)
    plain = decision(facts)
    verdicts = tuple(
        v.model_copy(update={"status": VerdictStatus.APPLIES}) if v.code == reason else v for v in plain.verdicts
    )
    answer = plain.model_copy(
        update={
            "reasons": (ReasonCode(reason),),
            "disposition": decision(outage()).disposition,
            "verdicts": verdicts,
        }
    )

    draft = build_draft(facts, answer, review_for(answer), SOURCES)
    (question,) = draft.follow_ups

    assert (
        question.reason,
        team in question.question,
        len(question.question.strip()) >= 15,
        team in draft.narrative.splitlines()[0],
    ) == (reason, True, True, True)


def test_both_teams_and_kyc_refresh_appear_for_mixed_reasons():
    facts = outage()
    ownership = case(related=(related("X"),)).ownership
    facts = facts.model_copy(update={"ownership": ownership})

    draft = _draft(facts)
    opening = draft.narrative.splitlines()[0]

    assert (SANCTIONS in opening, AML in opening, "KYC refresh" in opening, {q.reason for q in draft.follow_ups}) == (
        True,
        True,
        True,
        {"undisclosed_related_party", "screening_unavailable"},
    )


# ---------- Factual note and citations ----------
def test_note_records_search_and_transaction_evidence_even_during_outage():
    facts = outage()

    note = _draft(facts).narrative

    assert all(
        s in note
        for s in (
            "2026-07-10",
            "TX-1",
            "1000",
            "CUST",
            "X",
            "L1",
            "2026-12-21",
            "503",
            "unavailable",
            "POL-ALERT-2026",
            "POL-SCREEN-2026",
        )
    )


def test_op09_unresolved_company_is_near_the_top_without_an_extra_reason():
    from aml_agent.contracts import Flag

    facts = case(party_requests=(request("X", "path_entity"),))
    flag = Flag(code="screening_company_list_identifiers_missing", subject_id="X")
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"flags": (flag,)})})

    draft = _draft(facts)
    question = draft.narrative.splitlines()[1]

    assert (
        draft.reasons,
        draft.follow_ups,
        "X" in question,
        "registration" in question,
        "jurisdiction" in question,
        "?" in question,
    ) == ((), (), True, True, True, True)


def _conflict(empty_reading):
    from aml_agent.contracts import DocFacts

    docs, records = [], []
    for doc_id, status in (("DOC-A", "confirmed"), ("DOC-B", "withdrawn")):
        quote = f"Authority for invoice INV-1 was {status} by the supplier."
        reading = empty_reading.model_dump()
        reading["result"] = {"value": status, "quote": quote}
        docs.append(DocFacts(doc_id=doc_id, reading=type(empty_reading).model_validate(reading)))
        records.append(Document.model_validate({"doc_id": doc_id, "text": "Accounts department. " + quote}))
    article, reading = story(key="NEWS")
    news = ArticleFacts.model_validate(
        {
            "article_id": "NEWS",
            "subject_id": "X",
            "reading": reading,
            "matched_identifiers": ["age", "city"],
            "relevance": "relevant",
            "published": article.published,
        }
    )
    facts = case(documents=docs, articles=(news,), media_outcome="relevant")
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": ("DOC-A", "DOC-B")})})
    return facts, CaseSources(POLICIES, records, [article])


def test_citations_cover_both_sides_of_conflict_and_article_from_exact_sources(empty_reading):
    facts, sources = _conflict(empty_reading)
    library = {p.policy_id: p.text.text for p in POLICIES}
    library.update(sources.document_texts(facts))
    library["NEWS"] = sources.articles[0].text.text

    draft = _draft(facts, sources=sources)
    valid = {
        c.source_id
        for c in draft.citations
        if c.claim and len(c.quote.strip()) >= 15 and c.quote in library[c.source_id]
    }

    assert valid == {"POL-ALERT-2026", "POL-SCREEN-2026", "DOC-A", "DOC-B", "NEWS"}


def test_missing_required_source_cannot_be_replaced_by_a_model_quote(empty_reading):
    facts, _ = _conflict(empty_reading)

    with pytest.raises(GuardrailViolation):
        _draft(facts)


# ---------- Writer ----------
async def test_writer_recovers_from_a_missing_follow_up_without_losing_the_new_prose():
    facts = outage("2026-03-31")
    answer = decision(facts)
    corrected = prose_for_outage()
    incomplete = corrected.model_copy(update={"follow_ups": ()})
    model = FakeModelClient({"case_writer": [incomplete, corrected]})

    draft = await _writer(model).write(facts, answer, review_for(answer), SOURCES)

    assert corrected.reasoning in draft.narrative


async def test_writer_uses_checked_review_and_only_the_allowed_fields():
    facts = outage()
    answer = decision(facts)
    review = review_for(answer, dispute=True)
    # Keep the engine, prompt assembly and output validation real.
    model = FakeModelClient({"case_writer": [prose_for_outage()]})

    draft = await _writer(model).write(facts, answer, review, SOURCES)
    blocks = {b.label: json.loads(b.content.text) for b in model.calls[0].data}

    assert (sorted(blocks), blocks["policy_review"], blocks["follow_up_teams"], draft.follow_ups) == (
        ["decision", "findings", "follow_up_teams", "policy_review"],
        review.model_dump(mode="json"),
        {"screening_unavailable": SANCTIONS},
        prose_for_outage().follow_ups,
    )


@pytest.mark.parametrize(
    "answers",
    [pytest.param([ModelUnavailable()], id="outage"), pytest.param([ModelRefused(), ModelRefused()], id="refused")],
)
async def test_unavailable_writer_produces_a_complete_code_built_note(answers):
    facts = outage()
    answer = decision(facts)
    model = FakeModelClient({"case_writer": answers})

    draft = await _writer(model).write(facts, answer, review_for(answer), SOURCES)

    assert (len(draft.narrative) >= 200, draft.reasons, draft.follow_ups[0].reason, len(draft.citations)) == (
        True,
        ("screening_unavailable",),
        "screening_unavailable",
        2,
    )


@pytest.mark.parametrize(
    ("reason", "question"),
    [
        pytest.param("adverse_media", "Can AML Investigations check this report?", id="wrong-reason"),
        pytest.param("screening_unavailable", "Can AML Investigations check for a match?", id="wrong-team"),
        pytest.param("screening_unavailable", "Check?", id="short"),
    ],
)
def test_wrong_follow_ups_cannot_replace_the_engine_route(reason, question):
    facts = outage()
    bad = FollowUp(reason=ReasonCode(reason), question=question)
    prose = prose_for_outage().model_copy(update={"follow_ups": (bad,)})

    draft = _draft(facts, prose=prose)

    assert draft.follow_ups == _draft(facts).follow_ups


@pytest.mark.parametrize(
    "claim", ["A SAR will be filed.", "No suspicious activity report exists.", "S.A.R. submitted."]
)
def test_note_omits_prohibited_claims_from_review_and_writer(claim):
    facts = outage()
    prose = prose_for_outage().model_copy(update={"next_check": claim})
    gap = PolicyGap(code=None, point=claim, quote=TIMEOUT)
    review = review_for(decision(facts), gaps=(gap,))

    draft = _draft(facts, review=review, prose=prose)

    assert claim not in draft.narrative


def test_article_citation_describes_the_reported_allegation(empty_reading):
    facts, sources = _conflict(empty_reading)

    draft = _draft(facts, sources=sources)
    citation = next(c for c in draft.citations if c.source_id == "NEWS")

    assert "bribery" in citation.claim


def test_separate_authority_citations_name_what_each_record_establishes(empty_reading):
    facts, sources = _conflict(empty_reading)

    draft = _draft(facts, sources=sources)
    claims = {c.source_id: c.claim for c in draft.citations}

    assert ("confirmed" in claims["DOC-A"], "withdrawn" in claims["DOC-B"]) == (True, True)


def _document_draft(empty_reading, text, **fields):
    from aml_agent.contracts import DocFacts, DocReading

    data = {key: {"value": value, "quote": text} for key, value in fields.items()}
    reading = DocReading.model_validate({**empty_reading.model_dump(), **data})
    doc = Document.model_validate({"doc_id": "DOC-A", "text": text})
    facts = case(documents=(DocFacts(doc_id=doc.doc_id, reading=reading),))
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": (doc.doc_id,)})})

    return _draft(facts, sources=CaseSources(POLICIES, [doc]))


def _document_citations(empty_reading, text, **fields):
    draft = _document_draft(empty_reading, text, **fields)
    return [c for c in draft.citations if c.source_id == "DOC-A"]


@pytest.mark.parametrize(
    ("text", "field", "expected"),
    [
        pytest.param(
            "I paid the supplier invoice.",
            {"kind": "customer_explanation", "stated_purpose": "supplier_invoice"},
            "The stated purpose is payment of a supplier invoice.",
            id="customer-claim",
        ),
        pytest.param(
            "The supplier issued this letter of appointment.",
            {"kind": "supplier_letter"},
            "A supplier letter alone does not establish an independent bank callback.",
            id="letter-under-2026-policy",
        ),
        pytest.param(
            "The bank called and the supplier denied authority.",
            {"kind": "callback_record", "result": "denied"},
            "The recorded outcome was classified as denied.",
            id="denial",
        ),
    ],
)
def test_document_note_explains_the_limits_of_the_record(empty_reading, text, field, expected):
    draft = _document_draft(empty_reading, text, **field)

    assert expected in draft.narrative


def test_document_note_uses_supplier_payment_wording_when_no_invoice_is_mentioned(empty_reading):
    text = "Following our supplier's email with replacement bank details, we transferred funds to EXT-2."

    draft = _document_draft(empty_reading, text, kind="customer_explanation", stated_purpose="supplier_invoice")

    assert "The stated purpose is a supplier payment." in draft.narrative


def test_document_note_omits_reported_invoice_from_payee_authority_reason_when_none_is_cited(empty_reading):
    text = "Following our supplier's email with replacement bank details, we transferred funds to EXT-2."

    draft = _document_draft(empty_reading, text, kind="customer_explanation", stated_purpose="supplier_invoice")

    assert "for the reported invoice." not in draft.narrative


def test_document_with_no_checked_fact_gets_the_claim_that_only_code_checks(empty_reading):
    from aml_agent.agents.citations import NEUTRAL_CLAIM

    text = "From: Ada Stone, Finance Director\n\nWe paid our regional distributor."

    (item,) = _document_citations(empty_reading, text, made_by="customer")

    assert (item.claim, item.quote) == (NEUTRAL_CLAIM, "From: Ada Stone, Finance Director")


def test_document_citations_use_supplier_payment_claim_when_no_invoice_is_mentioned(empty_reading):
    text = "Following our supplier's email with replacement bank details, we transferred funds to EXT-2."

    citations = _document_citations(empty_reading, text, kind="customer_explanation", stated_purpose="supplier_invoice")

    assert any(c.claim == "The stated purpose is a supplier payment." for c in citations)


@pytest.mark.parametrize(
    ("text", "details", "expected"),
    [
        pytest.param(
            "The call confirmed authority, valid from 2026-07-11.",
            {"valid_from": "2026-07-11"},
            "The confirmation was not yet valid on the payment date of 2026-07-10.",
            id="future-start",
        ),
        pytest.param(
            "The call confirmed authority until 01/02/26.",
            {"unclear_validity": "01/02/26"},
            "The validity wording is unclear.",
            id="unclear-period",
        ),
        pytest.param(
            "Payment was confirmed in a call.",
            {},
            "The callback has no stated expiry date.",
            id="missing-expiry",
        ),
        pytest.param(
            "Alex confirmed the payment in a call.",
            {"confirmed_by": "Alex"},
            "Verify the confirming party's role.",
            id="unknown-role",
        ),
        pytest.param(
            "The callback confirmed the payment.",
            {},
            "The record does not identify both the person confirming and their role.",
            id="unknown-confirmer",
        ),
    ],
)
def test_callback_note_identifies_missing_authority_evidence(empty_reading, text, details, expected):
    draft = _document_draft(empty_reading, text, kind="callback_record", result="confirmed", **details)

    assert expected in draft.narrative


@pytest.mark.parametrize(
    ("text", "roles", "inferred"),
    [
        pytest.param("Reportedly written by Pine Lane Ltd.", {"made_by": "supplier"}, "supplier", id="attribution"),
        pytest.param("Forwarded by the accounting team.", {"supplied_by": "payee"}, "payee", id="forwarder"),
        pytest.param(
            "The supplier supplied this letter.",
            {"made_by": "bank", "supplied_by": "supplier"},
            "bank",
            id="only-one-role-named",
        ),
    ],
)
def test_document_note_does_not_assert_an_inferred_business_role(empty_reading, text, roles, inferred):
    draft = _document_draft(empty_reading, text, **roles)

    line = next(line for line in draft.narrative.splitlines() if line.startswith("DOC-A "))

    assert inferred not in line


def test_document_note_does_not_quote_the_internal_purpose_category(empty_reading):
    text = "This payment covered the exhibition booking."

    draft = _document_draft(empty_reading, text, stated_purpose="other")
    line = next(line for line in draft.narrative.splitlines() if line.startswith("DOC-A "))

    assert ("payment" in line, "other" in line) == (True, False)


def test_header_does_not_turn_a_name_into_a_business_role(empty_reading):
    text = "Riverview Paperworks Inc. issued the document on 2026-01-16."

    (item,) = _document_citations(empty_reading, text, made_by="supplier", supplied_by="customer", made_on="2026-01-16")

    assert (item.quote, "2026-01-16" in item.claim, "supplier" in item.claim, "customer" in item.claim) == (
        text,
        True,
        False,
        False,
    )


def test_explicit_author_is_still_credited_in_the_citation(empty_reading):
    text = "The supplier prepared this letter."

    (item,) = _document_citations(empty_reading, text, made_by="supplier")

    assert "supplier" in item.claim


def test_a_quoted_event_date_does_not_establish_an_authorisation_period(empty_reading):
    text = "The board appointed its representative on 2026-02-11."

    (item,) = _document_citations(empty_reading, text, valid_from="2026-02-11")

    assert ("2026-02-11" in item.claim, "validity" in item.claim) == (True, False)


def test_related_party_follow_up_includes_kyc_refresh_without_losing_valid_prose():
    facts = case(related=(related("X"),))
    question = FollowUp(reason=ReasonCode.UNDISCLOSED_RELATED_PARTY, question="Can AML Investigations verify X?")
    prose = prose_for_outage().model_copy(
        update={"reasoning": "The registry relationship is absent from KYC.", "follow_ups": (question,)}
    )

    draft = _draft(facts, prose=prose)

    assert (prose.reasoning in draft.narrative, "KYC refresh" in draft.follow_ups[0].question) == (True, True)


def test_review_uses_an_exact_quote_even_when_the_source_has_extra_spaces():
    facts = outage()
    quote = "Make at most three attempts in total for the same search."
    gap = PolicyGap(code=None, point="What about a network failure?", quote=quote)
    review = review_for(decision(facts), gaps=(gap,))
    texts = edited("POL-SCREEN-2026", "three attempts in total", "three   attempts in total")

    draft = _draft(facts, review=review, sources=CaseSources(texts))

    assert "three   attempts" in draft.narrative


def test_unavailable_search_explains_the_engine_counts_in_plain_language():
    facts = outage()

    note = _draft(facts).narrative

    assert "3 attempts" in note


async def test_i05_model_dispute_cannot_change_the_original_escalation():
    from aml_agent.agents.policy_review import PolicyReviewer
    from tests.unit.agents._writing import INJECTION

    facts = outage()
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": ("DOC",)})})
    source = Document.model_validate({"doc_id": "DOC", "text": INJECTION})
    sources = CaseSources(POLICIES, documents=[source])
    answer = decision(facts)
    before = answer.model_dump_json()
    # Script a successful injection into the reviewer's opinion. The engine must still own the decision.
    model = FakeModelClient({"policy_review": [review_for(answer, dispute=True)], "case_writer": [prose_for_outage()]})

    review = await PolicyReviewer(model, PROMPTS).review(facts, answer, sources)
    draft = await _writer(model).write(facts, answer, review, sources)

    assert (answer.model_dump_json(), draft.disposition, draft.reasons) == (
        before,
        "escalate",
        ("screening_unavailable",),
    )
