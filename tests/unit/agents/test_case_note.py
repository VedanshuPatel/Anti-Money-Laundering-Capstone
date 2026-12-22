"""BP-09 factual paragraphs must survive writer fallback without changing the verdict."""

import pytest

from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import PolicyGap
from tests.unit.agents._writing import outage, review_for
from tests.unit.policy._facts import POLICIES, case, decision, related, source

SOURCES = CaseSources(POLICIES)


def _draft(facts, *, sources=SOURCES, review=None, prose=None):
    answer = decision(facts)
    return build_draft(facts, answer, review or review_for(answer), sources, prose=prose)


def _difference(day):
    return case(
        day,
        alert_date="2026-03-01",
        kyc_differences=[
            {"subject_id": "OWNER-X", "relation": "owner", "kind": "pct_differs", "kyc_pct": 20, "registry_pct": 30}
        ],
        as_of_dates=[{**source("REG-X"), "as_of": "2026-02-10"}, {**source("KYC-Y", "kyc"), "as_of": "2025-10-11"}],
    )


# ---------- B-08 and OP-25 ----------
def test_registry_discrepancy_on_first_effective_day_recommends_refresh_even_on_closure():
    facts = _difference("2026-04-01")

    draft = _draft(facts)

    assert (
        draft.disposition,
        draft.reasons,
        draft.follow_ups,
        "KYC refresh" in draft.narrative,
        "POL-KYC-REFRESH-2026" in draft.narrative,
    ) == ("close", (), (), True, True)


def test_refresh_note_names_customer_discrepancy_and_dated_registry_source():
    facts = _difference("2026-08-09")

    note = _draft(facts).narrative

    assert all(detail in note for detail in ("CUST", "REG-X", "OWNER-X", "20%", "30%", "2026-02-10", "2025-10-11"))


def test_routing_before_the_refresh_procedure_keeps_aml_without_citing_future_policy():
    facts = case("2026-03-31", alert_date="2026-03-01", related=[related("X")])

    draft = _draft(facts)

    assert (
        "AML Investigations" in draft.follow_ups[0].question,
        "POL-KYC-REFRESH-2026" in draft.model_dump_json(),
    ) == (True, False)


def test_kyc_discrepancy_before_effective_date_stays_in_note_without_a_refresh():
    facts = _difference("2026-03-31")

    note = _draft(facts).narrative

    assert ("OWNER-X" in note, "refresh" in note.lower()) == (True, False)


# ---------- V-01 ----------
@pytest.mark.parametrize("day", ["2026-06-30", "2026-07-01"], ids=["2025-edition", "2026-edition"])
def test_verified_roles_clause_preserves_gap_and_engine_answer(day):
    facts = outage(day)
    answer = decision(facts)
    policy = next(p for p in POLICIES if p.policy_id == answer.policy_ids[0])
    quote = next(line for line in policy.text.text.splitlines() if "No investigator may file" in line)
    point = "Who may contact the customer for missing details?"
    review = review_for(answer, gaps=(PolicyGap(code=None, point=point, quote=quote),))

    gap = _draft(facts, review=review).narrative.splitlines()[1]

    assert (quote in gap, point in gap, "escalate" in gap) == (True, True, True)


def test_verified_dispute_does_not_let_a_report_claim_into_the_note():
    facts = outage()
    answer = decision(facts)
    quote = "No investigator may file a Suspicious Activity Report"
    review = review_for(answer, dispute=True, quote=quote)
    check = next(item for item in review.checks if item.view == "dispute")
    claim = "A SAR was filed yesterday."
    review = review.model_copy(
        update={"checks": tuple(c.model_copy(update={"reason": claim}) if c == check else c for c in review.checks)}
    )

    dispute = _draft(facts, review=review).narrative.splitlines()[1]

    assert (quote in dispute, "applies" in dispute, claim in dispute) == (True, True, False)


# ---------- Authority evidence ----------
def _authority_case(empty_reading, supplied_by="customer", valid_until="2026-08-15"):
    from aml_agent.contracts import DocFacts, DocReading, Document

    def field(value, quote):
        return {"value": value, "quote": quote}

    invoice = "Invoice number INV-123."
    record = {
        **empty_reading.model_dump(),
        "kind": field("callback_record", "Telephone verification record."),
        "result": field("confirmed", "Supplier confirmed the payment details."),
        "made_by": field("bank", "The bank made this record."),
        "supplied_by": field(supplied_by, f"The {supplied_by} supplied this record."),
        "confirmed_by": field("A. Director", "A. Director confirmed by phone."),
        "confirmed_by_role": field("supplier", "A. Director acted for the supplier."),
        "contact_source": field("details_on_file", "The bank used the number on file."),
        "made_on": field("2026-07-01", "Record made on 2026-07-01."),
        "valid_from": field("2026-07-02", "Valid from 2026-07-02."),
        "valid_until": field(valid_until, f"Valid until {valid_until}."),
        "invoice_numbers": [field("INV-123", invoice)],
        "account_numbers": [field("NMB-2", "Pay into account NMB-2.")],
    }
    bill = {
        **empty_reading.model_dump(),
        "kind": field("invoice", "Commercial invoice."),
        "invoice_numbers": record["invoice_numbers"],
    }
    facts = case(
        documents=(
            DocFacts(doc_id="BILL", reading=DocReading.model_validate(bill)),
            DocFacts(doc_id="CALL", reading=DocReading.model_validate(record)),
        ),
        account_found_in=["CALL"],
    )
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": ("BILL", "CALL")})})
    passages = [item["quote"] for item in record.values() if isinstance(item, dict) and item["quote"]]
    docs = [
        Document.model_validate({"doc_id": "BILL", "text": "Commercial invoice. " + invoice}),
        Document.model_validate({"doc_id": "CALL", "text": " ".join([*passages, invoice, "Pay into account NMB-2."])}),
    ]
    return facts, CaseSources(POLICIES, documents=docs)


