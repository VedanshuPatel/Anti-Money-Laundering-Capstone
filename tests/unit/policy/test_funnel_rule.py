"""The funnel verdict of POL-ALERT-2026 §5 (plan §6.6 stages 2 and 3; U-01 to U-05, OP-19, OP-30)."""

import pytest

from aml_agent.contracts import Flag
from tests.unit.policy._facts import (
    case,
    codes,
    decision,
    flow,
    funnel,
    party,
    reasons,
    related,
    rulings,
    shown,
    verdict,
)

PEOPLE = [f"P{n}" for n in range(6)]
DAYS = (0, 1, 2, 3, 4, 5, 6, 7)


def _judgment(answer):
    return None if answer is None else {"judgment": answer, "quote": "Receipts from commercial clients"}


def _case(
    credits=None, debits=((10, 800),), *, activity="inconsistent", companies=(), unknown=(), related_to=None, **options
):
    """Eight credits of 100 from six people in eight days, and 800 out three days after the last."""
    credits = credits or [(day, PEOPLE[n % 6], 100) for n, day in enumerate(DAYS)]
    kinds = dict.fromkeys(companies, "company") | dict.fromkeys(unknown, "unknown")
    links = related_to or {}
    senders = [
        {"entity_id": s, "type": kinds.get(s, "person"), "related": links.get(s, False)}
        for s in dict.fromkeys(c[1] for c in credits)
    ]
    facts = flow("CUST", "X", funnel=funnel(credits, debits, options.pop("raw_counts_met", True)))
    return case(flow=facts, funnel_senders=senders, activity_judgment=_judgment(activity), **options)


# ---------- the whole rule ----------
def test_funnel_with_all_three_conditions_applies():
    assert reasons(_case()) == {"funnel_activity"}


def test_funnel_applies_on_an_rm_12_alert():
    assert reasons(_case(rule_id="RM-12")) == {"funnel_activity"}


def test_funnel_raw_counts_not_met_does_not_apply():
    assert reasons(_case(raw_counts_met=False)) == set()


# ---------- U-06: with other reasons ----------
def test_funnel_with_two_other_reasons_reports_all_three():
    facts = _case(related=[related("X")], parties=[party("X")])

    assert reasons(facts) == {"funnel_activity", "undisclosed_related_party", "sanctions_exposure"}


# ---------- U-03: outflow ----------
@pytest.mark.parametrize(
    ("debits", "applies"),
    [
        pytest.param([(10, 640)], True, id="80-percent"),
        pytest.param([(10, 632)], False, id="79-percent"),
        pytest.param([(10, 639)], False, id="just-below-80-percent"),
        pytest.param([(10, 800)], True, id="day-3"),
        pytest.param([(11, 800)], False, id="day-4"),
        pytest.param([(0, 400), (8, 400)], True, id="from-the-first-credit"),
    ],
)
def test_funnel_outflow(debits, applies):
    assert ("funnel_activity" in reasons(_case(debits=debits))) is applies


def test_funnel_outflow_before_the_first_credit_does_not_count():
    credits = [(day + 5, PEOPLE[n % 6], 100) for n, day in enumerate(DAYS)]

    assert reasons(_case(credits, [(4, 800)])) == set()


def test_funnel_total_leaves_out_business_receipts():
    credits = [(day, PEOPLE[n % 6], 100) for n, day in enumerate(DAYS)] + [(3, "BIZ", 9000)]

    assert reasons(_case(credits, companies=["BIZ"])) == {"funnel_activity"}


# ---------- U-01, U-05: counts ----------
def test_funnel_company_sender_is_left_out_of_the_counts():
    assert reasons(_case(companies=["P0"])) == set()


def test_funnel_credits_ten_days_apart_count():
    credits = [(day, PEOPLE[n % 6], 100) for n, day in enumerate((0, 1, 2, 3, 4, 5, 6, 10))]

    assert reasons(_case(credits, [(13, 800)])) == {"funnel_activity"}


def test_funnel_window_edge_follows_the_ruling():
    credits = [(day, PEOPLE[n % 6], 100) for n, day in enumerate((0, 1, 2, 3, 4, 5, 6, 10))]
    changed = rulings("funnel", "window_edge", "exclusive")

    assert reasons(_case(credits, [(13, 800)]), with_rulings=changed) == set()


def test_funnel_span_ending_before_a_later_credit_counts():
    credits = [(day, PEOPLE[n % 6], 100) for n, day in enumerate(DAYS)] + [(9, "P0", 5000)]

    assert reasons(_case(credits, [(8, 800)])) == {"funnel_activity"}


def test_funnel_sender_of_unknown_type_that_would_decide_it_is_a_failed_check():
    facts = _case(unknown=["P0"])

    assert (shown(facts), codes(decision(facts).failed_checks)[-1]) == (set(), "funnel_sender_unknown")


# ---------- U-02, OP-01: related senders ----------
def test_funnel_related_sender_is_left_out_of_the_counts():
    assert reasons(_case(related_to={"P0": True})) == set()


def test_funnel_related_sender_is_not_a_failed_check():
    assert "funnel_sender_unknown" not in codes(decision(_case(related_to={"P0": True})).failed_checks)


def test_funnel_sender_that_may_be_related_and_would_decide_it_is_a_failed_check():
    facts = _case(related_to={"P0": None})

    assert (shown(facts), codes(decision(facts).failed_checks)[-1]) == (set(), "funnel_sender_unknown")


def test_funnel_related_sender_of_unknown_type_is_left_out():
    facts = _case(unknown=["P0"], related_to={"P0": True})

    assert "funnel_sender_unknown" not in codes(decision(facts).failed_checks)


# ---------- U-04, OP-30: the KYC comparison ----------
@pytest.mark.parametrize(
    ("activity", "expected"),
    [("inconsistent", {"funnel_activity"}), ("consistent", set()), ("unclear", {"funnel_activity"})],
)
def test_funnel_activity_judgment(activity, expected):
    assert reasons(_case(activity=activity)) == expected


def test_funnel_unclear_activity_is_recorded_as_unclear():
    assert verdict(_case(activity="unclear"), "funnel_activity").inputs["activity"] == "unclear"


def test_funnel_unclear_activity_is_flagged():
    assert "funnel_activity_unclear" in codes(decision(_case(activity="unclear")).flags)


def test_funnel_unclear_activity_follows_the_ruling():
    changed = rulings("funnel", "unclear_activity", "does_not_apply")

    assert reasons(_case(activity="unclear"), with_rulings=changed) == set()


def test_funnel_comparison_not_made_is_not_shown():
    assert shown(_case(activity=None)) == set()


# ---------- OP-03: a comparison that can't be made ----------
def test_funnel_comparison_not_made_gives_its_code():
    assert reasons(_case(activity=None)) == {"funnel_activity"}


def test_funnel_comparison_not_made_because_the_profile_is_unread_gives_one_code():
    facts = _case(activity=None)
    unread = facts.ownership.model_copy(update={"flags": (Flag(code="kyc_unreadable", subject_id="CUST"),)})

    assert reasons(facts.model_copy(update={"ownership": unread})) == {"funnel_activity"}


def test_funnel_comparison_not_made_is_a_failed_check():
    assert "funnel_comparison_missing" in codes(decision(_case(activity=None)).failed_checks)


def test_funnel_ledger_unreadable_is_a_failed_check():
    facts = case(flow=flow("CUST", "X", flags=["funnel_ledger_unreadable"]))

    assert "funnel_ledger_unreadable" in codes(decision(facts).failed_checks)
