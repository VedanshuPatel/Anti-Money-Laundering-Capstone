"""Funnel senders: person or company, and related or not (plan section 6.6 stage 2; U-02, U-05, OP-01, OP-02)."""

import pytest

from aml_agent.contracts import NotFound
from tests.unit.agents._ownership_worlds import Case, PatchyBank, codes
from tests.unit.policy import _facts


def _case(**customer):
    case = Case(**customer)
    case.people("S")
    case.company("X", [("S", 100)])
    return case


async def _sender(case, sender="S", **options):
    findings = await case.run("X", senders=[sender], **options)
    return next(item for item in findings.funnel_senders if item.entity_id == sender)


async def test_company_sender_is_marked_company():
    case = _case()
    case.company("BIZ")

    assert (await _sender(case, "BIZ")).type.value == "company"


async def test_individual_sender_is_marked_person():
    assert (await _sender(_case())).type.value == "person"


async def test_senders_are_not_read_when_the_raw_counts_are_not_met():
    assert (await _case().run("X", senders=["S"], raw_counts_met=False)).funnel_senders == ()


async def test_sender_whose_record_cannot_be_read_is_unknown():
    case = _case()
    bank = PatchyBank(case.data(), NotFound("x"), ("get_entity", "BIZ"))

    assert (await _sender(case, "BIZ", bank=bank)).type.value == "unknown"


async def test_sender_whose_record_cannot_be_read_is_flagged():
    findings = await _case().run("X", senders=["GONE"])

    assert "funnel_sender_unreadable" in codes(findings)


# ---------- OP-01: related through the registry or KYC ----------
@pytest.mark.parametrize(
    ("customer", "expected"),
    [
        pytest.param({}, False, id="no-link"),
        pytest.param({"directors": ("DIR", "S")}, True, id="registry-director"),
        pytest.param({"owners": (("S", 25), ("OWN", 75))}, True, id="registry-owner-25"),
        pytest.param({"owners": (("S", 8), ("OWN", 92))}, False, id="registry-owner-8"),
        pytest.param({"kyc": {"declared_directors": ["S"]}}, True, id="kyc-director"),
        pytest.param({"kyc": {"declared_owners": [("S", 25)]}}, True, id="kyc-owner-25"),
        pytest.param({"kyc": {"declared_owners": [("S", 8)]}}, False, id="kyc-owner-8"),
        pytest.param({"kyc": {"declared_related_parties": ["S"]}}, True, id="kyc-related-party"),
    ],
)
async def test_sender_related_to_the_customer(customer, expected):
    assert (await _sender(_case(**customer))).related is expected


async def test_sender_who_owns_the_customer_through_a_holding_company_is_related():
    case = _case(owners=(("H", 50), ("OWN", 50)))
    case.company("H", [("S", 50), ("DIR", 50)])

    assert (await _sender(case)).related is True


async def test_sender_with_no_registry_link_and_unread_kyc_may_be_related():
    assert (await _sender(_case(kyc=None))).related is None


async def test_registry_director_is_related_even_when_kyc_is_unread():
    assert (await _sender(_case(kyc=None, directors=("S",)))).related is True


async def test_sender_may_be_related_when_the_customers_relationships_are_unread():
    case = _case()
    bank = PatchyBank(case.data(), NotFound("x"), ("get_relationships", "CUST"))

    assert (await _sender(case, bank=bank)).related is None


async def test_sender_may_be_related_when_a_holding_company_is_unread():
    case = _case(owners=(("H", 50), ("OWN", 50)))
    case.company("H", [("DIR", 100)])
    bank = PatchyBank(case.data(), NotFound("x"), ("get_relationships", "H"))

    assert (await _sender(case, bank=bank)).related is None


# ---------- OP-62: a profile dated after the review decides nothing ----------
LATE = {"kyc_as_of": "2026-08-10"}


@pytest.mark.parametrize(
    "listed",
    [
        pytest.param({"declared_directors": ["S"]}, id="director"),
        pytest.param({"declared_owners": [("S", 25)]}, id="owner"),
        pytest.param({"declared_related_parties": ["S"]}, id="related-party"),
    ],
)
async def test_sender_linked_only_by_a_profile_dated_after_the_review_is_unrelated(listed):
    assert (await _sender(_case(kyc=LATE | listed))).related is False


async def test_sender_linked_by_the_registry_is_related_whatever_the_profile_date():
    assert (await _sender(_case(kyc=LATE, directors=("S",)))).related is True


async def test_sender_linked_by_a_profile_dated_on_the_review_day_is_related():
    kyc = {"kyc_as_of": "2026-08-09", "declared_related_parties": ["S"]}

    assert (await _sender(_case(kyc=kyc))).related is True


async def test_expected_activity_of_a_profile_dated_after_the_review_is_not_used():
    assert (await _case(kyc=LATE).run("X")).expected_activity is None


async def test_expected_activity_of_a_profile_dated_on_the_review_day_is_used():
    assert (await _case(kyc={"kyc_as_of": "2026-08-09"}).run("X")).expected_activity is not None


async def test_funnel_that_only_a_late_profile_would_explain_is_a_failed_check():
    """Six people pay in eight times. The late profile lists one as related, and no comparison can be made."""
    people = [f"S{n}" for n in range(6)]
    case = _case(kyc=LATE | {"declared_related_parties": ["S0"]})
    case.people(*people)
    findings = await case.run("X", senders=people)
    funnel = _facts.funnel([(day, people[day % 6], 100) for day in range(8)], [(10, 800)])

    facts = _facts.case(flow=_facts.flow("CUST", "X", funnel=funnel), funnel_senders=findings.funnel_senders)

    assert "funnel_comparison_missing" in _facts.codes(_facts.decision(facts).failed_checks)