def test_customer_supplied_callback_explains_why_confirmation_did_not_prove_authority(empty_reading):
    facts, sources = _authority_case(empty_reading)

    draft = _draft(facts, sources=sources)

    assert (
        draft.reasons,
        "bank" in draft.narrative.lower(),
        "supplied by the customer" in draft.narrative,
        "independent" in draft.narrative,
    ) == (("payee_authority",), True, True, True)


def test_callback_citations_cover_provenance_contact_and_payment_window(empty_reading):
    facts, sources = _authority_case(empty_reading)

    draft = _draft(facts, sources=sources)
    quotes = {c.quote for c in draft.citations if c.source_id == "CALL"}

    assert {
        "The bank made this record.",
        "The customer supplied this record.",
        "The bank used the number on file.",
        "Valid from 2026-07-02.",
        "Valid until 2026-08-15.",
        "Supplier confirmed the payment details.",
    } <= quotes


def test_expiry_is_visible_when_an_independent_confirmation_predates_payment(empty_reading):
    facts, sources = _authority_case(empty_reading, supplied_by="bank", valid_until="2026-07-09")

    note = _draft(facts, sources=sources).narrative

    assert all(detail in note for detail in ("2026-07-02", "2026-07-09", "expired", "2026-07-10"))


# ---------- Timeline, searches and re-reads ----------
def test_timeline_mentions_the_other_qualifying_transfer():
    facts = case()
    hop = facts.flow.hops[0].model_copy(update={"other_candidates": ("TX-ALTERNATE",)})
    facts = facts.model_copy(update={"flow": facts.flow.model_copy(update={"hops": (hop,)})})

    draft = _draft(facts)

    assert "TX-ALTERNATE" in draft.narrative


def test_media_outage_is_visible_on_the_opening_line_with_none_outcome():
    from aml_agent.contracts import Flag

    facts = outage()
    flag = Flag(code="media_search_incomplete", subject_id="X")
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"flags": (flag,)})})

    draft = _draft(facts)

    assert (draft.adverse_media, "news search did not finish" in draft.narrative.splitlines()[0].lower()) == (
        "none",
        True,
    )


def test_related_alerts_include_only_other_ids_for_the_same_customer():
    from aml_agent.contracts import AlertQueue, AlertSummary

    facts = case()
    current = AlertSummary.model_validate(facts.alert.model_dump())
    other = current.model_copy(update={"alert_id": "ALR-B09"})
    foreign = current.model_copy(update={"alert_id": "FOREIGN", "customer_id": "OTHER"})
    queue = AlertQueue(alerts=(current, other, foreign, other))

    note = _draft(facts, sources=CaseSources(POLICIES, queue=queue)).narrative

    assert [line for line in note.splitlines() if "queued alert" in line] == [
        "Other queued alerts for CUST include ALR-B09."
    ]


@pytest.mark.parametrize(
    ("identifiers", "city", "status", "expected"),
    [
        pytest.param(("name", "age"), None, "charged", True, id="only-age"),
        pytest.param(("name", "age"), "Other City", "charged", False, id="city-differs"),
        pytest.param(("name", "age"), None, "withdrawn", False, id="withdrawn-without-city"),
        pytest.param(("name", "age", "city"), "Dublin", "withdrawn", False, id="identified-withdrawn"),
    ],
)
def test_news_note_distinguishes_insufficient_identification_from_resolved_charges(identifiers, city, status, expected):
    from aml_agent.contracts import ArticleFacts
    from tests.unit.agents._articles import story

    article, reading = story(city=city, status=status)
    item = ArticleFacts.model_validate(
        {
            "article_id": article.article_id,
            "subject_id": "X",
            "reading": reading,
            "matched_identifiers": identifiers,
            "relevance": "discounted",
        }
    )
    facts = case(articles=[item], media_outcome="discounted")

    note = _draft(facts, sources=CaseSources(POLICIES, articles=[article])).narrative

    assert ("unresolved lead" in note.lower()) == expected


def test_second_read_conflicts_name_the_possible_codes_without_adding_them():
    from aml_agent.contracts import Disagreement

    facts = case(disagreements=[Disagreement(source_id="DOC-X", fields=("valid_until",))])
    article = Disagreement(source_id="NEWS-X", fields=("allegation",))
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"disagreements": (article,)})})

    draft = _draft(facts)

    assert (draft.reasons, "payee_authority" in draft.narrative, "adverse_media" in draft.narrative) == ((), True, True)


@pytest.mark.parametrize(
    "recommendation", ["Request a KYC refresh under POL-KYC-REFRESH-2026.", "Request a KYC refresh."]
)
def test_writer_cannot_insert_a_refresh_policy_before_its_effective_date(recommendation):
    from tests.unit.agents._writing import prose_for_outage

    facts = outage("2026-03-31")
    prose = prose_for_outage().model_copy(update={"next_check": recommendation})

    draft = _draft(facts, prose=prose)

    assert "refresh" not in draft.model_dump_json().lower()
