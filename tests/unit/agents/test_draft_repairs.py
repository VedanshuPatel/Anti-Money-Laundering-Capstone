"""Keep grounded prose and policy evidence, even when a saved review needs redaction."""

import pytest

from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.policy_review import CaseSources
from aml_agent.agents.reviewer import code_review
from aml_agent.contracts import Citation, PolicyGap, ReviewCheck, ReviewFailure, View
from aml_agent.policy import parameters_in_force
from tests.unit.agents._writing import outage, review_for
from tests.unit.policy._config import RULINGS, TABLE
from tests.unit.policy._facts import AT, POLICIES, case, decision, flow, funnel, owner, party, related, request, source

SOURCES = CaseSources(POLICIES)


def test_rejected_claim_can_be_dropped_when_another_quote_covers_that_source():
    from aml_agent.agents.citations import repair_citations

    bad = Citation(source_id="DOC-A", quote="The funds were sent yesterday.", claim="The account was closed.")
    good = Citation(source_id="DOC-A", quote="The bank sent the funds.", claim="The bank sent the funds.")
    failure = ReviewFailure(check=ReviewCheck.QUOTE_SUPPORT, field="citations[0].claim", detail="insufficient")

    repaired = repair_citations((bad, good), (failure,))

    assert repaired == (good,)


def _review(facts, line):
    answer = decision(facts)
    draft = build_draft(facts, answer, review_for(answer), SOURCES)
    candidate = draft.model_copy(update={"narrative": draft.narrative + "\n" + line})

    return code_review(candidate, facts, SOURCES, parameters_in_force(facts.editions, TABLE, RULINGS))


def _case_with_clocks():
    registry = {**source("REG-X"), "retrieved_at": AT.replace(minute=47)}
    search = party("X", "clear")
    search["attempts"][0].update(at=AT.replace(minute=46), search_id="SEARCH-9317")
    return case(as_of_dates=[registry], parties=[search], party_requests=[request("X", "path_entity")])


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("There were 47 transfers.", id="retrieval-minute"),
        pytest.param("There were 46 transfers.", id="search-minute"),
        pytest.param("The record is SEARCH-9317.", id="search-id"),
    ],
)
def test_code_review_rejects_values_supported_only_by_operational_metadata(line: str):
    facts = _case_with_clocks()

    result = _review(facts, line)

    assert not result.passed, result.failures


def test_code_review_keeps_the_screening_date_in_the_note():
    facts = _case_with_clocks()

    result = _review(facts, "The search ran on 21 December 2026.")

    assert result.passed, result.failures


@pytest.mark.parametrize(
    ("span", "supported"),
    [
        pytest.param("19 to 29 July", True, id="shared-month"),
        pytest.param("19\u201329 July 2026", True, id="shared-year"),
        pytest.param("19 to 30 July", False, id="missing-end"),
        pytest.param("18 to 29 July", False, id="missing-start"),
        pytest.param("19 to 29 July 2025", False, id="wrong-year"),
        pytest.param("29 to 19 July", False, id="backwards"),
        pytest.param("19 to 29 May", False, id="capitalized-may-missing"),
    ],
)
def test_code_review_checks_both_dates_in_an_abbreviated_range(span: str, supported: bool):
    facts = case(alert_date="2026-07-19", review_date="2026-07-29")

    result = _review(facts, f"The review period ran from {span}.")

    assert result.passed is supported, result.failures


def test_code_review_does_not_treat_lowercase_may_as_a_date_range():
    facts = outage()

    result = _review(facts, "Attempts 1 to 3 may have timed out before returning a result.")

    assert result.passed, result.failures


@pytest.mark.parametrize("opening", ["Although", "Since", "Despite", "While", "Given"])
def test_sentence_opener_is_not_part_of_a_known_legal_name(opening):
    company = request("X", "path_entity")
    company["name"]["text"] = "Harbor Timber Company"
    facts = case(party_requests=(company,))

    result = _review(facts, f"{opening} Harbor Timber Company received funds, the purpose needs checking.")

    assert result.passed, result.failures


@pytest.mark.parametrize(
    "starter",
    [
        "Did",
        "Does",
        "Was",
        "Were",
        "Has",
        "Have",
        "Could",
        "Should",
        "Would",
        "Verify",
        "Confirm",
        "Assume",
        "Assuming",
    ],
)
def test_question_and_verb_starters_before_a_known_company_pass_review(starter):
    company = request("X", "path_entity")
    company["name"]["text"] = "Harbor Timber Company"
    facts = case(party_requests=(company,))

    result = _review(facts, f"{starter} Harbor Timber Company receive the payment?")

    assert result.passed, result.failures


