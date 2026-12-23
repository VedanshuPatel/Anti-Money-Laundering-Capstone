"""Round-tripping and undisclosed related parties, per edition (plan §6.2, §6.6; T-07, O-06 to O-09)."""

import pytest

from aml_agent.contracts import Flag
from tests.unit.policy._facts import case, codes, decision, flow, link, reasons, related, rulings, shown, verdict

EDITION_2025 = "2026-06-30"
EDITION_2026 = "2026-07-01"


def _round_trip(review_date, *path, related_ids=(), **options):
    facts = case(review_date, path=path, related=[related(entity, disclosed=True) for entity in related_ids])
    return "round_tripping" in reasons(facts, **options)


# ---------- round-tripping ----------
@pytest.mark.parametrize(
    ("path", "related_ids", "edition_2025", "edition_2026"),
    [
        pytest.param(("CUST", "R"), ("R",), False, False, id="customer-related"),
        pytest.param(("CUST", "X", "CUST"), (), False, False, id="OP-10-OP-11-customer-X-customer"),
        pytest.param(("CUST", "X", "R"), ("R",), False, True, id="OP-11-customer-X-related"),
        pytest.param(("CUST", "X", "Y", "CUST"), (), True, True, id="customer-X-Y-customer"),
        pytest.param(("CUST", "X", "Y", "R"), ("R",), True, True, id="customer-X-Y-related"),
        pytest.param(("CUST", "X", "Y", "Z"), (), False, False, id="ends-with-a-stranger"),
        pytest.param(("CUST", "R", "X", "Y"), ("R",), False, False, id="related-party-in-the-middle-only"),
    ],
)
@pytest.mark.parametrize("review_date", [EDITION_2025, EDITION_2026])
def test_round_tripping_by_path_and_edition(review_date, path, related_ids, edition_2025, edition_2026):
    expected = edition_2025 if review_date == EDITION_2025 else edition_2026

    assert _round_trip(review_date, *path, related_ids=related_ids) is expected


def test_round_tripping_2026_follows_the_holders_ruling():
    changed = rulings("round_trip", "holders_2026", "listed")

    assert _round_trip(EDITION_2026, "CUST", "X", "CUST", with_rulings=changed)


def test_round_tripping_2025_follows_the_final_holder_ruling():
    changed = rulings("round_trip", "final_holder_2025", "counted")

    assert _round_trip(EDITION_2025, "CUST", "X", "R", related_ids=("R",), with_rulings=changed)


def test_round_tripping_ending_with_the_customers_own_owner_applies():
    """O-07: a person who owns the customer is a related party (client, Q7), disclosed or not."""
    owner = related("OWNER", basis=("owner",), disclosed=True)

    assert reasons(case(path=("CUST", "X", "OWNER"), related=[owner])) == {"round_tripping"}


def test_round_tripping_on_an_incomplete_path_is_not_shown():
    facts = case(flow=flow("CUST", "X", "R", stop_reason="incomplete"), related=[related("R", disclosed=True)])

    assert shown(facts) == set()


# ---------- undisclosed related party ----------
@pytest.mark.parametrize("review_date", [EDITION_2025, EDITION_2026])
@pytest.mark.parametrize(
    ("disclosed", "applies"),
    [pytest.param(False, True, id="not-disclosed"), pytest.param(True, False, id="disclosed")],
)
def test_undisclosed_related_party_by_disclosure(review_date, disclosed, applies):
    facts = case(review_date, path=("CUST", "R", "X"), related=[related("R", disclosed=disclosed)])

    assert ("undisclosed_related_party" in reasons(facts)) is applies


def test_undisclosed_related_party_is_not_added_for_the_customer_itself():
    assert reasons(case(path=("CUST", "X", "CUST"), related=[related("CUST")])) == set()


def test_undisclosed_related_party_with_unread_kyc_is_not_shown():
    assert shown(case(path=("CUST", "R"), related=[related("R", disclosed=None)])) == set()


def test_related_party_with_unread_kyc_is_a_failed_check():
    facts = case(path=("CUST", "R"), related=[related("R", disclosed=None)])

    assert "disclosure_not_checked" in codes(decision(facts).failed_checks)


@pytest.mark.parametrize("code", ["entity_unreadable", "relationships_unreadable", "owner_share_missing"])
def test_ownership_record_that_could_not_be_read_is_a_failed_check(code):
    assert code in codes(decision(case(flags=[Flag(code=code, subject_id="X")])).failed_checks)


def test_ownership_observation_for_the_note_is_not_a_failed_check():
    facts = case(flags=[Flag(code="owner_shares_not_100", subject_id="X")])

    assert "owner_shares_not_100" not in codes(decision(facts).failed_checks)


def test_undisclosed_related_party_names_the_party_in_its_inputs():
    assert verdict(case(related=[related("X")]), "undisclosed_related_party").inputs["undisclosed"] == "X"


# ---------- OP-35: a parent or subsidiary ----------
@pytest.mark.parametrize("relation", ["owned_by_customer", "owns_customer"])
def test_group_company_that_meets_no_related_party_test_adds_no_code(relation):
    assert reasons(case(path=("CUST", "Y", "X"), direct_links=[link("X", relation)])) == set()


def test_group_company_that_meets_no_related_party_test_is_flagged():
    assert "direct_link_on_path" in codes(decision(case(direct_links=[link("X")])).flags)


def test_small_owner_of_the_customer_on_the_path_is_flagged_and_adds_no_code():
    result = decision(case(direct_links=[link("X", "owns_customer", 8)]))

    assert (result.reasons, "direct_link_on_path" in codes(result.flags)) == ((), True)


def test_related_party_on_the_path_is_not_flagged_as_a_direct_link():
    facts = case(related=[related("X", basis=("owner",))], direct_links=[link("X", "owns_customer")])

    assert "direct_link_on_path" not in codes(decision(facts).flags)