def test_question_starter_still_rejects_an_unrecorded_company_name():
    facts = case()

    result = _review(facts, "Did Unrecorded Timber Ltd receive the payment?")

    assert any("Unrecorded" in failure.detail for failure in result.failures), result.failures


def test_assume_starter_still_rejects_an_unrecorded_company_name():
    facts = case()

    result = _review(facts, "Assume Unrecorded Timber Ltd received the payment.")

    assert any("Unrecorded" in failure.detail for failure in result.failures), result.failures


@pytest.mark.parametrize(
    "line",
    [
        "Payment was made on 10 July 2026.",
        "The payment date was July 10, 2026.",
        "The policy uses a 5-day window.",
        "The payment has not been approved.",
        "The transfer was never approved.",
        "The customer has not been contacted.",
    ],
)
def test_equivalent_dates_durations_and_negative_statements_are_allowed(line):
    facts = case()

    result = _review(facts, line)

    assert result.passed, result.failures


@pytest.mark.parametrize(
    ("line", "token"),
    [
        ("Although Unrecorded Timber Ltd received the funds.", "Unrecorded"),
        ("The transfer on 11 July 2026 was unrelated.", "11 July 2026"),
        ("Reference INV-937 is missing.", "INV-937"),
        ("The payment was USD 648.50.", "648.50"),
        ("The ownership share was 40%.", "40%"),
        ("The owner holds 40 percent.", "40 percent"),
        ("The amount was not disputed but the transfer was approved.", "approved"),
        ("Approval was not given. The customer was contacted.", "contacted"),
        ("Policy gap. POL-KYC-REFRESH-2026 reads “The bank approved the payment.”", "approved"),
    ],
)
def test_feedback_identifies_the_unverified_value_or_forbidden_action(line, token):
    facts = case()

    result = _review(facts, line)

    assert any(token in failure.detail for failure in result.failures), result.failures


def test_a_recorded_ownership_percentage_is_allowed():
    facts = case(owners_by_entity={"X": (owner("Y", "75/2"),)})

    result = _review(facts, "The ownership share was 37.5%.")

    assert result.passed, result.failures


@pytest.mark.parametrize(
    ("reported", "allowed"),
    [
        pytest.param("37.5", True, id="round-from-original"),
        pytest.param("37.4", False, id="avoid-double-rounding"),
        pytest.param("37.45", True, id="note-precision"),
        pytest.param("37.46", False, id="wrong-hundredth"),
    ],
)
def test_code_review_rounds_ownership_once_at_the_written_precision(reported, allowed):
    facts = case(owners_by_entity={"X": (owner("Y", "37.451"),)})

    result = _review(facts, f"The owner holds {reported}%.")

    assert result.passed is allowed


@pytest.mark.parametrize("mark", ["'", "\u2019"], ids=["straight", "curly"])
def test_known_company_possessive_reaches_the_narrative_judge(mark):
    company = request("X", "path_entity")
    company["name"]["text"] = "Harbor Timber Company"
    facts = case(party_requests=(company,))

    result = _review(facts, f"The payment went to Harbor{mark}s account.")

    assert result.passed


@pytest.mark.parametrize(
    ("line", "allowed"),
    [
        pytest.param("Rule RM-07 uses a threshold of 63 percent.", True, id="recorded-rule-threshold"),
        pytest.param("The owner holds 63 percent.", False, id="unrelated-ownership"),
        pytest.param("Rule RM-07 applies. The owner holds 63 percent.", False, id="separate-sentence"),
        pytest.param("Rule RM-07 uses a threshold of 64 percent.", False, id="invented-threshold"),
    ],
)
def test_alert_threshold_is_scoped_to_the_triggering_rule(line, allowed):
    from aml_agent.contracts import UntrustedText

    facts = case()
    text = UntrustedText(text="Payment rule threshold of 63%.", source_id=facts.alert.alert_id)
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"narrative": text})})

    result = _review(facts, line)

    assert result.passed is allowed


def _listed_interest_case():
    return case(
        owners_by_entity={"X": (owner("P1", 22),)},
        parties=(party("P1", "confirmed_match"),),
        outcome="confirmed_match",
    )


def _sanctions_exposure_case():
    return case(
        owners_by_entity={"X": (owner("P1", 42), owner("P2", 15))},
        parties=(party("P1", "confirmed_match"), party("P2", "confirmed_match")),
        outcome="confirmed_match",
    )


def _undisclosed_related_case():
    return case(related=(related("X", disclosed=False, basis=("owner",)),))


def _funnel_case():
    credits = [(day, f"S{day % 6}", 100) for day in range(8)]
    debits = [(8, 720)]
    senders = [{"entity_id": f"S{i}", "type": "person", "related": False} for i in range(6)]
    return case(
        flow=flow("CUST", "X", funnel=funnel(credits, debits)),
        funnel_senders=senders,
        activity_judgment={"judgment": "inconsistent", "quote": "Commercial client wires only."},
    )


@pytest.mark.parametrize(
    ("builder", "line", "allowed"),
    [
        pytest.param(_listed_interest_case, "Interest of 22% exceeds the 10 percent threshold.", True, id="listed-10"),
        pytest.param(_listed_interest_case, "Combined listed ownership is below 50 percent.", True, id="listed-50"),
        pytest.param(_listed_interest_case, "Ownership exceeds the 25 percent threshold.", False, id="listed-other-25"),
        pytest.param(_sanctions_exposure_case, "Combined holding is above the 50% threshold.", True, id="sanctions-50"),
        pytest.param(_sanctions_exposure_case, "Ownership exceeds the 25% threshold.", False, id="sanctions-other-25"),
        pytest.param(_undisclosed_related_case, "Shared holding exceeds the 25 percent threshold.", True, id="rel-25"),
        pytest.param(_undisclosed_related_case, "Holding is below 50 percent.", False, id="rel-other-50"),
        pytest.param(_funnel_case, "Outflow of 90% exceeds the 80 percent threshold.", True, id="funnel-80"),
        pytest.param(_funnel_case, "Outflow exceeds the 50 percent threshold.", False, id="funnel-other-50"),
    ],
)
def test_active_reason_policy_threshold_percentages_are_scoped_to_applicable_reasons(builder, line, allowed):
    result = _review(builder(), line)

    assert result.passed is allowed, result.failures


def test_an_exact_policy_quote_is_distinct_from_an_approval_claim():
    facts = case()
    answer = decision(facts)
    policy = SOURCES.policy_texts(facts, answer)["POL-KYC-REFRESH-2026"]
    quote = "An approved refresh" + policy.split("An approved refresh", 1)[1].split(".", 1)[0] + "."
    gap = PolicyGap(code=None, point="Check when the refresh takes effect.", quote=quote)
    opinion = review_for(answer, gaps=(gap,))
    params = parameters_in_force(facts.editions, TABLE, RULINGS)

    draft = build_draft(facts, answer, opinion, SOURCES)
    result = code_review(draft, facts, SOURCES, params)

    assert (result.passed, quote in draft.narrative, gap.point in draft.narrative) == (True, True, True)


@pytest.mark.parametrize("role", ["gap", "dispute"])
@pytest.mark.parametrize("wording", ["17 days after the first credit.", "The bank approved the payment."])
def test_only_unsafe_commentary_is_withheld_from_the_fallback(role, wording):
    facts = outage()
    answer = decision(facts)
    opinion = review_for(answer, dispute=True)
    dispute = next(c for c in opinion.checks if c.view == View.DISPUTE)
    if role == "dispute":
        checks = tuple(c.model_copy(update={"reason": wording}) if c == dispute else c for c in opinion.checks)
        opinion = opinion.model_copy(update={"checks": checks})
    else:
        gap = PolicyGap(code=None, point=wording, quote=dispute.quote)
        opinion = opinion.model_copy(update={"gaps": (gap,)})
    before = opinion.model_dump_json()
    params = parameters_in_force(facts.editions, TABLE, RULINGS)

    draft = build_draft(facts, answer, opinion, SOURCES)
    result = code_review(draft, facts, SOURCES, params)

    assert (
        result.passed,
        f"Policy {role}" in draft.narrative,
        dispute.quote in draft.narrative,
        wording in draft.narrative,
        "[detail withheld]" in draft.narrative,
        opinion.model_dump_json() == before,
    ) == (True, True, True, False, True, True)
